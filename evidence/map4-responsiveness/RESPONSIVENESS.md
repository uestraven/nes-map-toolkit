# Studio responsiveness, measured

Engine `(not a git checkout)`, bank 8192 bytes, 12 repeats per figure, every clock inside the page.

**Five constraints decide whether a map is legal**, all from the engine's configuration: the one-screen minimum, `max_map_width_metatiles` (255), `max_map_height_metatiles` (128), the **per-map** budget `max_map_encoded_bytes` (8000), and the aggregate bank (8192) including map-table entries. The per-map budget is separate from the bank, so a map can fit the cartridge and still be refused on its own.

A 255x128 map encodes to **32919 bytes** and cannot exist. The widest and tallest LEGAL maps are **255x31** (7990 bytes) and **60x128** (7959 bytes); each was put through the actual compiler before a stopwatch started.

Budgets: instant <= 100 ms, acceptable <= 250 ms, defect > 1000 ms.

## the fixture, 32x24

839 encoded bytes. Compiler validation passed before measuring.

| | p50 ms | p95 ms | max ms | verdict | |
|---|---:|---:|---:|---|---|
| startup (navigate to ready) | 1166.38 | 1166.38 | 1166.38 | n/a -- once per session | wall clock |
| redraw at 1x (drawMap) | 2.0 | 7.0 | 25.0 | instant |  |
| redraw at 2x (drawMap) | 3.0 | 6.0 | 19.0 | instant |  |
| pencil: one cell, press to answer | 91.0 | 171.0 | 174.0 | acceptable |  |
| pencil: a 16-cell drag, press to answer | 155.0 | 198.0 | 273.0 | acceptable |  |
| fill: a 12x8 region, press to answer | 160.5 | 368.0 | 500.0 | slow | the biggest manual gesture there is |
| terrain preview: ONE pointer move | 139.5 | 235.0 | 282.0 | acceptable | the ghost keeping up with the pointer |
| terrain gesture: a 12-cell drag, every preview | 2260.0 | 3217.0 | 3217.0 | slow | press, 12 previews, nothing committed; 12 moves, 268.08 ms each at p95 |
| terrain apply: the same 12 cells | 148.0 | 275.0 | 275.0 | slow |  |
| building preview: a 5x4 cottage | 147.0 | 246.0 | 262.0 | acceptable |  |
| snapshot WITH rows | 210 | 242 | 242 | acceptable | 55,899 bytes |
| snapshot without rows | 204 | 228 | 228 | acceptable | 54,179 bytes |
| project save (Ctrl+S) | 216.0 | 259.0 | 259.0 | slow | not interactive: a deliberate act with a chip |


## the widest LEGAL map, 255x31

7990 encoded bytes. Compiler validation passed before measuring.

| | p50 ms | p95 ms | max ms | verdict | |
|---|---:|---:|---:|---|---|
| startup (navigate to ready) | 593.42 | 593.42 | 593.42 | n/a -- once per session | wall clock |
| redraw at 1x (drawMap) | 26.0 | 52.0 | 112.0 | instant |  |
| redraw at 2x (drawMap) | 45.0 | 82.0 | 216.0 | instant |  |
| pencil: one cell, press to answer | 87.5 | 109.0 | 113.0 | acceptable |  |
| pencil: a 16-cell drag, press to answer | 88.0 | 128.0 | 289.0 | acceptable |  |
| fill: a 12x8 region, press to answer | 76.5 | 96.0 | 128.0 | instant | the biggest manual gesture there is |
| terrain preview: ONE pointer move | 118.0 | 238.0 | 364.0 | acceptable | the ghost keeping up with the pointer |
| terrain gesture: a 12-cell drag, every preview | 1689.0 | 2117.0 | 2117.0 | acceptable | press, 12 previews, nothing committed; 12 moves, 176.42 ms each at p95 |
| terrain apply: the same 12 cells | 104.0 | 265.0 | 265.0 | slow |  |
| building preview: a 5x4 cottage | 84.0 | 121.0 | 140.0 | acceptable |  |
| snapshot WITH rows | 12 | 29 | 29 | instant | 56,719 bytes |
| snapshot without rows | 11 | 12 | 12 | instant | 40,669 bytes |
| project save (Ctrl+S) | 144.0 | 160.0 | 160.0 | acceptable | not interactive: a deliberate act with a chip |


## the tallest LEGAL map, 60x128

7959 encoded bytes. Compiler validation passed before measuring.

| | p50 ms | p95 ms | max ms | verdict | |
|---|---:|---:|---:|---|---|
| startup (navigate to ready) | 712.98 | 712.98 | 712.98 | n/a -- once per session | wall clock |
| redraw at 1x (drawMap) | 16.5 | 40.0 | 46.0 | instant |  |
| redraw at 2x (drawMap) | 36.0 | 53.0 | 54.0 | instant |  |
| pencil: one cell, press to answer | 77.0 | 89.0 | 103.0 | instant |  |
| pencil: a 16-cell drag, press to answer | 80.5 | 135.0 | 136.0 | acceptable |  |
| fill: a 12x8 region, press to answer | 79.0 | 142.0 | 376.0 | acceptable | the biggest manual gesture there is |
| terrain preview: ONE pointer move | 99.5 | 144.0 | 144.0 | acceptable | the ghost keeping up with the pointer |
| terrain gesture: a 12-cell drag, every preview | 1353.0 | 1845.0 | 1845.0 | acceptable | press, 12 previews, nothing committed; 12 moves, 153.75 ms each at p95 |
| terrain apply: the same 12 cells | 81.0 | 267.0 | 267.0 | slow |  |
| building preview: a 5x4 cottage | 67.5 | 87.0 | 105.0 | instant |  |
| snapshot WITH rows | 17 | 32 | 32 | instant | 57,063 bytes |
| snapshot without rows | 19 | 23 | 23 | instant | 40,687 bytes |
| project save (Ctrl+S) | 141.0 | 148.0 | 148.0 | acceptable | not interactive: a deliberate act with a chip |


## STRESS, not a legal map: 61x128

8087 encoded bytes. **NOT A LEGAL MAP** — retained as stress evidence only, excluded from the verdict and from compiler validation.

| | p50 ms | p95 ms | max ms | verdict | |
|---|---:|---:|---:|---|---|
| startup (navigate to ready) | 658.37 | 658.37 | 658.37 | n/a -- once per session | wall clock |
| redraw at 1x (drawMap) | 15.0 | 56.0 | 61.0 | instant |  |
| redraw at 2x (drawMap) | 37.5 | 57.0 | 93.0 | instant |  |
| pencil: one cell, press to answer | 87.0 | 203.0 | 254.0 | acceptable |  |
| pencil: a 16-cell drag, press to answer | 77.5 | 102.0 | 117.0 | acceptable |  |
| fill: a 12x8 region, press to answer | 90.5 | 156.0 | 159.0 | acceptable | the biggest manual gesture there is |
| terrain preview: ONE pointer move | 117.5 | 142.0 | 144.0 | acceptable | the ghost keeping up with the pointer |
| terrain gesture: a 12-cell drag, every preview | 1430.0 | 1587.0 | 1587.0 | acceptable | press, 12 previews, nothing committed; 12 moves, 132.25 ms each at p95 |
| terrain apply: the same 12 cells | 84.0 | 217.0 | 217.0 | acceptable |  |
| building preview: a 5x4 cottage | 76.0 | 131.0 | 132.0 | acceptable |  |
| snapshot WITH rows | 8 | 35 | 35 | instant | 59,383 bytes |
| snapshot without rows | 6 | 7 | 7 | instant | 42,751 bytes |
| project save (Ctrl+S) | 144.0 | 153.0 | 153.0 | acceptable | not interactive: a deliberate act with a chip |

