"""AI-proposed map changes: preview first, apply second, never blind.

THE APPROVED WORKFLOW IS "AI PROPOSES, THE EXECUTIVE DISPOSES", and a proposal
format that could be applied without being seen would quietly invert it. So a
proposal is a FILE, not a function call, and applying one is three steps the
toolkit keeps separate:

  1. `load` and `preview`  -- what would change, cell by cell, before/after.
  2. `staleness`           -- whether the map is still the one the proposal
                              was computed against.
  3. `apply`               -- a single undoable edit on the document.

STALENESS IS THE WHOLE POINT OF STEP 5. A proposal carries `base_revision`,
the content hash of the map it was computed from. If the Executive has edited
a cell by hand since, the hash no longer matches and the proposal is STALE.
`apply` REFUSES it. There is no silent-overwrite path in this module -- the
caller must pass `force=True`, which is recorded in the applied edit's label,
so an override is a decision with a name on it rather than a default.
"""

from __future__ import annotations

import datetime
import json
import pathlib

from . import document, engineio

FORMAT = "nesmap-proposal/1"


class ProposalError(Exception):
    pass


def make(doc: document.MapDocument, cells, summary: str,
         author: str = "ai", rationale: str = "") -> dict:
    """Build a proposal against a document's CURRENT revision.

    `cells` is `[(x, y, char), ...]`. Cells that already hold the proposed
    character are kept, not filtered: a proposal is a statement about the
    intended end state, and dropping the no-ops would make an identical
    re-proposal look like a different one.
    """
    return {
        "format": FORMAT,
        "map": doc.name,
        "base_revision": doc.revision,
        "created": datetime.datetime.now(datetime.timezone.utc)
                           .replace(microsecond=0).isoformat(),
        "author": author,
        "summary": summary,
        "rationale": rationale,
        "cells": [[int(x), int(y), ch] for x, y, ch in cells],
    }


def save(prop: dict, path) -> pathlib.Path:
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(engineio.dump_json(prop))
    return path


def load(path) -> dict:
    prop = json.loads(pathlib.Path(path).read_text())
    if prop.get("format") != FORMAT:
        raise ProposalError(
            f"{path}: format is {prop.get('format')!r}, expected {FORMAT!r}")
    for key in ("map", "base_revision", "cells"):
        if key not in prop:
            raise ProposalError(f"{path}: proposal has no {key!r}")
    prop["_path"] = str(path)
    return prop


def staleness(prop: dict, doc: document.MapDocument) -> dict:
    """Is this proposal still about the map in front of us?

    Three outcomes and they are different:

      * `wrong_map`  -- it is a proposal for another map entirely.
      * `stale`      -- same map, but it has changed since the proposal was
                        computed. The newer revision is the Executive's and
                        must not be overwritten silently.
      * `current`    -- safe to apply.
    """
    if prop["map"] != doc.name:
        return {"state": "wrong_map", "stale": True,
                "message": (f"the proposal is for map {prop['map']!r}, the "
                            f"open document is {doc.name!r}")}
    if prop["base_revision"] != doc.revision:
        return {
            "state": "stale", "stale": True,
            "base_revision": prop["base_revision"],
            "current_revision": doc.revision,
            "saved_revision": doc.saved_revision,
            "message": (
                f"STALE PROPOSAL. It was computed against revision "
                f"{prop['base_revision']} of {doc.name!r}; the document is now "
                f"at {doc.revision}. The map has been edited since the "
                f"proposal was made, so applying it would overwrite the newer "
                f"revision. Regenerate the proposal, or apply it deliberately "
                f"with force"),
        }
    return {"state": "current", "stale": False,
            "message": f"current against revision {doc.revision}"}


def preview(prop: dict, doc: document.MapDocument) -> dict:
    """Cell-by-cell before/after, plus what it does to the byte ledger.

    Rows are produced for every proposed cell including the no-ops, flagged, so
    a reviewer can see a proposal that mostly agrees with the map as mostly
    agreeing rather than as a hundred silent changes.
    """
    from . import capacity
    rows, changed = [], 0
    legend = doc.map.get("legend") or {}
    for x, y, ch in prop["cells"]:
        if not (0 <= x < doc.width and 0 <= y < doc.height):
            rows.append({"cell": [x, y], "before": None, "after": ch,
                         "status": "outside the map"})
            continue
        before = doc.char_at(x, y)
        if ch not in legend:
            rows.append({"cell": [x, y], "before": before, "after": ch,
                         "status": f"character {ch!r} is not in the legend"})
            continue
        status = "unchanged" if before == ch else "change"
        changed += status == "change"
        rows.append({
            "cell": [x, y], "before": before, "after": ch, "status": status,
            "before_metatile": legend.get(before),
            "after_metatile": legend.get(ch),
        })
    bad = [r for r in rows if r["status"] not in ("change", "unchanged")]
    return {
        "map": doc.name,
        "summary": prop.get("summary", ""),
        "rationale": prop.get("rationale", ""),
        "rows": rows,
        "changed": changed,
        "unchanged": sum(1 for r in rows if r["status"] == "unchanged"),
        "rejected": bad,
        "applicable": not bad,
        # The ledger is UNCHANGED by a paint: tile data is width x height
        # whether or not a cell was repainted. Stated rather than omitted,
        # because an author who has read the capacity table will ask.
        "ledger_delta": 0,
        "ledger": capacity.map_encoded_bytes(doc.map),
        "staleness": staleness(prop, doc),
    }


def format_preview(pv: dict, limit: int = 40) -> str:
    out = [f"proposal for {pv['map']!r}: {pv['summary']}"]
    if pv["rationale"]:
        out.append(f"  rationale: {pv['rationale']}")
    st = pv["staleness"]
    out.append(f"  {st['state'].upper()}: {st['message']}")
    out.append(f"  {pv['changed']} cell(s) would change, "
               f"{pv['unchanged']} already match, "
               f"{len(pv['rejected'])} rejected")
    out.append(f"  encoded size is unchanged at {pv['ledger']['total']} bytes "
               f"(tile data is width x height regardless of what is painted)")
    shown = [r for r in pv["rows"] if r["status"] != "unchanged"][:limit]
    for r in shown:
        if r["status"] == "change":
            out.append(f"    ({r['cell'][0]:>3},{r['cell'][1]:>3})  "
                       f"{r['before']!r} {r['before_metatile']} -> "
                       f"{r['after']!r} {r['after_metatile']}")
        else:
            out.append(f"    ({r['cell'][0]:>3},{r['cell'][1]:>3})  REJECTED: "
                       f"{r['status']}")
    extra = len([r for r in pv["rows"] if r["status"] != "unchanged"]) - len(shown)
    if extra > 0:
        out.append(f"    ... and {extra} more")
    return "\n".join(out)


def apply(prop: dict, doc: document.MapDocument, force: bool = False) -> dict:
    """Apply as ONE undoable edit, refusing a stale proposal unless forced.

    Returns a report. Raises `ProposalError` on a refusal, so a caller that
    ignores return values still cannot overwrite a newer revision by accident.
    """
    st = staleness(prop, doc)
    if st["stale"] and not force:
        raise ProposalError(st["message"])
    pv = preview(prop, doc)
    if not pv["applicable"]:
        raise ProposalError(
            f"the proposal cannot be applied to {doc.name!r}: "
            + "; ".join(f"({r['cell'][0]},{r['cell'][1]}) {r['status']}"
                        for r in pv["rejected"]))
    before_revision = doc.revision
    count = doc.paint_many([(x, y, ch) for x, y, ch in prop["cells"]],
                           source="proposal" + ("-forced" if st["stale"] else ""))
    return {
        "applied": True,
        "forced": bool(st["stale"] and force),
        "cells_changed": count,
        "revision_before": before_revision,
        "revision_after": doc.revision,
        "staleness": st,
    }
