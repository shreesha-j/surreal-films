"""Finish: glow round the sun and the portal, a warmer grade, darker corners, sound; the loop is repeated to the wanted length.

python finish.py --src out/frames --fps 60 --times 5 --out out/sea_escalator_4k.mp4
python finish.py --still out/test/t01.00.png --out out/still.png
"""
import argparse
import glob
import subprocess
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

cv2.setNumThreads(1)
RATE = 48000
SUN = (.2463, .0979)                         # where it stands in the picture, from the left and from the top


def grade(im):
    """16-bit picture in, 8-bit out; a still, tiny pattern hides the steps in the sky."""
    H, W = im.shape[:2]
    a = im[..., :3].astype(np.float32) / 65535
    s = cv2.resize(a, (W // 4, H // 4), interpolation=cv2.INTER_AREA)
    l = s @ np.float32([.11, .59, .30])
    hot = s * np.clip((l - .80) / .20, 0, 1)[..., None] ** 2
    violet = s * np.clip((np.minimum(s[..., 0], s[..., 2]) - s[..., 1] - .12) * 2.2, 0, 1)[..., None]
    glow = np.zeros_like(s)
    for r, k, v in ((.006, .16, .22), (.022, .14, .16), (.075, .12, .10)):
        glow += cv2.GaussianBlur(hot, (0, 0), r * H / 4) * k * np.float32([.62, .88, 1.12]) + cv2.GaussianBlur(violet, (0, 0), r * H / 4) * v
    v, u = np.mgrid[0:H // 4, 0:W // 4].astype(np.float32)                          # the glare of the sun; the camera stands still, so its place is known
    d = np.hypot(u / (W // 4) - SUN[0], (v / (H // 4) - SUN[1]) * H / W)
    for r, k in ((.012, .95), (.045, .42), (.17, .24)):
        glow += (k * np.exp(-(d / r) ** (1.6 if r < .02 else 1.0)))[..., None] * np.float32([.60, .86, 1.05])
    glow = cv2.resize(glow, (W, H), interpolation=cv2.INTER_LINEAR)
    a = 1 - (1 - np.clip(a, 0, 1)) * (1 - np.clip(glow, 0, 1))
    l = (a @ np.float32([.11, .59, .30]))[..., None]
    a = l + (a - l) * 1.10
    w = np.clip((l - .35) / .6, 0, 1)                                               # light parts warm, dark parts a little cool
    w = w * np.clip((1.0 - l) / .12, 0, 1)                                          # pure white stays white
    a = a * (1 + w * np.float32([-.085, .0, .045]) + (1 - w) * np.float32([.02, .0, -.015]))
    a = np.clip(a, 0, 1)
    a = a + .10 * (a * a * (3 - 2 * a) - a)
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    a *= (1 - .13 * np.clip(((x / W - .5) ** 2 * 1.5 + (y / H - .47) ** 2 * 1.6) * 1.7, 0, 1) ** 1.3)[..., None]
    n = np.random.default_rng(1).random((H, W, 1), np.float32) - .5
    return np.clip(a * 255 + .5 + n * .9, 0, 255).astype(np.uint8)


def sound(seconds, loop, step, path):
    """Sea, water that falls from step to step, the motor, the portal. Made from waves that fit the length, so it repeats too."""
    n = int(seconds * RATE)
    f = np.fft.rfftfreq(n, 1 / RATE)
    t = np.arange(n) / RATE
    g = np.random.default_rng(4)

    def noise(lo, hi, slope):
        a = (g.normal(size=len(f)) + 1j * g.normal(size=len(f))) * np.maximum(f, 20) ** slope
        a *= 1 / (1 + (lo / np.maximum(f, 1)) ** 4) / (1 + (f / hi) ** 4)
        x = np.fft.irfft(a, n)
        return x / x.std()

    out = []
    for side in (0, 1):
        ph = side * .9
        swell = .55 + .30 * np.sin(2 * np.pi * t * round(seconds / 6.5) / seconds + ph) + .15 * np.sin(2 * np.pi * t * round(seconds / 3.9) / seconds + 2 + ph)
        sea = noise(90, 900, -.75) * swell ** 1.6 * .15 + noise(900, 5200, -.35) * swell ** 2.6 * .050
        beat = .62 + .38 * np.maximum(0, np.cos(2 * np.pi * t / step + ph * .3)) ** 3
        fall = noise(1100, 6800, -.25) * beat * .026
        hum = sum(np.sin(2 * np.pi * round(q * seconds) / seconds * t + p + ph) * k for q, p, k in ((50, 0, .020), (100, 1, .014), (150, .4, .006), (200, 2, .004))) * (.85 + .15 * np.cos(2 * np.pi * t / step))
        por = sum(np.sin(2 * np.pi * round((q + side * .35) * seconds) / seconds * t + 1.2 * np.sin(2 * np.pi * t / loop + q)) * k for q, k in ((73.4, .040), (110.3, .024), (146.9, .013), (220.6, .006))) * (.7 + .3 * np.sin(2 * np.pi * t / loop + 1))
        out.append(sea + fall + hum + por + noise(300, 1500, -.4) * .012 * (.5 + .5 * np.sin(2 * np.pi * t / loop)))
    a = np.stack(out, -1)
    a = np.tanh(a / np.abs(a).max() * 1.5) * .75
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "f32le", "-ar", str(RATE), "-ac", "2", "-i", "-", "-c:a", "pcm_s24le", path], input=a.astype("<f4").tobytes(), check=True)


def main():
    p = argparse.ArgumentParser()
    for k, v in (("src", "out/frames"), ("fps", 60), ("times", 5), ("out", "out/sea_escalator_4k.mp4"), ("still", ""), ("crf", 15), ("loop", 4.0), ("step", .8)):
        p.add_argument("--" + k, type=type(v), default=v)
    a = p.parse_args()
    if a.still:
        cv2.imwrite(a.out, grade(cv2.imread(a.still, -1)))
        return
    files = sorted(glob.glob(a.src + "/f*[0-9].png"))
    assert len(files) == round(a.loop * a.fps), f"{len(files)} pictures, {round(a.loop * a.fps)} wanted"
    H, W = cv2.imread(files[0]).shape[:2]
    one = a.out.replace(".mp4", "_loop.mp4")
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(a.fps), "-i", "-", "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
           "-c:v", "libx264", "-preset", "slow", "-crf", str(a.crf), "-threads", "6", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-movflags", "+faststart", one]
    q = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    with ThreadPoolExecutor(4) as pool:
        for i in range(0, len(files), 8):
            for f in pool.map(lambda x: grade(cv2.imread(x, -1)), files[i:i + 8]):
                q.stdin.write(f.tobytes())
    q.stdin.close()
    assert q.wait() == 0
    wav = a.out.replace(".mp4", ".wav")
    sound(a.loop * a.times, a.loop, a.step, wav)
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-stream_loop", str(a.times - 1), "-i", one, "-i", wav, "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-af", "loudnorm=I=-18:TP=-2:LRA=9", "-ar", "48000", "-c:a", "aac", "-b:a", "256k", "-t", str(a.loop * a.times), "-movflags", "+faststart", a.out], check=True)


main()
