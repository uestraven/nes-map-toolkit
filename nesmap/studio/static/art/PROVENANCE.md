# Approved art in this directory

## `CH001-C-R3-atlas.png`

The player character atlas supplied with the **MAP-5-R1 engineering handoff**,
copied **unchanged**. Verified against the handoff's own `SHA256SUMS.txt`:

    d2f3598239cff4fbb7b3c10535250756ed92e952a5a43ee2067ac0787ee19810

48×64 RGBA: three 16×16 frames across, four rows, facing **down, up, left,
right** in that order. The centre column is the rest pose; walking alternates
the two side poses through the centre.

**It is not edited, re-encoded, re-palettised or scaled by anything in this
toolkit.** Studio serves the file as it arrived and draws from it with
`image-rendering: pixelated`. It is a **preview asset for the Studio
simulator** and is not compiled into any ROM — the engine's own player sprite
set is what ships, and it lives in each project's `sprites/`.
