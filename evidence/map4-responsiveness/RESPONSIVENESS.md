# Studio responsiveness, measured

Engine `(not a git checkout)`, bank 8192 bytes, 12 repeats per figure, every clock inside the page.

**Five constraints decide whether a map is legal**, all from the engine's configuration: the one-screen minimum, `max_map_width_metatiles` (255), `max_map_height_metatiles` (128), the **per-map** budget `max_map_encoded_bytes` (8000), and the aggregate bank (8192) including map-table entries. The per-map budget is separate from the bank, so a map can fit the cartridge and still be refused on its own.

A 255x128 map encodes to **32919 bytes** and cannot exist. The widest and tallest LEGAL maps are **255x31** (7990 bytes) and **60x128** (7959 bytes); each was put through the actual compiler before a stopwatch started.

Budgets: instant <= 100 ms, acceptable <= 250 ms, defect > 1000 ms.

## the fixture, 32x24

839 encoded bytes. Compiler validation passed before measuring.

| | p50 ms | p95 ms | max ms | verdict | |
|---|---:|---:|---:|---|---|
| startup (navigate to ready) | 310.43 | 310.43 | 310.43 | n/a -- once per session | wall clock |
| redraw at 1x (drawMap) | 2.0 | 3.0 | 5.0 | instant |  |
| redraw at 2x (drawMap) | 2.0 | 4.0 | 5.0 | instant |  |
| pencil: one cell, press to answer | 36.0 | 53.0 | 56.0 | instant |  |
| pencil: a 16-cell drag, press to answer | 33.5 | 45.0 | 53.0 | instant |  |
| fill: a 12x8 region, press to answer | 35.5 | 65.0 | 66.0 | instant | the biggest manual gesture there is |
| terrain preview: ONE pointer move | 31.0 | 42.0 | 42.0 | instant | the ghost keeping up with the pointer |
| terrain gesture: a 12-cell drag, every preview | 349.0 | 363.0 | 363.0 | instant | press, 12 previews, nothing committed; 12 moves, 30.25 ms each at p95 |
| terrain apply: the same 12 cells | 42.0 | 45.0 | 45.0 | instant |  |
| building preview: a 5x4 cottage | 26.5 | 37.0 | 38.0 | instant |  |
| snapshot WITH rows | 32 | 32 | 32 | instant | 42,467 bytes |
| snapshot without rows | 30 | 46 | 46 | instant | 40,747 bytes |
| project save (Ctrl+S) | 62.0 | 100.0 | 100.0 | instant | not interactive: a deliberate act with a chip |


## the widest LEGAL map, 255x31

7990 encoded bytes. Compiler validation passed before measuring.

| | p50 ms | p95 ms | max ms | verdict | |
|---|---:|---:|---:|---|---|
| startup (navigate to ready) | 255.87 | 255.87 | 255.87 | n/a -- once per session | wall clock |
| redraw at 1x (drawMap) | 9.0 | 15.0 | 15.0 | instant |  |
| redraw at 2x (drawMap) | 32.0 | 37.0 | 37.0 | instant |  |
| pencil: one cell, press to answer | 38.0 | 65.0 | 176.0 | instant |  |
| pencil: a 16-cell drag, press to answer | 39.0 | 51.0 | 54.0 | instant |  |
| fill: a 12x8 region, press to answer | 38.5 | 47.0 | 47.0 | instant | the biggest manual gesture there is |
| terrain preview: ONE pointer move | 62.5 | 73.0 | 76.0 | instant | the ghost keeping up with the pointer |
| terrain gesture: a 12-cell drag, every preview | 812.0 | 878.0 | 878.0 | instant | press, 12 previews, nothing committed; 12 moves, 73.17 ms each at p95 |
| terrain apply: the same 12 cells | 41.0 | 54.0 | 54.0 | instant |  |
| building preview: a 5x4 cottage | 41.0 | 49.0 | 50.0 | instant |  |
| snapshot WITH rows | 9 | 14 | 14 | instant | 42,551 bytes |
| snapshot without rows | 6 | 9 | 9 | instant | 26,501 bytes |
| project save (Ctrl+S) | 71.0 | 106.0 | 106.0 | acceptable | not interactive: a deliberate act with a chip |


## the tallest LEGAL map, 60x128

7959 encoded bytes. Compiler validation passed before measuring.

| | p50 ms | p95 ms | max ms | verdict | |
|---|---:|---:|---:|---|---|
| startup (navigate to ready) | 132.53 | 132.53 | 132.53 | n/a -- once per session | wall clock |
| redraw at 1x (drawMap) | 9.5 | 13.0 | 14.0 | instant |  |
| redraw at 2x (drawMap) | 24.5 | 39.0 | 40.0 | instant |  |
| pencil: one cell, press to answer | 33.5 | 42.0 | 44.0 | instant |  |
| pencil: a 16-cell drag, press to answer | 32.0 | 45.0 | 45.0 | instant |  |
| fill: a 12x8 region, press to answer | 39.5 | 47.0 | 50.0 | instant | the biggest manual gesture there is |
| terrain preview: ONE pointer move | 53.5 | 69.0 | 69.0 | instant | the ghost keeping up with the pointer |
| terrain gesture: a 12-cell drag, every preview | 703.0 | 773.0 | 773.0 | instant | press, 12 previews, nothing committed; 12 moves, 64.42 ms each at p95 |
| terrain apply: the same 12 cells | 42.0 | 51.0 | 51.0 | instant |  |
| building preview: a 5x4 cottage | 36.5 | 55.0 | 60.0 | instant |  |
| snapshot WITH rows | 8 | 10 | 10 | instant | 42,895 bytes |
| snapshot without rows | 5 | 7 | 7 | instant | 26,519 bytes |
| project save (Ctrl+S) | 63.0 | 101.0 | 101.0 | acceptable | not interactive: a deliberate act with a chip |


## STRESS, not a legal map: 61x128

8087 encoded bytes. **NOT A LEGAL MAP** — retained as stress evidence only, excluded from the verdict and from compiler validation.

| | p50 ms | p95 ms | max ms | verdict | |
|---|---:|---:|---:|---|---|
| startup (navigate to ready) | 252.95 | 252.95 | 252.95 | n/a -- once per session | wall clock |
| redraw at 1x (drawMap) | 15.0 | 17.0 | 18.0 | instant |  |
| redraw at 2x (drawMap) | 30.0 | 49.0 | 49.0 | instant |  |
| pencil: one cell, press to answer | 39.5 | 48.0 | 56.0 | instant |  |
| pencil: a 16-cell drag, press to answer | 40.5 | 49.0 | 56.0 | instant |  |
| fill: a 12x8 region, press to answer | 40.0 | 55.0 | 70.0 | instant | the biggest manual gesture there is |
| terrain preview: ONE pointer move | 71.0 | 80.0 | 85.0 | instant | the ghost keeping up with the pointer |
| terrain gesture: a 12-cell drag, every preview | 827.0 | 860.0 | 860.0 | instant | press, 12 previews, nothing committed; 12 moves, 71.67 ms each at p95 |
| terrain apply: the same 12 cells | 48.0 | 55.0 | 55.0 | instant |  |
| building preview: a 5x4 cottage | 40.5 | 52.0 | 55.0 | instant |  |
| snapshot WITH rows | 7 | 8 | 8 | instant | 43,223 bytes |
| snapshot without rows | 6 | 8 | 8 | instant | 26,591 bytes |
| project save (Ctrl+S) | 74.0 | 132.0 | 132.0 | acceptable | not interactive: a deliberate act with a chip |

