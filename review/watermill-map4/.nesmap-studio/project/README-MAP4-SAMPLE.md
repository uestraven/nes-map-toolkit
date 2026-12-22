# Watermill — MAP-4 review sample

An independent, writable copy with the terrain brushes ready to use.
Nothing is pre-drawn: the maps are the fixture's own.

    ./studio --project review/watermill-map4 \
             --engine /local/home/paulcoh/workplace/nes-map-toolkit/build/engine-m2f6

* made from: `fixtures/watermill-art`
* rules: `rules/watermill-starter.json` — 6 brushes
* presets: `rules/watermill-buildings.json` — cottage, watermill, workshop
* map tiles added for the brushes: 72 (20 -> 92 of 256)
* 8x8 tiles added: 0 (39 of 128, unchanged)
* graphics memory: 624 of 2048, unchanged

## Resetting it

`python3 tools/make_map4_sample.py --force` puts it back exactly as it is now.
It refuses without `--force` once you have edited it.

## What is safe

There is no symlink anywhere in this copy, so no save it performs can reach
the engine checkout, the source fixtures or any other project.
