# Studio responsiveness, measured

Engine `(not a git checkout)`, bank 8192 bytes, 12 repeats per figure, every clock inside the page.

A 255x128 map encodes to **32919 bytes** against an 8192-byte bank, so it cannot exist; the widest and tallest maps that CAN are measured instead.

Budgets: instant <= 100 ms, acceptable <= 250 ms, defect > 1000 ms.

## the fixture, 32x24

| | p50 ms | p95 ms | max ms | verdict | |
|---|---:|---:|---:|---|---|
| startup (navigate to ready) | 321.04 | 321.04 | 321.04 | n/a -- once per session | wall clock |
| redraw at 1x (drawMap) | 1.0 | 3.0 | 4.0 | instant |  |
| redraw at 2x (drawMap) | 2.0 | 4.0 | 4.0 | instant |  |
| pencil: one cell, press to answer | 33.5 | 47.0 | 49.0 | instant |  |
| pencil: a 16-cell drag, press to answer | 33.5 | 37.0 | 40.0 | instant |  |
| fill: a 12x8 region, press to answer | 34.0 | 46.0 | 47.0 | instant | the biggest manual gesture there is |
| terrain preview: ONE pointer move | 26.0 | 30.0 | 30.0 | instant | the ghost keeping up with the pointer |
| terrain gesture: a 12-cell drag, every preview | 322.0 | 326.0 | 326.0 | instant | press, 12 previews, nothing committed; 12 moves, 27.17 ms each at p95 |
| terrain apply: the same 12 cells | 28.0 | 35.0 | 35.0 | instant |  |
| building preview: a 5x4 cottage | 25.0 | 29.0 | 30.0 | instant |  |
| snapshot WITH rows | 32 | 38 | 38 | instant | 39,405 bytes |
| snapshot without rows | 30 | 31 | 31 | instant | 37,685 bytes |
| project save (Ctrl+S) | 62.0 | 121.0 | 121.0 | acceptable | not interactive: a deliberate act with a chip |


## the widest map that fits, 255x31

| | p50 ms | p95 ms | max ms | verdict | |
|---|---:|---:|---:|---|---|
| startup (navigate to ready) | 257.09 | 257.09 | 257.09 | n/a -- once per session | wall clock |
| redraw at 1x (drawMap) | 9.0 | 16.0 | 16.0 | instant |  |
| redraw at 2x (drawMap) | 34.0 | 45.0 | 45.0 | instant |  |
| pencil: one cell, press to answer | 41.5 | 62.0 | 177.0 | instant |  |
| pencil: a 16-cell drag, press to answer | 38.0 | 48.0 | 49.0 | instant |  |
| fill: a 12x8 region, press to answer | 38.0 | 51.0 | 58.0 | instant | the biggest manual gesture there is |
| terrain preview: ONE pointer move | 65.5 | 73.0 | 74.0 | instant | the ghost keeping up with the pointer |
| terrain gesture: a 12-cell drag, every preview | 793.0 | 861.0 | 861.0 | instant | press, 12 previews, nothing committed; 12 moves, 71.75 ms each at p95 |
| terrain apply: the same 12 cells | 39.0 | 50.0 | 50.0 | instant |  |
| building preview: a 5x4 cottage | 41.5 | 50.0 | 51.0 | instant |  |
| snapshot WITH rows | 7 | 10 | 10 | instant | 41,257 bytes |
| snapshot without rows | 7 | 16 | 16 | instant | 25,207 bytes |
| project save (Ctrl+S) | 68.0 | 123.0 | 123.0 | acceptable | not interactive: a deliberate act with a chip |


## the tallest map that fits, 61x128

| | p50 ms | p95 ms | max ms | verdict | |
|---|---:|---:|---:|---|---|
| startup (navigate to ready) | 252.5 | 252.5 | 252.5 | n/a -- once per session | wall clock |
| redraw at 1x (drawMap) | 9.0 | 13.0 | 13.0 | instant |  |
| redraw at 2x (drawMap) | 30.0 | 36.0 | 36.0 | instant |  |
| pencil: one cell, press to answer | 39.0 | 49.0 | 60.0 | instant |  |
| pencil: a 16-cell drag, press to answer | 40.5 | 49.0 | 53.0 | instant |  |
| fill: a 12x8 region, press to answer | 40.0 | 47.0 | 67.0 | instant | the biggest manual gesture there is |
| terrain preview: ONE pointer move | 65.5 | 75.0 | 79.0 | instant | the ghost keeping up with the pointer |
| terrain gesture: a 12-cell drag, every preview | 798.0 | 896.0 | 896.0 | instant | press, 12 previews, nothing committed; 12 moves, 74.67 ms each at p95 |
| terrain apply: the same 12 cells | 49.0 | 60.0 | 60.0 | instant |  |
| building preview: a 5x4 cottage | 41.5 | 56.0 | 57.0 | instant |  |
| snapshot WITH rows | 7 | 8 | 8 | instant | 44,747 bytes |
| snapshot without rows | 5 | 7 | 7 | instant | 28,115 bytes |
| project save (Ctrl+S) | 72.0 | 135.0 | 135.0 | acceptable | not interactive: a deliberate act with a chip |

