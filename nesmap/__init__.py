"""NES Map Toolkit -- reusable map tooling for the jrpg-engine world format.

GAME CONTENT IS NOT IN THIS PACKAGE. Everything here reads the engine's authored
resource format and knows nothing about any particular game's places, art or
story. The MAP-0 fixture under `fixtures/` is disposable test data and is not
imported by any module.

Module map:

    engineio    lossless authored-JSON read and write
    art         tile sheets, NES palettes, metatiles as pixels
    capacity    the RESMAP byte ledger, mirrored from the engine's compiler
    validate    author-facing checks that report instead of raising
    document    the editable map: edits, undo, redo, content revision
    proposal    AI-proposed changes with staleness detection
    periods     period map sets tied by editor-only landmarks
    tiled       the narrow Tiled interchange adapter
    compiler    the bridge to the engine's own asset compiler
    editor      the Tk visual editor
    cli         the command line
"""

__version__ = "0.1.0-map0"
