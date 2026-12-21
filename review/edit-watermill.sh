#!/bin/sh
# The same thing for Linux and macOS, so the two launch paths cannot drift.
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
