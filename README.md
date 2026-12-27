# surreal-films

Static-camera surreal short films, made entirely by code in Blender (Cycles) from Python: no footage, no photos, no
game files. One folder per film.

| # | Film | Folder | Made |
|---|---|---|---|
| 01 | **Sea escalator**: an escalator of sea water rises out of the open sea, the sun in its steps, into an obsidian portal | [`sea-escalator/`](sea-escalator/) | 2026-12-26 to 12-27, 4K |

![Sea escalator, a still from the film](docs/stills/sea-escalator.jpg)

## Make a film

    cd sea-escalator
    ./look.sh 1.0        # one test picture at 1.0 s -> out/look.jpg
    ./film.sh            # the full 4K film into out/ (long; can be stopped and started again)

Needs Blender at `/Applications/Blender.app`. Renders go into `<film>/out/`, which is not kept in git.

## Not in this repo

Videos and sounds never go to GitHub. The finished films (4K, 1080p, 4K loop) and the soundtrack are on the owner's
Google Drive, folder `films/surreal-films` (rclone remote `gdrive-personal:films`). Render frames were not kept:
`film.sh` makes them again.
