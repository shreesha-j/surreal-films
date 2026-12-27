# Sea escalator

A fixed camera looks at an escalator that rises out of the open sea. Its steps are sea water, the sun is reflected in them, and it runs into an obsidian portal like the one in Minecraft, made as if it were real. The 4 second loop has no seam.

Everything is made by code in Blender (Cycles) and Python: no footage, no photos, no game files.

| File | What it does |
|---|---|
| `scene.py` | builds the scene and renders pictures |
| `finish.py` | glow, colour, sound, repeats the loop and writes the film |
| `look.sh 1.0` | one test picture at 1.0 s, whole and in two parts, in `out/look.jpg` |
| `film.sh` | the full 4K film; can be stopped and started again |

```bash
cd projects/creative/surreal-films/sea-escalator && ./film.sh
```

After a change to `scene.py`, move `out/frames` away first, or the old pictures are used again.

Easy to change at the top of `scene.py`: `SPEED` and `PITCH` (a whole number of steps must fit into `LOOP`), `CAM`, `SUN_EL`, `SUN_AZ`. If the sun or the camera moves, set `SUN` in `finish.py` to its new place in the picture.

One liberty: a sun this low cannot really reach steps that climb towards it, because each step shades the next. A second sun lights only the shine on the escalator and is not blocked.

The idea of putting unlike things together comes from the image collections shown by Vic Chang (@itsvicchang), instagram.com/reel/DhTVp0Xvmv1.

Finished files in `out/`: `sea_escalator_4k.mp4` (20 s with sound), `sea_escalator_1080.mp4` (small copy), `sea_escalator_4k_loop.mp4` (one silent 4 s loop), `still.png` (one 4K picture). The render takes about 4 hours; leave the lid open, because a closed lid puts the Mac to sleep.
