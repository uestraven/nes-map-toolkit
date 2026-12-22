# Studio responsiveness, measured

Engine `(not a git checkout)`, bank 8192 bytes, 12 repeats per figure, every clock inside the page.

**Five constraints decide whether a map is legal**, all from the engine's configuration: the one-screen minimum, `max_map_width_metatiles` (255), `max_map_height_metatiles` (128), the **per-map** budget `max_map_encoded_bytes` (8000), and the aggregate bank (8192) including map-table entries. The per-map budget is separate from the bank, so a map can fit the cartridge and still be refused on its own.

A 255x128 map encodes to **32919 bytes** and cannot exist. The widest and tallest LEGAL maps are **255x31** (7990 bytes) and **60x128** (7959 bytes); each was put through the actual compiler before a stopwatch started.

Budgets: instant <= 100 ms, acceptable <= 250 ms, defect > 1000 ms.

## the fixture, 32x24

839 encoded bytes. Compiler validation passed before measuring.

| | p50 ms | p95 ms | max ms | verdict | |
|---|---:|---:|---:|---|---|
| startup (navigate to ready) | 565.82 | 565.82 | 565.82 | n/a -- once per session | wall clock |
| redraw at 1x (drawMap) | 1.0 | 2.0 | 4.0 | instant |  |
| redraw at 2x (drawMap) | 2.0 | 5.0 | 6.0 | instant |  |
| pencil: one cell, press to answer | 74.5 | 87.0 | 87.0 | instant |  |
| pencil: a 16-cell drag, press to answer | 75.5 | 82.0 | 83.0 | instant |  |
| fill: a 12x8 region, press to answer | 74.0 | 79.0 | 81.0 | instant | the biggest manual gesture there is |
| terrain preview: ONE pointer move | 68.0 | 71.0 | 76.0 | instant | the ghost keeping up with the pointer |
| terrain gesture: a 12-cell drag, every preview | 873.0 | 1357.0 | 1357.0 | acceptable | press, 12 previews, nothing committed; 12 moves, 113.08 ms each at p95 |
| terrain apply: the same 12 cells | 68.0 | 82.0 | 82.0 | instant |  |
| building preview: a 5x4 cottage | 66.0 | 79.0 | 182.0 | instant |  |
| snapshot WITH rows | 96 | 101 | 101 | acceptable | 55,899 bytes |
| snapshot without rows | 97 | 97 | 97 | instant | 54,179 bytes |
| project save (Ctrl+S) | 117.0 | 167.0 | 167.0 | acceptable | not interactive: a deliberate act with a chip |


## the widest LEGAL map, 255x31

7990 encoded bytes. Compiler validation passed before measuring.

| | p50 ms | p95 ms | max ms | verdict | |
|---|---:|---:|---:|---|---|
| startup (navigate to ready) | 338.66 | 338.66 | 338.66 | n/a -- once per session | wall clock |
| redraw at 1x (drawMap) | 10.0 | 14.0 | 14.0 | instant |  |
| redraw at 2x (drawMap) | 30.0 | 39.0 | 45.0 | instant |  |
| pencil: one cell, press to answer | 48.5 | 78.0 | 113.0 | instant |  |
| pencil: a 16-cell drag, press to answer | 46.0 | 49.0 | 52.0 | instant |  |
| fill: a 12x8 region, press to answer | 45.5 | 52.0 | 52.0 | instant | the biggest manual gesture there is |
| terrain preview: ONE pointer move | 69.5 | 77.0 | 79.0 | instant | the ghost keeping up with the pointer |
| terrain gesture: a 12-cell drag, every preview | 868.0 | 1128.0 | 1128.0 | instant | press, 12 previews, nothing committed; 12 moves, 94.0 ms each at p95 |
| terrain apply: the same 12 cells | 50.0 | 82.0 | 82.0 | instant |  |
| building preview: a 5x4 cottage | 46.0 | 64.0 | 75.0 | instant |  |
| snapshot WITH rows | 7 | 9 | 9 | instant | 56,719 bytes |
| snapshot without rows | 6 | 6 | 6 | instant | 40,669 bytes |
| project save (Ctrl+S) | 77.0 | 107.0 | 107.0 | acceptable | not interactive: a deliberate act with a chip |


## the tallest LEGAL map, 60x128

7959 encoded bytes. Compiler validation passed before measuring.

| | p50 ms | p95 ms | max ms | verdict | |
|---|---:|---:|---:|---|---|
| startup (navigate to ready) | 256.6 | 256.6 | 256.6 | n/a -- once per session | wall clock |
| redraw at 1x (drawMap) | 9.0 | 12.0 | 14.0 | instant |  |
| redraw at 2x (drawMap) | 24.0 | 42.0 | 44.0 | instant |  |
| pencil: one cell, press to answer | 41.5 | 53.0 | 56.0 | instant |  |
| pencil: a 16-cell drag, press to answer | 44.0 | 63.0 | 185.0 | instant |  |
| fill: a 12x8 region, press to answer | 41.0 | 44.0 | 51.0 | instant | the biggest manual gesture there is |
| terrain preview: ONE pointer move | 60.0 | 63.0 | 68.0 | instant | the ghost keeping up with the pointer |
| terrain gesture: a 12-cell drag, every preview | 795.0 | 964.0 | 964.0 | instant | press, 12 previews, nothing committed; 12 moves, 80.33 ms each at p95 |
| terrain apply: the same 12 cells | 52.0 | 232.0 | 232.0 | acceptable |  |
| building preview: a 5x4 cottage | 40.5 | 46.0 | 62.0 | instant |  |
| snapshot WITH rows | 7 | 9 | 9 | instant | 57,063 bytes |
| snapshot without rows | 6 | 6 | 6 | instant | 40,687 bytes |
| project save (Ctrl+S) | 74.0 | 104.0 | 104.0 | acceptable | not interactive: a deliberate act with a chip |


## STRESS, not a legal map: 61x128

8087 encoded bytes. **NOT A LEGAL MAP** — retained as stress evidence only, excluded from the verdict and from compiler validation.

| | p50 ms | p95 ms | max ms | verdict | |
|---|---:|---:|---:|---|---|
| startup (navigate to ready) | 344.68 | 344.68 | 344.68 | n/a -- once per session | wall clock |
| redraw at 1x (drawMap) | 9.0 | 12.0 | 13.0 | instant |  |
| redraw at 2x (drawMap) | 30.0 | 38.0 | 40.0 | instant |  |
| pencil: one cell, press to answer | 48.0 | 50.0 | 51.0 | instant |  |
| pencil: a 16-cell drag, press to answer | 49.0 | 58.0 | 188.0 | instant |  |
| fill: a 12x8 region, press to answer | 48.5 | 56.0 | 57.0 | instant | the biggest manual gesture there is |
| terrain preview: ONE pointer move | 71.0 | 86.0 | 87.0 | instant | the ghost keeping up with the pointer |
| terrain gesture: a 12-cell drag, every preview | 885.0 | 920.0 | 920.0 | instant | press, 12 previews, nothing committed; 12 moves, 76.67 ms each at p95 |
| terrain apply: the same 12 cells | 58.0 | 204.0 | 204.0 | acceptable |  |
| building preview: a 5x4 cottage | 45.5 | 56.0 | 153.0 | instant |  |
| snapshot WITH rows | 7 | 7 | 7 | instant | 59,383 bytes |
| snapshot without rows | 6 | 6 | 6 | instant | 42,751 bytes |
| project save (Ctrl+S) | 76.0 | 130.0 | 130.0 | acceptable | not interactive: a deliberate act with a chip |

