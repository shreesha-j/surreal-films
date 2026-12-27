#!/bin/sh
# The full film: 2160x3840, 60 fps, 240 pictures that repeat. Finished pictures are kept, so it can be stopped and started again.
# When the Mac runs short of memory the render stops by itself, waits until there is room, and goes on.
cd "$(dirname "$0")"
mkdir -p out/frames
free() { memory_pressure -Q | awk '/percentage/{print $5+0}'; }
blender=/Applications/Blender.app/Contents/MacOS/Blender
b=
trap '[ -n "$b" ] && kill $b 2>/dev/null; exit 1' INT TERM
bad=0
while [ "$(ls out/frames | grep -c '^f[0-9]*\.png$')" -lt 240 ]; do
  while [ "$(free)" -lt 30 ]; do sleep 30; done
  nice $blender -b --factory-startup --python-exit-code 1 --python scene.py -- --range 0:240 --fps 60 --samples ${SAMPLES:-40} --out out/frames >> out/render.log 2>&1 &
  b=$!
  short=0
  while kill -0 $b 2>/dev/null; do
    if [ "$(free)" -lt 10 ]; then short=1; echo "PAUSED: memory short" >> out/render.log; kill $b; fi
    sleep 10
  done
  wait $b
  if [ $? -ne 0 ] && [ $short -eq 0 ]; then bad=$((bad + 1)); [ $bad -ge 3 ] && { tail -5 out/render.log; exit 1; }; fi
done
../../../../.claude/skills/ditto-real-art/.venv/bin/python finish.py --src out/frames --fps 60 --times 5 --out out/sea_escalator_4k.mp4
