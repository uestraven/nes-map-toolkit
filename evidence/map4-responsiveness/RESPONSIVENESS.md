# Studio responsiveness, measured

Engine `(not a git checkout)`, bank 8192 bytes, 12 repeats per figure, every clock inside the page.

**Five constraints decide whether a map is legal**, all from the engine's configuration: the one-screen minimum, `max_map_width_metatiles` (255), `max_map_height_metatiles` (128), the **per-map** budget `max_map_encoded_bytes` (8000), and the aggregate bank (8192) including map-table entries. The per-map budget is separate from the bank, so a map can fit the cartridge and still be refused on its own.

A 255x128 map encodes to **32919 bytes** and cannot exist. The widest and tallest LEGAL maps are **255x31** (7990 bytes) and **60x128** (7959 bytes); each was put through the actual compiler before a stopwatch started.

Budgets: instant <= 100 ms, acceptable <= 250 ms, defect > 1000 ms.

## the fixture, 32x24

839 encoded bytes. Compiler validation passed before measuring.

| | p50 ms | p95 ms | max ms | verdict | |
|---|---:|---:|---:|---|---|
| startup (navigate to ready) | 675.58 | 675.58 | 675.58 | n/a -- once per session | wall clock |
| redraw at 1x (drawMap) | 1.0 | 3.0 | 5.0 | instant |  |
| redraw at 2x (drawMap) | 3.0 | 5.0 | 6.0 | instant |  |
| pencil: one cell, press to answer | 98.0 | 141.0 | 170.0 | acceptable |  |
| pencil: a 16-cell drag, press to answer | 97.0 | 141.0 | 244.0 | acceptable |  |
| fill: a 12x8 region, press to answer | 127.0 | 150.0 | 150.0 | acceptable | the biggest manual gesture there is |
| terrain preview: ONE pointer move | 81.5 | 235.0 | 323.0 | acceptable | the ghost keeping up with the pointer |
| terrain gesture: a 12-cell drag, every preview | 1187.0 | 1524.0 | 1524.0 | acceptable | press, 12 previews, nothing committed; 12 moves, 127.0 ms each at p95 |
| terrain apply: the same 12 cells | 124.0 | 143.0 | 143.0 | acceptable |  |
| building preview: a 5x4 cottage | 81.5 | 176.0 | 180.0 | acceptable |  |
| snapshot WITH rows | 116 | 195 | 195 | acceptable | 55,899 bytes |
| snapshot without rows | 99 | 196 | 196 | acceptable | 54,179 bytes |
| project save (Ctrl+S) | 175.0 | 231.0 | 231.0 | acceptable | not interactive: a deliberate act with a chip |


## the widest LEGAL map, 255x31

7990 encoded bytes. Compiler validation passed before measuring.

| | p50 ms | p95 ms | max ms | verdict | |
|---|---:|---:|---:|---|---|
| startup (navigate to ready) | 511.49 | 511.49 | 511.49 | n/a -- once per session | wall clock |
| redraw at 1x (drawMap) | 13.0 | 20.0 | 20.0 | instant |  |
| redraw at 2x (drawMap) | 36.0 | 49.0 | 51.0 | instant |  |
| pencil: one cell, press to answer | 60.5 | 67.0 | 77.0 | instant |  |
| pencil: a 16-cell drag, press to answer | 61.5 | 128.0 | 165.0 | acceptable |  |
| fill: a 12x8 region, press to answer | 60.0 | 71.0 | 78.0 | instant | the biggest manual gesture there is |
| terrain preview: ONE pointer move | 92.5 | 103.0 | 108.0 | acceptable | the ghost keeping up with the pointer |
| terrain gesture: a 12-cell drag, every preview | 1113.0 | 1280.0 | 1280.0 | acceptable | press, 12 previews, nothing committed; 12 moves, 106.67 ms each at p95 |
| terrain apply: the same 12 cells | 54.0 | 171.0 | 171.0 | acceptable |  |
| building preview: a 5x4 cottage | 53.0 | 68.0 | 73.0 | instant |  |
| snapshot WITH rows | 8 | 11 | 11 | instant | 56,719 bytes |
| snapshot without rows | 7 | 7 | 7 | instant | 40,669 bytes |
| project save (Ctrl+S) | 94.0 | 128.0 | 128.0 | acceptable | not interactive: a deliberate act with a chip |


## the tallest LEGAL map, 60x128

7959 encoded bytes. Compiler validation passed before measuring.

| | p50 ms | p95 ms | max ms | verdict | |
|---|---:|---:|---:|---|---|
| startup (navigate to ready) | 424.1 | 424.1 | 424.1 | n/a -- once per session | wall clock |
| redraw at 1x (drawMap) | 14.0 | 18.0 | 20.0 | instant |  |
| redraw at 2x (drawMap) | 33.0 | 48.0 | 50.0 | instant |  |
| pencil: one cell, press to answer | 53.5 | 69.0 | 165.0 | instant |  |
| pencil: a 16-cell drag, press to answer | 53.5 | 76.0 | 90.0 | instant |  |
| fill: a 12x8 region, press to answer | 50.0 | 55.0 | 67.0 | instant | the biggest manual gesture there is |
| terrain preview: ONE pointer move | 73.5 | 90.0 | 93.0 | instant | the ghost keeping up with the pointer |
| terrain gesture: a 12-cell drag, every preview | 1071.0 | 1113.0 | 1113.0 | instant | press, 12 previews, nothing committed; 12 moves, 92.75 ms each at p95 |
| terrain apply: the same 12 cells | 56.0 | 139.0 | 139.0 | acceptable |  |
| building preview: a 5x4 cottage | 56.5 | 63.0 | 66.0 | instant |  |
| snapshot WITH rows | 8 | 15 | 15 | instant | 57,063 bytes |
| snapshot without rows | 9 | 10 | 10 | instant | 40,687 bytes |
| project save (Ctrl+S) | 97.0 | 111.0 | 111.0 | acceptable | not interactive: a deliberate act with a chip |


## STRESS, not a legal map: 61x128

8087 encoded bytes. **NOT A LEGAL MAP** — retained as stress evidence only, excluded from the verdict and from compiler validation.

| | p50 ms | p95 ms | max ms | verdict | |
|---|---:|---:|---:|---|---|
| startup (navigate to ready) | 513.64 | 513.64 | 513.64 | n/a -- once per session | wall clock |
| redraw at 1x (drawMap) | 15.5 | 18.0 | 19.0 | instant |  |
| redraw at 2x (drawMap) | 35.0 | 48.0 | 48.0 | instant |  |
| pencil: one cell, press to answer | 55.5 | 65.0 | 193.0 | instant |  |
| pencil: a 16-cell drag, press to answer | 57.5 | 74.0 | 76.0 | instant |  |
| fill: a 12x8 region, press to answer | 58.5 | 74.0 | 78.0 | instant | the biggest manual gesture there is |
| terrain preview: ONE pointer move | 87.5 | 147.0 | 234.0 | acceptable | the ghost keeping up with the pointer |
| terrain gesture: a 12-cell drag, every preview | 1022.0 | 1080.0 | 1080.0 | instant | press, 12 previews, nothing committed; 12 moves, 90.0 ms each at p95 |
| terrain apply: the same 12 cells | 71.0 | 255.0 | 255.0 | slow |  |
| building preview: a 5x4 cottage | 55.5 | 70.0 | 80.0 | instant |  |
| snapshot WITH rows | 10 | 10 | 10 | instant | 59,383 bytes |
| snapshot without rows | 9 | 9 | 9 | instant | 42,751 bytes |
| project save (Ctrl+S) | 92.0 | 148.0 | 148.0 | acceptable | not interactive: a deliberate act with a chip |

