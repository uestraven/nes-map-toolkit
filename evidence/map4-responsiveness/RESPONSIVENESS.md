# Studio responsiveness, measured

Engine `(not a git checkout)`, bank 8192 bytes, 12 repeats per figure, every clock inside the page.

**Five constraints decide whether a map is legal**, all from the engine's configuration: the one-screen minimum, `max_map_width_metatiles` (255), `max_map_height_metatiles` (128), the **per-map** budget `max_map_encoded_bytes` (8000), and the aggregate bank (8192) including map-table entries. The per-map budget is separate from the bank, so a map can fit the cartridge and still be refused on its own.

A 255x128 map encodes to **32919 bytes** and cannot exist. The widest and tallest LEGAL maps are **255x31** (7990 bytes) and **60x128** (7959 bytes); each was put through the actual compiler before a stopwatch started.

Budgets: instant <= 100 ms, acceptable <= 250 ms, defect > 1000 ms.

## the fixture, 32x24

839 encoded bytes. Compiler validation passed before measuring.

| | p50 ms | p95 ms | max ms | verdict | |
|---|---:|---:|---:|---|---|
| startup (navigate to ready) | 327.86 | 327.86 | 327.86 | n/a -- once per session | wall clock |
| redraw at 1x (drawMap) | 1.0 | 2.0 | 6.0 | instant |  |
| redraw at 2x (drawMap) | 2.0 | 5.0 | 5.0 | instant |  |
| pencil: one cell, press to answer | 42.0 | 55.0 | 65.0 | instant |  |
| pencil: a 16-cell drag, press to answer | 44.0 | 65.0 | 87.0 | instant |  |
| fill: a 12x8 region, press to answer | 45.0 | 65.0 | 66.0 | instant | the biggest manual gesture there is |
| terrain preview: ONE pointer move | 39.0 | 49.0 | 51.0 | instant | the ghost keeping up with the pointer |
| terrain gesture: a 12-cell drag, every preview | 455.0 | 508.0 | 508.0 | instant | press, 12 previews, nothing committed; 12 moves, 42.33 ms each at p95 |
| terrain apply: the same 12 cells | 46.0 | 49.0 | 49.0 | instant |  |
| building preview: a 5x4 cottage | 49.0 | 91.0 | 128.0 | instant |  |
| snapshot WITH rows | 31 | 33 | 33 | instant | 55,137 bytes |
| snapshot without rows | 31 | 32 | 32 | instant | 53,417 bytes |
| project save (Ctrl+S) | 83.0 | 128.0 | 128.0 | acceptable | not interactive: a deliberate act with a chip |


## the widest LEGAL map, 255x31

7990 encoded bytes. Compiler validation passed before measuring.

| | p50 ms | p95 ms | max ms | verdict | |
|---|---:|---:|---:|---|---|
| startup (navigate to ready) | 257.31 | 257.31 | 257.31 | n/a -- once per session | wall clock |
| redraw at 1x (drawMap) | 10.0 | 13.0 | 13.0 | instant |  |
| redraw at 2x (drawMap) | 31.0 | 41.0 | 45.0 | instant |  |
| pencil: one cell, press to answer | 54.5 | 78.0 | 172.0 | instant |  |
| pencil: a 16-cell drag, press to answer | 51.0 | 64.0 | 64.0 | instant |  |
| fill: a 12x8 region, press to answer | 48.5 | 63.0 | 67.0 | instant | the biggest manual gesture there is |
| terrain preview: ONE pointer move | 75.0 | 95.0 | 99.0 | instant | the ghost keeping up with the pointer |
| terrain gesture: a 12-cell drag, every preview | 1010.0 | 1130.0 | 1130.0 | instant | press, 12 previews, nothing committed; 12 moves, 94.17 ms each at p95 |
| terrain apply: the same 12 cells | 54.0 | 116.0 | 116.0 | acceptable |  |
| building preview: a 5x4 cottage | 47.0 | 56.0 | 92.0 | instant |  |
| snapshot WITH rows | 6 | 10 | 10 | instant | 55,957 bytes |
| snapshot without rows | 5 | 6 | 6 | instant | 39,907 bytes |
| project save (Ctrl+S) | 79.0 | 134.0 | 134.0 | acceptable | not interactive: a deliberate act with a chip |


## the tallest LEGAL map, 60x128

7959 encoded bytes. Compiler validation passed before measuring.

| | p50 ms | p95 ms | max ms | verdict | |
|---|---:|---:|---:|---|---|
| startup (navigate to ready) | 259.59 | 259.59 | 259.59 | n/a -- once per session | wall clock |
| redraw at 1x (drawMap) | 10.0 | 14.0 | 18.0 | instant |  |
| redraw at 2x (drawMap) | 32.5 | 46.0 | 51.0 | instant |  |
| pencil: one cell, press to answer | 47.5 | 80.0 | 81.0 | instant |  |
| pencil: a 16-cell drag, press to answer | 43.5 | 81.0 | 138.0 | instant |  |
| fill: a 12x8 region, press to answer | 41.0 | 55.0 | 59.0 | instant | the biggest manual gesture there is |
| terrain preview: ONE pointer move | 65.5 | 76.0 | 97.0 | instant | the ghost keeping up with the pointer |
| terrain gesture: a 12-cell drag, every preview | 850.0 | 1013.0 | 1013.0 | instant | press, 12 previews, nothing committed; 12 moves, 84.42 ms each at p95 |
| terrain apply: the same 12 cells | 55.0 | 214.0 | 214.0 | acceptable |  |
| building preview: a 5x4 cottage | 41.5 | 57.0 | 61.0 | instant |  |
| snapshot WITH rows | 6 | 10 | 10 | instant | 56,301 bytes |
| snapshot without rows | 6 | 6 | 6 | instant | 39,925 bytes |
| project save (Ctrl+S) | 77.0 | 106.0 | 106.0 | acceptable | not interactive: a deliberate act with a chip |


## STRESS, not a legal map: 61x128

8087 encoded bytes. **NOT A LEGAL MAP** — retained as stress evidence only, excluded from the verdict and from compiler validation.

| | p50 ms | p95 ms | max ms | verdict | |
|---|---:|---:|---:|---|---|
| startup (navigate to ready) | 256.68 | 256.68 | 256.68 | n/a -- once per session | wall clock |
| redraw at 1x (drawMap) | 13.0 | 17.0 | 17.0 | instant |  |
| redraw at 2x (drawMap) | 30.0 | 41.0 | 41.0 | instant |  |
| pencil: one cell, press to answer | 47.5 | 69.0 | 74.0 | instant |  |
| pencil: a 16-cell drag, press to answer | 50.0 | 79.0 | 86.0 | instant |  |
| fill: a 12x8 region, press to answer | 48.5 | 56.0 | 67.0 | instant | the biggest manual gesture there is |
| terrain preview: ONE pointer move | 81.5 | 104.0 | 111.0 | acceptable | the ghost keeping up with the pointer |
| terrain gesture: a 12-cell drag, every preview | 974.0 | 996.0 | 996.0 | instant | press, 12 previews, nothing committed; 12 moves, 83.0 ms each at p95 |
| terrain apply: the same 12 cells | 61.0 | 88.0 | 88.0 | instant |  |
| building preview: a 5x4 cottage | 51.0 | 78.0 | 85.0 | instant |  |
| snapshot WITH rows | 7 | 9 | 9 | instant | 58,621 bytes |
| snapshot without rows | 6 | 7 | 7 | instant | 41,989 bytes |
| project save (Ctrl+S) | 83.0 | 128.0 | 128.0 | acceptable | not interactive: a deliberate act with a chip |

