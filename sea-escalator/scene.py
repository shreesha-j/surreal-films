"""An escalator that rises out of the sea, its steps made of sea water, into a portal. One fixed camera; the film repeats without a seam.

blender -b --factory-startup --python scene.py -- --times 0,1.3 --scale .5 --samples 48 --out out/test
blender -b --factory-startup --python scene.py -- --range 0:240 --fps 60 --out out/frames
"""
import argparse
import math
import os
import sys
import time

import bmesh
import bpy
import numpy as np
from mathutils import Vector

A = argparse.ArgumentParser()
A.add_argument("--times", default="")
A.add_argument("--range", default="")
A.add_argument("--fps", type=int, default=60)
A.add_argument("--scale", type=float, default=1.0)
A.add_argument("--samples", type=int, default=96)
A.add_argument("--out", default="out/test")
A.add_argument("--tile", type=int, default=2048, help="smaller needs less memory")
A.add_argument("--rebuild", action="store_true", help="let go of everything after each picture")
A.add_argument("--crop", default="", help="x0,x1,y0,y1 in 0..1 from the lower left")
A = A.parse_args(sys.argv[sys.argv.index("--") + 1:])

W, H = 2160, 3840
LOOP = 4.0                                   # seconds until everything is back where it was
PITCH, SPEED = .40, .50                      # metres from step to step, metres a second: five steps in a loop
TOP, INC = 4.40, math.radians(30)
HALF = .75                                   # half the width of a step
CAM = Vector((1.95, -6.3, 5.45))
SUN_EL, SUN_AZ = math.radians(15.0), math.radians(-19.5)      # height; to the left of straight ahead
rng = np.random.default_rng(11)

for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
SC = bpy.context.scene


# ---------------------------------------------------------------- small helpers for shaders
class Mat:
    """Nodes written as sums: m.noise(m.pos() * 3) + .2"""

    def __init__(self, name, world=None):
        self.m = world or bpy.data.materials.new(name)
        self.m.use_nodes = True
        self.t = self.m.node_tree
        self.t.nodes.clear()
        self.out = self.t.nodes.new("ShaderNodeOutputWorld" if world else "ShaderNodeOutputMaterial")

    def n(self, kind, _out=0, _set=None, **inp):
        x = self.t.nodes.new(kind)
        for k, v in (_set or {}).items():
            setattr(x, k, v)
        for k, v in inp.items():
            self.put(x.inputs[int(k[1:])] if k[0] == "i" and k[1:].isdigit() else x.inputs[k.replace("_", " ")], v)
        return S(self, x.outputs[_out])

    def put(self, sock, v):
        if isinstance(v, S):
            self.t.links.new(v.s, sock)
        elif hasattr(sock, "default_value"):
            if isinstance(v, (tuple, list)) and len(v) == 3 and len(sock.default_value) == 4:
                v = (*v, 1)
            sock.default_value = v

    def math(self, op, a, b=0.0, c=0.0, clamp=False):
        return self.n("ShaderNodeMath", 0, {"operation": op, "use_clamp": clamp}, i0=a, i1=b, i2=c)

    def pos(self):
        return self.n("ShaderNodeNewGeometry", 0)

    def local(self):
        return self.n("ShaderNodeTexCoord", 3)

    def split(self, v):
        x = self.t.nodes.new("ShaderNodeSeparateXYZ")
        self.put(x.inputs[0], v)
        return [S(self, o) for o in x.outputs]

    def vec(self, x, y=0.0, z=0.0):
        return self.n("ShaderNodeCombineXYZ", 0, None, i0=x, i1=y, i2=z)

    def noise(self, v, scale=1.0, detail=4.0, rough=.5, w=None, lac=2.0, dist=0.0):
        x = self.t.nodes.new("ShaderNodeTexNoise")
        x.noise_dimensions = "4D" if w is not None else "3D"
        for k, q in (("Vector", v), ("Scale", scale), ("Detail", detail), ("Roughness", rough), ("Lacunarity", lac), ("Distortion", dist)):
            self.put(x.inputs[k], q)
        if w is not None:
            self.put(x.inputs["W"], w)
        return S(self, x.outputs[0])

    def cells(self, v, scale, feature="F1", out="Distance", rand=1.0, smooth=None):
        x = self.t.nodes.new("ShaderNodeTexVoronoi")
        x.feature = feature
        for k, q in (("Vector", v), ("Scale", scale), ("Randomness", rand)):
            self.put(x.inputs[k], q)
        if smooth is not None:
            self.put(x.inputs["Smoothness"], smooth)
        return S(self, x.outputs[out])

    def ramp(self, f, *stops):
        x = self.t.nodes.new("ShaderNodeValToRGB")
        self.put(x.inputs[0], f)
        e = x.color_ramp.elements
        while len(e) < len(stops):
            e.new(.5)
        for i, (p, c) in enumerate(stops):
            e[i].position = p
        for i, (p, c) in enumerate(stops):
            e[i].color = (*c, 1) if isinstance(c, tuple) else (c, c, c, 1)
        return S(self, x.outputs[0])

    def step(self, f, a, b):
        return self.n("ShaderNodeMapRange", 0, {"interpolation_type": "SMOOTHSTEP"}, Value=f, i1=a, i2=b, i3=0.0, i4=1.0)

    def mix(self, f, a, b):
        return self.n("ShaderNodeMixShader", 0, None, i0=f, i1=a, i2=b)

    def blend(self, f, a, b):
        x = self.t.nodes.new("ShaderNodeMix")
        x.data_type = "RGBA"
        s = [i for i in x.inputs if i.type == "RGBA"]
        self.put(x.inputs[0], f)
        self.put(s[0], a)
        self.put(s[1], b)
        return S(self, [o for o in x.outputs if o.type == "RGBA"][0])

    def bump(self, h, strength=1.0, dist=.01):
        return self.n("ShaderNodeBump", 0, None, Height=h, Strength=strength, Distance=dist)

    def solid(self, color=(.5, .5, .5), rough=.5, metal=0.0, **more):
        return self.n("ShaderNodeBsdfPrincipled", 0, None, Base_Color=color, Roughness=rough, Metallic=metal, **more)

    def end(self, surface=None, volume=None, displacement=None):
        for k, v in (("Surface", surface), ("Volume", volume), ("Displacement", displacement)):
            if v is not None:
                self.put(self.out.inputs[k], v)
        return self.m


class S:
    def __init__(self, m, s):
        self.m, self.s = m, s

    def _is_vec(self):
        return self.s.type in ("VECTOR", "RGBA")

    def _op(self, o, op, rev=False):
        a, b = (o, self) if rev else (self, o)
        if self._is_vec() or (isinstance(o, S) and o._is_vec()):
            if op == "MULTIPLY" and not (isinstance(a, S) and a._is_vec() and isinstance(b, (S, tuple)) and (isinstance(b, tuple) or b._is_vec())):
                v, f = (a, b) if isinstance(a, S) and a._is_vec() else (b, a)
                x = self.m.t.nodes.new("ShaderNodeVectorMath")
                x.operation = "SCALE"
                self.m.put(x.inputs[0], v)
                self.m.put(x.inputs["Scale"], f)
                return S(self.m, x.outputs[0])
            return self.m.n("ShaderNodeVectorMath", 0, {"operation": op}, i0=a, i1=b)
        return self.m.math(op, a, b)

    def __add__(self, o): return self._op(o, "ADD")
    def __radd__(self, o): return self._op(o, "ADD", True)
    def __sub__(self, o): return self._op(o, "SUBTRACT")
    def __rsub__(self, o): return self._op(o, "SUBTRACT", True)
    def __mul__(self, o): return self._op(o, "MULTIPLY")
    def __rmul__(self, o): return self._op(o, "MULTIPLY", True)
    def __truediv__(self, o): return self._op(o, "DIVIDE")


CLOCK = []                                   # (socket, function of the moment)


def turning(m, r, phase=0.0):
    """Two values that walk round a circle once in a loop: used as extra places in the noise, so it comes back."""
    out = []
    for f in (math.cos, math.sin):
        v = m.t.nodes.new("ShaderNodeValue")
        CLOCK.append((v.outputs[0], lambda t, f=f: r * f(2 * math.pi * t / LOOP + phase)))
        out.append(S(m, v.outputs[0]))
    return out


def who(m):
    """The number a piece carries: a step keeps its ripples while it climbs, each block its own cracks."""
    return m.n("ShaderNodeObjectInfo", 3) * .0973 + .013


def mesh(name, verts, faces, mat, smooth=True, loc=(0, 0, 0)):
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(v) for v in verts], [], faces)
    me.materials.append(mat)
    if smooth:
        me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
    me.update()
    o = bpy.data.objects.new(name, me)
    o.location = loc
    SC.collection.objects.link(o)
    return o


def grid_faces(nu, nv, base=0):
    i = np.arange(nu * nv).reshape(nv, nu) + base
    return np.stack([i[:-1, :-1], i[:-1, 1:], i[1:, 1:], i[1:, :-1]], -1).reshape(-1, 4).tolist()


# ---------------------------------------------------------------- the way of the steps
R0 = 1.6                                     # the bend at the top
Y1 = (TOP - R0 * (1 - math.cos(INC))) / math.tan(INC)      # where the slope ends; it leaves the sea at y = 0
S1 = Y1 / math.cos(INC)
S2 = S1 + R0 * INC
Y2 = Y1 + R0 * math.sin(INC)
PORTAL_Y = Y2 + .95


def way(s):
    """Place and slope after s metres; s = 0 is the sea."""
    if s < S1:
        return s * math.cos(INC), s * math.sin(INC), INC
    if s < S2:
        a = INC - (s - S1) / R0
        return Y1 + R0 * (math.sin(INC) - math.sin(a)), TOP - R0 * (1 - math.cos(a)), a
    return Y2 + s - S2, TOP, 0.0


S_END = S2 + PORTAL_Y - Y2 + .30
S_START = -2.4

# ---------------------------------------------------------------- materials
def sea_water():
    """Sea water with body: clear, turning green blue where it is deep, foam at the lip and the walls."""
    m = Mat("step water")
    p = m.local()
    x, y, z = m.split(p)
    seed = who(m)
    c, s = turning(m, .330)
    q = m.vec(x, y - z * 1.0, c + seed * 40)                                       # over the lip and down the front
    a = m.noise(q, 5.5, 3, .5, s)
    b = m.noise(q, 17, 3, .55, s * 1.6)
    down = m.noise(m.vec(x * 3.2, z * .55 + y * .3, c * .8 + seed * 17), 9, 4, .6, s)
    front = m.step(z, -.004, -.05)
    h = (a - .5) * .034 * (1 - front * .55) + (b - .5) * .0085 + (down - .5) * .030 * front
    side = m.math("ABSOLUTE", x)
    h = h * m.step(side, HALF - .012, HALF - .10)                                   # still at the walls, so it stays between them
    edge = m.step(side, HALF - .16, HALF - .01)
    lip = m.step(m.math("ABSOLUTE", y + .178), .060, .0) * m.step(z, -.09, .0)
    land = m.math("MAXIMUM", m.step(y, .09, .195) * (1 - front), m.step(z, -.13, -.23))
    big = m.noise(m.vec(x * 1.6, (y - z) * .8, c * .7 + seed * 23), 3.4, 3, .55, s * .7)
    foamy = m.noise(m.vec(x, y - z, c * .8 + seed * 40), 22, 8, .72, s * .8, 2.0, .25)
    foam = m.step(foamy * .62 + big * .38 + edge * .10 + lip * .11 + land * .15, .60, .74)
    glass = m.n("ShaderNodeBsdfGlass", 0, None, Color=(.80, .92, .94), Roughness=.035, IOR=1.333, Normal=m.bump(m.noise(q, 60, 2, .5, s * 2.4), .10, .004))
    white = m.solid((.80, .88, .90), .5, Subsurface_Weight=.35, Subsurface_Radius=(.03, .05, .06))
    path = m.t.nodes.new("ShaderNodeLightPath")
    shadow = S(m, path.outputs["Is Shadow Ray"])
    clear = m.n("ShaderNodeBsdfTransparent", 0, None, Color=(.74, .94, .93))
    up = m.step(m.split(m.n("ShaderNodeNewGeometry", 1))[2], .35, .9)
    fr = m.n("ShaderNodeFresnel", 0, None, IOR=1.5, Normal=m.bump(b, .25, .01))
    mirror = m.n("ShaderNodeBsdfGlossy", 0, None, Color=(1, .97, .93), Roughness=.05, Normal=m.bump(m.noise(q, 30, 3, .55, s * 2), .75, .012))
    glass = m.mix(up * m.math("MINIMUM", fr * 1.5 + .06, .8), glass, mirror)
    body = m.mix(shadow, m.mix(foam * .92, glass, white), clear)
    d = m.n("ShaderNodeDisplacement", 0, None, Height=h + foam * .004, Midlevel=0.0, Scale=1.0)
    m.end(body, None, d)                                                            # the depth colour is in the glass: a true volume in 30 steps takes twice the memory
    m.m.displacement_method = "BOTH"
    return m.m


def bed():
    """The light floor under each step's water, with the nets of light that waves throw."""
    m = Mat("bed")
    p = m.local()
    x, y, z = m.split(p)
    seed = who(m)
    c, s = turning(m, .096)
    v = m.vec(x + m.noise(p, 3, 2) * .12, y, c + seed * 9)
    a = m.cells(v, 7.0, "SMOOTH_F1", smooth=.35)
    b = m.cells(m.vec(x * 1.1 + 4, y * 1.1, s + seed * 5), 8.6, "SMOOTH_F1", smooth=.35)
    net = m.math("POWER", m.math("MINIMUM", a, b) * 1.75, 3.0)
    n = m.split(m.n("ShaderNodeNewGeometry", 3))[1]
    wall = m.step(m.math("ABSOLUTE", n), .4, .6)
    high = m.step(z, -.285, -.04)
    veil = m.noise(m.vec(x * 5, z * 1.2, c * 2 + seed * 7), 2.4, 4, .6, s * 2)
    front = m.ramp(high * .80 + (veil - .5) * .55, (.05, (.002, .028, .042)), (.45, (.006, .100, .125)), (.80, (.040, .30, .30)), (1.0, (.20, .60, .54)))
    e1 = m.n("ShaderNodeEmission", 0, None, Color=front, Strength=.62 + net * .5)
    base = m.solid((.006, .055, .070), .9)
    glow = m.n("ShaderNodeEmission", 0, None, Color=(.30, .85, .74), Strength=net * .16)
    return m.end(m.mix(wall, m.n("ShaderNodeAddShader", 0, None, i0=base, i1=glow), e1))


def steel(name="steel", brushed=(1, 90, 90), rough=.26, color=(.68, .65, .60)):
    m = Mat(name)
    p = m.pos()
    x, y, z = m.split(p)
    along = y * math.cos(INC) + z * math.sin(INC)
    over = z * math.cos(INC) - y * math.sin(INC)
    g = m.noise(m.vec(x * brushed[1], along * brushed[0], over * brushed[2]), 4, 3, .6)
    spots = m.noise(p, 2.2, 5, .65)
    drops = m.step(m.cells(m.vec(x, along, over), 46), .20, .05) * m.step(m.noise(p, 1.6, 3), .48, .62)      # spray that dried and spray that did not
    r = rough + (g - .5) * .16 + m.step(spots, .5, .75) * .14 - drops * .18
    return m.end(m.solid(color, r, 1.0, Normal=m.bump(g * .25 + drops * 1.3, .22, .004)))


def rubber():
    m = Mat("rubber")
    g = m.noise(m.pos(), 40, 4, .6)
    return m.end(m.solid((.012, .012, .014), .30 + g * .16, 0, Coat_Weight=.35, Coat_Roughness=.12))


def pane():
    """Balustrade glass: seen through, bright at a flat angle, green at the cut edge, salt on it."""
    m = Mat("pane")
    fr = m.n("ShaderNodeFresnel", 0, None, IOR=1.45)
    salt = m.step(m.noise(m.pos(), 5, 6, .7), .56, .80)
    dots = m.step(m.cells(m.pos(), 60), .16, .06) * m.step(m.noise(m.pos(), 2.3, 3), .45, .62)
    t = m.n("ShaderNodeBsdfTransparent", 0, None, Color=(.90, .965, .945))
    g = m.n("ShaderNodeBsdfGlossy", 0, None, Color=(1, 1, 1), Roughness=.02 + salt * .10, Normal=m.bump(dots, .5, .004))
    d = m.solid((.8, .86, .88), .7)
    a = m.mix(m.math("MINIMUM", fr * 1.25 + dots * .16, .9), t, g)
    return m.end(m.mix(salt * .055, a, d))


def edge_glass():
    m = Mat("pane edge")
    return m.end(m.solid((.05, .16, .14), .08, 0))


def obsidian():
    """Volcanic glass, broken in shells, with the sixteen little squares of a block faintly in it."""
    m = Mat("obsidian")
    p = m.local()
    seed = who(m)
    q = p + m.vec(seed * 31, seed * 17, seed * 53)
    warp = m.noise(q, 1.6, 3, .5)
    shell = m.cells(q + m.vec(warp * .5, warp * .3, warp * .4), 2.3, "F1")
    ring = m.math("SINE", shell * 46 + warp * 5) * m.step(shell, .12, .5)
    small = m.cells(q, 8.5, "F1")
    h = shell * .16 + ring * .0036 + small * .020 + m.noise(q, 26, 4, .6) * .006
    px = m.n("ShaderNodeVectorMath", 0, {"operation": "FLOOR"}, i0=p * 16 + m.vec(.001, .001, .001))
    one = m.n("ShaderNodeTexWhiteNoise", 0, None, Vector=px + m.vec(seed * 90, 0, 0))
    big = m.noise(px * .23 + m.vec(seed * 50, seed * 20, 0), 1.0, 2)
    tone = m.step(one * .30 + big * .90, .46, .82)
    col = m.blend(tone, (.0055, .0035, .012), (.021, .010, .046))
    s = m.solid(col, .10 + m.noise(q, 6, 4) * .16 + tone * .05, 0, Coat_Weight=.0, Specular_IOR_Level=.24, Specular_Tint=(.78, .70, 1.0), Normal=m.bump(h * 4 + tone * .035, .55, .05))
    d = m.n("ShaderNodeDisplacement", 0, None, Height=(shell - .35) * .055 + (small - .3) * .010, Midlevel=0.0, Scale=1.0)
    m.end(s, None, d)
    m.m.displacement_method = "BOTH"
    return m.m


def portal():
    """The violet surface: slow whirls inside whirls, thin bright threads, a little see-through."""
    m = Mat("portal")
    x, y, z = m.split(m.local())
    c, s = turning(m, .252)
    c2, s2 = turning(m, .180, 1.7)
    r = m.math("SQRT", x * x + z * z * .55)
    ang = m.math("ARCTAN2", z, x)
    v = m.t.nodes.new("ShaderNodeValue")
    CLOCK.append((v.outputs[0], lambda t: 2 * math.pi * t / LOOP))
    turn = S(m, v.outputs[0])
    tw = m.math("SINE", ang * 2 + r * 6.5 + turn) * .5 + .5                    # two arms, inwards
    w1 = m.noise(m.vec(x, z, c), 1.5, 3, .5, s)
    w2 = m.noise(m.vec(x + 7, z - 3, c), 1.5, 3, .5, s)
    q = m.vec(x + (w1 - .5) * 1.9, z + (w2 - .5) * 1.9, c2)
    f = m.noise(q, 2.1, 6, .58, s2)
    g = m.noise(q + m.vec(f * .9, f * .5, 0), 4.4, 5, .6, s2)
    thread = m.math("POWER", 1 - m.math("ABSOLUTE", g - .5) * 2, 22.0)
    k = m.math("ADD", f * .62 + tw * .22, g * .28)
    px = m.n("ShaderNodeVectorMath", 0, {"operation": "FLOOR"}, i0=m.vec(x, 0, z) * 16)
    dot = m.n("ShaderNodeTexWhiteNoise", 0, None, Vector=px)
    k = k + (dot - .5) * .035
    col = m.ramp(k, (.30, (.020, .0015, .070)), (.50, (.13, .012, .42)), (.64, (.40, .055, .95)), (.80, (.86, .42, 1.0)))
    e = m.n("ShaderNodeEmission", 0, None, Color=col, Strength=.75 + m.step(k, .55, .85) * 1.5 + thread * 1.1)
    t = m.n("ShaderNodeBsdfTransparent", 0, None, Color=(.70, .45, 1))
    gl = m.n("ShaderNodeBsdfGlossy", 0, None, Color=(.7, .5, 1), Roughness=.12)
    return m.end(m.mix(.03, m.mix(m.step(k, .60, .36) * .10, e, t), gl))


def mote():
    m = Mat("mote")
    return m.end(m.n("ShaderNodeEmission", 0, None, Color=(.42, .07, 1.0), Strength=5.0))


def basalt():
    m = Mat("basalt")
    p = m.pos()
    x, y, z = m.split(p)
    a = m.noise(p, 1.3, 8, .62)
    b = m.noise(p, 11, 8, .68)
    crack = m.step(m.cells(p + m.vec(a, a, a) * .3, 3.2, "DISTANCE_TO_EDGE"), .035, .0)
    wet = m.step(z + (a - .5) * .9, 1.15, .35)
    up = m.split(m.n("ShaderNodeNewGeometry", 1))[2]
    moss = m.step(up * .6 + a * .7, .80, .98) * (1 - wet)
    col = m.blend(b, (.020, .019, .020), (.115, .105, .100))
    col = m.blend(moss * .55, col, (.10, .105, .045))
    col = m.blend(wet * .75, col, (.008, .010, .012))
    r = .74 - wet * .56 + b * .12
    d = m.n("ShaderNodeDisplacement", 0, None, Height=(a - .5) * .10 + (b - .5) * .035 - crack * .025, Midlevel=0.0, Scale=1.0)
    m.end(m.solid(col, r, 0, Normal=m.bump(m.noise(p, 55, 5, .65), .5, .012)), None, d)
    m.m.displacement_method = "BOTH"
    return m.m


def ocean():
    m = Mat("ocean")
    p = m.pos()
    x, y, z = m.split(p)
    c, s = turning(m, .450)
    far = m.step(y, 6, 90)
    h = m.noise(m.vec(x, y, c), 2.6, 6, .58, s) * .055 + m.noise(m.vec(x, y, c), 9, 4, .6, s * 1.5) * .014
    foam = m.n("ShaderNodeAttribute", 2, {"attribute_name": "foam"})
    ax = m.math("MAXIMUM", m.math("ABSOLUTE", x) - .98, 0)                          # round the escalator, and round the rocks
    ay = m.math("MAXIMUM", m.math("ABSOLUTE", y - 3.6) - 3.75, 0)
    near = m.step(m.math("SQRT", ax * ax + ay * ay), .75, .0)
    dx, dy = x, y - PORTAL_Y - .3
    rocks = m.step(m.math("SQRT", dx * dx + dy * dy), 5.2, 2.6)
    n = m.noise(m.vec(x, y, c * .5), 3.4, 9, .70, s * .5)
    lace = m.step(m.cells(m.vec(x + n * .8, y + n * .6, c * .15), 2.7, "DISTANCE_TO_EDGE"), .16, .0)
    f = m.step(n * .85 + lace * .16 + foam * .50 + m.math("MAXIMUM", near, rocks) * .30, .74, .90)
    f = f * (1 - far * .7)
    crest = m.step(z, .02, .32)
    deep = m.blend(crest, (.0022, .030, .042), (.012, .125, .130))
    water = m.solid(deep, .045 + far * .10, 0, IOR=1.333, Normal=m.bump(h, 1.0 - far * .45, 1.0), Subsurface_Weight=.0)
    white = m.solid((.80, .86, .88), .6)
    return m.end(m.mix(f * .95, water, white))


WATER, BED, STEEL, RUBBER, PANE, EDGE, OBS, PORTAL, MOTE, BASALT, OCEAN = sea_water(), bed(), steel(), rubber(), pane(), edge_glass(), obsidian(), portal(), mote(), basalt(), ocean()
DARKSTEEL = steel("dark steel", rough=.42, color=(.10, .105, .115))


# ---------------------------------------------------------------- steps
def step_mesh():
    """One step of water, its upper front edge round. y runs from the front (-.2) to the back (+.2), z = 0 is the top."""
    r, deep, back, front = .030, .30, .235, -.200
    prof = [(y, 0.0) for y in np.linspace(back, front + r, 34)]
    prof += [(front + r - r * math.sin(a), -r + r * math.cos(a)) for a in np.linspace(0, math.pi / 2, 9)[1:]]
    prof += [(front + .018 * math.sin(math.pi * q), -r - (deep - r) * q) for q in np.linspace(0, 1, 26)[1:]]
    nu, nv = 112, len(prof)
    xs = np.linspace(-HALF + .003, HALF - .003, nu)
    v = [(x, y, z) for y, z in prof for x in xs]
    f = [q[::-1] for q in grid_faces(nu, nv)]
    n = len(v)                                                                     # close it: bottom, back and sides
    v += [(xs[0], back, -deep), (xs[-1], back, -deep)]
    last = (nv - 1) * nu
    f += [[last + i for i in range(nu)][::-1] + [n, n + 1][:2]]
    f += [[i for i in range(nu)] + [n + 1, n]]
    f += [[j * nu for j in range(nv)][::-1] + [n][::-1], [j * nu + nu - 1 for j in range(nv)] + [n + 1]]
    me = bpy.data.meshes.new("step")
    me.from_pydata(v, [], f)
    b = bmesh.new()
    b.from_mesh(me)
    bmesh.ops.recalc_face_normals(b, faces=b.faces)
    b.to_mesh(me)
    b.free()
    me.materials.append(WATER)
    me.polygons.foreach_set("use_smooth", [len(p.vertices) == 4 for p in me.polygons])
    me.update()
    return me


STEP = step_mesh()
FLOOR = bpy.data.meshes.new("bed")
FLOOR.from_pydata([(-HALF, -.165, -.285), (HALF, -.165, -.285), (HALF, .20, -.285), (-HALF, .20, -.285), (-HALF, .215, -.285), (HALF, .215, -.285), (HALF, .215, -.05), (-HALF, .215, -.05)], [], [(0, 1, 2, 3), (4, 5, 6, 7)])
FLOOR.materials.append(BED)
NS = int((S_END - S_START) / PITCH) + 1
STEPS = []
for i in range(NS):
    a, b = bpy.data.objects.new(f"step{i}", STEP), bpy.data.objects.new(f"bed{i}", FLOOR)
    for o in (a, b):
        SC.collection.objects.link(o)
    STEPS.append((a, b))


# ---------------------------------------------------------------- the machine
def ribbon(name, x, lo, hi, thick, mat, s0=S_START, s1=S_END, n=150, vertical=True):
    """A wall that follows the steps: from lo to hi above them."""
    v = []
    for s in np.linspace(s0, s1, n):
        y, z, a = way(s)
        for d, h in ((-thick / 2, lo), (thick / 2, lo), (thick / 2, hi), (-thick / 2, hi)):
            v.append((x + d, y, z + h))
    f = []
    for i in range(n - 1):
        for j in range(4):
            a, b = i * 4 + j, i * 4 + (j + 1) % 4
            f.append((a, b, b + 4, a + 4))
    f += [(3, 2, 1, 0), tuple((n - 1) * 4 + j for j in range(4))]
    return mesh(name, v, f, mat, smooth=False)


def bevel(o, w=.006, n=2):
    b = o.modifiers.new("b", "BEVEL")
    b.width, b.segments, b.limit_method = w, n, "ANGLE"
    return o


def rail(x):
    """The black hand rail: a flat oval, one long piece."""
    v, n, k = [], 170, 20
    for s in np.linspace(S_START, S_END, n):
        y, z, a = way(s)
        for q in np.linspace(0, 2 * math.pi, k, endpoint=False):
            u, w = .042 * math.copysign(abs(math.cos(q)) ** .8, math.cos(q)), .021 * math.copysign(abs(math.sin(q)) ** .8, math.sin(q))
            v.append((x + u, y - w * math.sin(a), z + .985 + w * math.cos(a)))
    f = [(i * k + j, i * k + (j + 1) % k, (i + 1) * k + (j + 1) % k, (i + 1) * k + j) for i in range(n - 1) for j in range(k)]
    return mesh("rail", v, f, RUBBER)


for sx in (-1, 1):
    bevel(ribbon("skirt", sx * (HALF + .014), -.34, .160, .020, STEEL), .003)
    bevel(ribbon("deck", sx * (HALF + .085), .135, .167, .150, STEEL), .008, 3)
    bevel(ribbon("side", sx * (HALF + .150), -.62, .145, .016, STEEL), .004)
    bevel(ribbon("foot", sx * (HALF + .150), -.72, -.625, .040, DARKSTEEL), .006)
    ribbon("holder", sx * (HALF + .070), .945, .968, .034, STEEL)
    rail(sx * (HALF + .070))
    s = S_START                                                                     # glass, one pane after the other
    while s < S_END:
        e = min(s + 1.18, S_END)
        ribbon("pane", sx * (HALF + .070), .163, .950, .011, PANE, s + .006, e - .006, 24)
        for q in (s + .006, e - .006):
            ribbon("cut", sx * (HALF + .070), .163, .950, .0115, EDGE, q - .0025, q + .0025, 2)
        s = e
    for q in np.arange(S_START + .3, S_END - .3, 1.18):                             # seams and screws of the side plates
        ribbon("seam", sx * (HALF + .1595), -.61, .139, .002, DARKSTEEL, q, q + .008, 2)
ribbon("belly", 0, -.74, -.66, 2 * HALF + .30, DARKSTEEL)

# ---------------------------------------------------------------- the portal and its rock
BASE = TOP - .40 - 1.0                                                            # under its lowest row


def block():
    b = bmesh.new()
    bmesh.ops.create_cube(b, size=.992)
    bmesh.ops.bevel(b, geom=list(b.edges), offset=.022, segments=3, affect="EDGES")
    bmesh.ops.subdivide_edges(b, edges=[e for e in b.edges if e.calc_length() > .5], cuts=26, use_grid_fill=True)
    me = bpy.data.meshes.new("block")
    b.to_mesh(me)
    b.free()
    me.materials.append(OBS)
    me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
    return me


BLOCK = block()
for ix in range(4):
    for iz in range(5):
        if ix in (0, 3) or iz in (0, 4):
            o = bpy.data.objects.new(f"block{ix}{iz}", BLOCK)
            o.location = (ix - 1.5 + rng.uniform(-.004, .004), PORTAL_Y + .5 + rng.uniform(-.008, .008), BASE + .5 + iz)
            o.rotation_euler = [math.pi / 2 * int(rng.integers(0, 4)) for _ in range(3)]
            o.pass_index = ix * 5 + iz
            SC.collection.objects.link(o)
mesh("portal", [(-1.02, 0, -1.52), (1.02, 0, -1.52), (1.02, 0, 1.52), (-1.02, 0, 1.52)], [(0, 1, 2, 3)], PORTAL, loc=(0, PORTAL_Y + .42, BASE + 2.5))
L = bpy.data.lights.new("violet", "AREA")                                         # what the portal throws on the last steps
L.shape, L.size, L.size_y, L.energy, L.color = "RECTANGLE", 1.9, 2.8, 150, (.48, .14, 1.0)
o = bpy.data.objects.new("violet", L)
o.location, o.rotation_euler = (0, PORTAL_Y + .36, BASE + 2.5), (-math.pi / 2, 0, 0)
o.visible_camera = o.visible_glossy = False
SC.collection.objects.link(o)


def columns():
    """Basalt: six-sided pillars, highest under the portal, stepping down into the sea."""
    r = .34
    for i in range(-16, 17):
        for j in range(-16, 17):
            x, y = (i + .5 * (j % 2)) * r * math.sqrt(3), j * r * 1.5
            x, y = x + rng.normal(0, .012), y + rng.normal(0, .012)
            Y = y + PORTAL_Y + 1.0
            d = math.hypot(x * .92, (y + (.35 if y < 0 else 0)) * (1.0 if y > 0 else 1.25))
            if d > 5.4 or (abs(x) < 1.35 and Y < PORTAL_Y - .15):
                continue
            under = abs(x) < 2.35 and -.35 < Y - PORTAL_Y < 1.45
            h = BASE - .01 - abs(rng.normal(0, .02)) if under else BASE + .30 - max(0, d - 1.45) * 1.25 + rng.normal(0, .26) + .25 * math.sin(x * 1.7 + 1) * math.cos(y * 1.3)
            if abs(x) < 2.3 and Y < PORTAL_Y + .2:
                h = min(h, BASE - .02)
            if h < -.35:
                continue
            a0 = rng.normal(0, .05)
            ring = [(x + r * .985 * math.cos(a0 + math.pi / 6 + k * math.pi / 3) * rng.uniform(.95, 1.0), Y + r * .985 * math.sin(a0 + math.pi / 6 + k * math.pi / 3) * rng.uniform(.95, 1.0)) for k in range(6)]
            b = bmesh.new()
            lo, hi = [b.verts.new((*p, -1.2)) for p in ring], [b.verts.new((*p, h + rng.normal(0, .012))) for p in ring]
            b.faces.new(hi)
            for k in range(6):
                b.faces.new((lo[k], lo[(k + 1) % 6], hi[(k + 1) % 6], hi[k]))
            bmesh.ops.bevel(b, geom=[e for e in b.edges if min(v.co.z for v in e.verts) > -1], offset=.028, segments=2, affect="EDGES")
            bmesh.ops.subdivide_edges(b, edges=[e for e in b.edges if e.calc_length() > .5], cuts=22, use_grid_fill=True)
            me = bpy.data.meshes.new("column")
            b.to_mesh(me)
            b.free()
            me.materials.append(BASALT)
            me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
            c = bpy.data.objects.new("column", me)
            SC.collection.objects.link(c)


columns()

# motes: tiny violet cubes that are drawn into the portal, as in the game
MB = bpy.data.meshes.new("mote")
b = bmesh.new()
bmesh.ops.create_cube(b, size=1)
b.to_mesh(MB)
b.free()
MB.materials.append(MOTE)
MOTES = []
for i in range(64):
    o = bpy.data.objects.new(f"mote{i}", MB)
    SC.collection.objects.link(o)
    q = rng.uniform(0, 1, 9)
    MOTES.append((o, q, int(rng.integers(1, 3))))


def motes(t):
    for o, q, turns in MOTES:
        p = (t / LOOP * turns + q[0]) % 1
        far = (1 - p) ** 1.5
        x = (q[1] - .5) * 1.7 + (q[2] - .5) * 2.6 * far + .10 * math.sin(6.28 * (p * 2 + q[3])) * far
        z = BASE + 1.2 + q[4] * 2.7 + (q[5] - .4) * 1.5 * far + .08 * math.cos(6.28 * (p * 2 + q[6])) * far
        y = PORTAL_Y + .38 - far * (.5 + 2.0 * q[7])
        o.location = (x, y, z)
        s = (.008 + .014 * q[8]) * min(1, p * 6) * min(1, (1 - p) * 9)
        o.scale = (s, s, s)
        o.rotation_euler = (q[0] * 6, q[1] * 6 + p * 5, q[2] * 6)


# ---------------------------------------------------------------- the sea: a spectrum whose every wave fits into the loop
def spectrum(size, n, wind, height, seed, low=None):
    g = np.random.default_rng(seed)
    k = np.fft.fftfreq(n, size / n) * 2 * np.pi
    kx, ky = np.meshgrid(k, k)
    kk = np.hypot(kx, ky)
    kk[0, 0] = 1e-6
    big = wind ** 2 / 9.81
    d = np.radians(118)
    c = (kx * np.cos(d) + ky * np.sin(d)) / kk
    P = np.exp(-1 / (kk * big) ** 2) / kk ** 4 * (.25 + .75 * c ** 2) * np.exp(-(kk * size / n * .55) ** 2)
    if low:
        P = P * (kk > low)
    P[0, 0] = 0
    a = (g.normal(size=(n, n)) + 1j * g.normal(size=(n, n))) * np.sqrt(P)
    w = np.sqrt(9.81 * kk)
    w = np.maximum(1, np.round(w * LOOP / (2 * np.pi))) * 2 * np.pi / LOOP
    a *= height / np.sqrt((np.abs(a) ** 2).sum() * 2)
    return dict(a=a, w=w, kx=kx, ky=ky, kk=kk, n=n, size=size)


SPEC = [spectrum(61.0, 512, 6.0, .125, 3), spectrum(17.3, 512, 3.2, .030, 5, 1.1)]


def field(sp, t):
    a, n = sp["a"], sp["n"]
    e = a * np.exp(1j * sp["w"] * t)
    q = np.conj(np.roll(a[::-1, ::-1], 1, (0, 1))) * np.exp(-1j * sp["w"] * t)
    h = e + q
    f = lambda v: np.real(np.fft.ifft2(v)) * n * n
    X, Y = f(-1j * sp["kx"] / sp["kk"] * h), f(-1j * sp["ky"] / sp["kk"] * h)
    jx, jy = f(sp["kx"] ** 2 / sp["kk"] * h), f(sp["ky"] ** 2 / sp["kk"] * h)
    return np.stack([f(h), -X, -Y, jx + jy], -1).astype(np.float32)


def sample(F, size, x, y):
    n = F.shape[0]
    u, v = x / size * n, y / size * n
    i, j = np.floor(u).astype(int), np.floor(v).astype(int)
    a, b = (u - i)[..., None], (v - j)[..., None]
    g = lambda jj, ii: F[jj % n, ii % n]
    return (g(j, i) * (1 - a) + g(j, i + 1) * a) * (1 - b) + (g(j + 1, i) * (1 - a) + g(j + 1, i + 1) * a) * b


NU, NV = 900, 1300                                                                 # a net that is fine near the camera and wide at the horizon
va = np.linspace(0, 1, NV)
dist = 1.4 * (9000 / 1.4) ** (va ** 1.55)
ua = np.linspace(-1, 1, NU)
UX = CAM.x + ua[None] * dist[:, None] * .62 + ua[None] * 2.6
UY = np.repeat((CAM.y + dist)[:, None], NU, 1)
FADE1 = np.clip(1 - (dist - 60) / 500, .0, 1)[:, None]
FADE2 = np.clip(1 - (dist - 12) / 45, 0, 1)[:, None]
SEA = mesh("sea", np.stack([UX.ravel(), UY.ravel(), np.zeros(NU * NV)], 1), grid_faces(NU, NV), OCEAN)
SEA.data.attributes.new("foam", "FLOAT", "POINT")


def sea(t):
    a, b = [sample(field(sp, t), sp["size"], UX, UY) for sp in SPEC]
    calm = 1 - .45 * np.exp(-(np.maximum(np.abs(UX) - .9, 0) ** 2 + np.maximum(np.abs(UY - 1) - 2, 0) ** 2) / 1.2)
    z = (a[..., 0] * FADE1 + b[..., 0] * FADE2) * calm
    x, y = UX + (a[..., 1] * FADE1 + b[..., 1] * FADE2) * .85 * calm, UY + (a[..., 2] * FADE1 + b[..., 2] * FADE2) * .85 * calm
    co = np.stack([x, y, z], -1).astype(np.float32)
    SEA.data.vertices.foreach_set("co", co.ravel())
    f = np.clip((a[..., 3] * FADE1 + b[..., 3] * FADE2 * .6) * .85 - .34, 0, 1).astype(np.float32)
    SEA.data.attributes["foam"].data.foreach_set("value", f.ravel())
    SEA.data.update()


# ---------------------------------------------------------------- sky and sun
def sky():
    w = bpy.data.worlds.new("sky")
    SC.world = w
    m = Mat("sky", w)
    d = m.n("ShaderNodeNewGeometry", 0)
    d = m.n("ShaderNodeTexCoord", 0)
    x, y, z = m.split(d)
    n = m.t.nodes.new("ShaderNodeTexSky")
    n.sky_type = "MULTIPLE_SCATTERING"
    n.sun_disc, n.sun_size, n.sun_intensity = True, math.radians(.62), .55
    n.sun_elevation, n.sun_rotation = SUN_EL, SUN_AZ
    n.altitude, n.air_density, n.ozone_density = 5, 1.0, 1.4
    if hasattr(n, "aerosol_density"):
        n.aerosol_density = .85
    base = S(m, n.outputs[0])
    up = m.math("MAXIMUM", z, .012)
    p = m.vec(x / (up + .06), y / (up + .06), 0.0)                                  # clouds on a flat ceiling
    c, s = turning(m, .007)
    a = m.noise(p * m.vec(.55, .85, 1) + m.vec(3.1, .4, c), .62, 9, .56, s, 2.1, .35)
    b = m.noise(p * m.vec(.30, 1.9, 1) + m.vec(1, 7, 0), .8, 8, .62, .3)
    cov = m.step(a, .50, .74) * .85 + m.step(b, .52, .85) * .38
    cov = m.math("MINIMUM", cov, 1.0) * m.step(z, .005, .10)
    sun = m.vec(math.sin(SUN_AZ) * math.cos(SUN_EL), math.cos(SUN_AZ) * math.cos(SUN_EL), math.sin(SUN_EL))
    near = m.math("MAXIMUM", S(m, m.n("ShaderNodeVectorMath", 1, {"operation": "DOT_PRODUCT"}, i0=d, i1=sun).s), 0)
    lit = .60 + m.math("POWER", near, 6.0) * .9 + m.math("POWER", near, 90.0) * 1.8
    thick = m.step(a, .60, .86)
    cloud = m.blend(thick, (1.0, .83, .68), (.50, .52, .62)) * (lit * (1.25 - thick * .55)) * 3.0
    disc = m.step(near, .99990, .99998)
    col = m.blend(cov * (1 - disc) * .85, base, cloud)
    seen = m.n("ShaderNodeLightPath")                                                # seen straight it is darker than in the water, so the sun stands out
    m.end(m.n("ShaderNodeBackground", 0, None, Color=col, Strength=.060 - seen * (1 - disc) * .032))


sky()
L = bpy.data.lights.new("back sky", "AREA")                                        # bright cloud behind the camera: opens the shaded side and shines in the stone
L.shape, L.size, L.size_y, L.energy, L.color = "RECTANGLE", 26, 14, 8000, (.74, .84, 1.0)
o = bpy.data.objects.new("back sky", L)
o.location, o.rotation_euler = (4, -24, 15), (math.radians(63), 0, 0)
o.visible_camera = False
SC.collection.objects.link(o)

L = bpy.data.lights.new("sun on the steps", "SUN")                                 # the same sun for the escalator alone: here the portal does not stand in its way
L.energy, L.color, L.angle = 9.0, (1.0, .74, .45), math.radians(2.2)
EL, AZ = math.radians(17.5), math.radians(-11.0)                                   # turned a little towards the camera, so its path lies on the steps
o = bpy.data.objects.new("sun on the steps", L)
o.rotation_euler = Vector((math.sin(AZ) * math.cos(EL), math.cos(AZ) * math.cos(EL), math.sin(EL))).to_track_quat("Z", "Y").to_euler()
SC.collection.objects.link(o)
o.visible_diffuse = o.visible_transmission = False                                 # only what shines
own = bpy.data.collections.new("lit by it")
for x in bpy.data.objects:
    if x.name.split(".")[0].rstrip("0123456789") in ("step", "bed", "skirt", "deck", "side", "rail", "holder", "pane", "cut"):
        own.objects.link(x)
free = bpy.data.collections.new("in its way")                                       # nothing that counts: the sun is lower than the slope, so each step would shade the next
free.objects.link(bpy.data.objects["belly"])
o.light_linking.receiver_collection, o.light_linking.blocker_collection = own, free

# ---------------------------------------------------------------- camera and render
C = bpy.data.cameras.new("cam")
cam = bpy.data.objects.new("cam", C)
SC.collection.objects.link(cam)
SC.camera = cam
cam.location, cam.rotation_euler = CAM, (math.pi / 2, 0, math.radians(9.0))
C.sensor_fit, C.sensor_height = "VERTICAL", 36
LO, HI = -.90, .40                                                                 # how far down and up it sees, as slopes; it looks level, so upright lines stay upright
C.lens = 36 / (HI - LO)
C.shift_y = (HI + LO) / 2 / (HI - LO)
C.clip_end = 30000
C.dof.use_dof, C.dof.focus_distance, C.dof.aperture_fstop = True, 10.5, 16

R = SC.render
R.engine = "CYCLES"
R.resolution_x, R.resolution_y, R.resolution_percentage = W, H, round(A.scale * 100)
R.film_transparent = False
R.use_persistent_data = not A.rebuild
R.image_settings.file_format, R.image_settings.color_depth = "PNG", "16"
R.image_settings.compression = 15
Y = SC.cycles
Y.device = "GPU"
pr = bpy.context.preferences.addons["cycles"].preferences
pr.compute_device_type = "METAL"
pr.get_devices()
for d in pr.devices:
    d.use = d.type == "METAL"
Y.samples, Y.use_adaptive_sampling, Y.adaptive_threshold = A.samples, True, .03
Y.use_denoising, Y.denoiser, Y.denoising_input_passes = True, "OPENIMAGEDENOISE", "RGB_ALBEDO_NORMAL"
Y.denoising_use_gpu = True
Y.use_auto_tile, Y.tile_size = True, A.tile
Y.seed, Y.use_animated_seed = 3, False
Y.max_bounces, Y.diffuse_bounces, Y.glossy_bounces, Y.transmission_bounces, Y.volume_bounces, Y.transparent_max_bounces = 14, 3, 5, 12, 0, 24
Y.caustics_reflective = Y.caustics_refractive = False
Y.sample_clamp_indirect, Y.sample_clamp_direct = 6.0, 60.0
Y.blur_glossy = .4
SC.view_settings.view_transform = "AgX"
SC.view_settings.look = "AgX - Medium High Contrast"
SC.view_settings.exposure = .05
if A.crop:
    R.use_border, R.use_crop_to_border = True, True
    R.border_min_x, R.border_max_x, R.border_min_y, R.border_max_y = map(float, A.crop.split(","))


def moment(t):
    t = t % LOOP
    for sock, f in CLOCK:
        sock.default_value = f(t)
    q = t * SPEED / PITCH
    for i, (a, b) in enumerate(STEPS):
        s = S_START + (i + q % 1) * PITCH
        k = (i - int(q)) % round(LOOP * SPEED / PITCH)                             # which step this is: it keeps its own ripples on its way up
        y, z, _ = way(s)
        for o in (a, b):
            o.location = (0, y, z)
            o.pass_index = k
        a["k"] = b["k"] = k
    motes(t)
    sea(t)


def main():
    os.makedirs(A.out, exist_ok=True)
    if A.times:
        jobs = [(float(x), f"t{float(x):05.2f}") for x in A.times.split(",")]
    else:
        lo, hi = map(int, A.range.split(":"))
        jobs = [(i / A.fps, f"f{i:05d}") for i in range(lo, hi)]
    for t, name in jobs:
        f = os.path.abspath(f"{A.out}/{name}.png")
        if os.path.exists(f) and not A.times:
            continue
        a = time.time()
        moment(t)
        R.filepath = f + ".part.png"
        bpy.ops.render.render(write_still=True)
        os.replace(f + ".part.png", f)
        print(f"DONE {name} {time.time() - a:.1f}s", flush=True)


main()
