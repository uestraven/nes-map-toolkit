#!/bin/sh
# THE RETAINED TKINTER PROTOTYPE (MAP-3 Rev 1). Kept with its regression
# evidence; it is NOT the review build any more.
#
# The browser build is `./studio` from the repository root -- see
# review/START-HERE.md. Use this one only to compare the two front ends.
set -eu
cd "$(dirname "$0")/.."
PY=${PY:-python3}
"$PY" -c 'import tkinter' 2>/dev/null || {
    echo "This Python has no Tk. Debian/Ubuntu: sudo apt install python3-tk" >&2
    exit 2
}
ENGINE=${NESMAP_ENGINE:-}
for guess in ../jrpg-engine ../nes-jrpg-engine ~/workplace/jrpg-engine; do
    [ -n "$ENGINE" ] && break
    [ -f "$guess/tools/gen_world_assets.py" ] && ENGINE=$guess
done
[ -n "$ENGINE" ] || { echo "set NESMAP_ENGINE to the engine checkout" >&2; exit 2; }
[ -d review/watermill-review/maps ] || \
    "$PY" tools/make_review_copy.py --engine "$ENGINE" \
        --out review/watermill-review
exec "$PY" -m nesmap.cli --engine "$ENGINE" edit \
    --root review/watermill-review --map watermill_ii --drafts review/drafts
