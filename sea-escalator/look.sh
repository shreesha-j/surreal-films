#!/bin/sh
# ./look.sh TIME [scale] [samples] -> out/look.jpg: the whole picture and two parts of it
cd "$(dirname "$0")"
nice blender -b --factory-startup --python-exit-code 1 --python scene.py -- --times $1 --scale ${2:-.5} --samples ${3:-48} --out out/test 2>&1 | grep -E "DONE|Error|Traceback|line " | grep -v Deprec
f=out/test/t$(printf %05.2f $1).png
ffmpeg -nostdin -v error -y -i $f -filter_complex "split=3[a][b][c];[a]scale=844:1500[a];[b]crop=iw*.463:iw*.347:iw*.153:iw*1.25,scale=1000:750[b];[c]crop=iw*.463:iw*.347:iw*.333:iw*.33,scale=1000:750[c];[b][c]vstack[d];[a][d]hstack" out/look.jpg
