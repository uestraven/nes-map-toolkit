"""Gameplay a designer intends that this engine cannot yet run.

WHY THIS MODULE EXISTS AT ALL. MAP-5 asks for chests, searchable objects,
triggers, encounter areas and dialogue. `docs/MAP5_CAPABILITY_TRACE.md` traced
every one of them through the compiler to the runtime and found no consumer:
there is no record type, no opcode, no persistent flag storage, no reward
table, and no dialogue interpreter. The engine has a text renderer -- `wtext.s`
-- and it is explicit that it is not a dialogue system.

SO THE CHOICE WAS: refuse to let a designer express the intent at all, invent a
runtime contract and pretend, or RECORD THE INTENT HONESTLY. This is the third.
A plan is editor metadata: it persists, it reloads, it is listed, it is
labelled unavailable in gameplay, it is NEVER emitted to the engine, and at
export it is counted as unresolved intent rather than silently dropped.

WHAT A PLAN IS NOT. It is not a feature flag, a stub, or a promise. Nothing in
Studio or the compiler behaves differently because a plan exists. It is a note
with coordinates, and the engine dependency that would make it real is written
beside it.
"""

from __future__ import annotations

import re

from . import periods

#: The key inside `$editor` where plans live.
PLANS_KEY = "plans"
#: And where dialogue drafts live, keyed by interaction id as a STRING -- JSON
#: object keys are strings and round-tripping an int key through a file would
#: silently change its type.
DIALOGUE_KEY = "dialogue"

#: WHAT A PLANNING MARKER MAY BE, and the engine dependency each one is
#: waiting on. The dependency text is what a designer sees; it is deliberately
#: concrete, because "not supported" tells them nothing about whether to keep
#: designing around it.
MARKER_KINDS = {
    "chest": (
        "A container the player opens once.",
        "Needs a record type, AND a persistence surface: a chest that opens "
        "once has to record that somewhere that survives a scene change. "
        "There is no save-state contract in this engine yet, so a chest would "
        "be a sprite that does nothing twice."),
    "searchable": (
        "Something the player examines for a result.",
        "Needs a record type and an effect vocabulary. The interaction "
        "system publishes an id and nothing interprets it."),
    "trigger": (
        "A square that causes something other than a scene change.",
        "The only map-authored trigger this engine has is a transition, and "
        "it does exactly one thing: change scene. Anything else needs a new "
        "record type and a dispatcher."),
    "encounter": (
        "An area where battles begin.",
        "Battles are entered from `demo.s` when SELECT is pressed. There is "
        "no encounter record, region, rate or composition table, and "
        "`battle_enter` owns the main thread while it runs."),
    "note": (
        "A note to yourself, pinned to a square.",
        "None -- this one is only ever editor metadata, by design."),
}

#: Studio's OWN assumption about dialogue, labelled as such. There is no engine
#: contract to read: no string table, no line length, no glyph set for the
#: world scene. These are what Studio validates against so a draft is at least
#: plausible, and the report says they are Studio's and not the engine's.
DIALOGUE_MAX_CHARS = 96
DIALOGUE_MAX_LINE = 28
#: The diagnostic font the engine's text renderer reuses is a 5x7 ASCII set,
#: so a printable-ASCII check is the honest floor. It is NOT a claim that these
#: glyphs would render in the world scene, because nothing renders there.
DIALOGUE_GLYPHS = re.compile(r"^[ -~]*$")


def plans_of(m: dict) -> list:
    return list(periods.editor_meta(m).get(PLANS_KEY) or [])


def dialogue_of(m: dict) -> dict:
    return dict(periods.editor_meta(m).get(DIALOGUE_KEY) or {})


def check_dialogue(line: str) -> list:
    """Studio's own validation of a draft line. Returns problems."""
    out = []
    text = str(line or "")
    if not text.strip():
        out.append("a dialogue draft needs some words in it")
    if len(text) > DIALOGUE_MAX_CHARS:
        out.append(f"{len(text)} characters; Studio keeps drafts to "
                   f"{DIALOGUE_MAX_CHARS} so they stay plausible for a "
                   f"two-line NES window. This is STUDIO'S limit -- the "
                   f"engine declares none, because it has no dialogue system.")
    if not DIALOGUE_GLYPHS.match(text):
        bad = sorted({c for c in text if not DIALOGUE_GLYPHS.match(c)})
        out.append(f"these characters are not printable ASCII and the "
                   f"engine's font is a 5x7 ASCII set: {' '.join(bad)}")
    for i, chunk in enumerate(text.split("|")):
        if len(chunk) > DIALOGUE_MAX_LINE:
            out.append(f"line {i + 1} is {len(chunk)} characters; Studio "
                       f"wraps drafts at {DIALOGUE_MAX_LINE} per line. Use "
                       f"| to split lines yourself.")
    return out


def unresolved(maps: list) -> dict:
    """Every intent across a map set that the engine cannot run.

    REPORTED AT EXPORT, not dropped. An export is still promoted -- a plan
    blocks nothing, because it emits nothing -- but the designer is told what
    went out without it.
    """
    markers, drafts, by_kind = [], [], {}
    for m in maps:
        name = m.get("name")
        for plan in plans_of(m):
            kind = plan.get("kind", "note")
            by_kind[kind] = by_kind.get(kind, 0) + 1
            markers.append({"map": name, **plan})
        for key, draft in dialogue_of(m).items():
            drafts.append({"map": name, "interact": key, **draft})
    # A note is not an unresolved gameplay intent -- it is a note.
    gameplay = [mk for mk in markers if mk.get("kind") != "note"]
    return {
        "markers": markers,
        "gameplay_markers": gameplay,
        "dialogue_drafts": drafts,
        "by_kind": by_kind,
        "count": len(gameplay) + len(drafts),
        "exported": False,
        "note": ("None of this reaches the engine: there is no runtime "
                 "consumer for any of it. It is recorded so the intent is not "
                 "lost, and counted here so an export never drops it "
                 "silently."),
    }
