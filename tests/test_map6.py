#!/usr/bin/env python3
"""MAP-6: the brief, the reply, the plan, the subset and the transaction.

    python3 tests/test_map6.py --engine build/engine-m2f6

WHAT THIS SUITE DEFENDS. A proposal is a file from outside the toolkit, and
almost every test here is about what Studio does with one it did not write: the
bounds it checks before it allocates anything, the identifiers it refuses, the
squares it will not touch, the plan it recomputes from the baseline every time
the designer changes their mind, and the single transaction that is the only
thing in the whole path that writes.

WHAT IS NOT HERE. Nothing in this suite calls a provider, and nothing in the
feature can: there is no network call in the proposals path at all. The replies
below are written in this file, which is what the assignment asked for -- a
hand-authored fixture, identified honestly.
"""

from __future__ import annotations

import argparse
import copy
import json
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from nesmap import (compiler, document, export, proposal,            # noqa
                    session as session_mod)
from nesmap.studio import server as server_mod                       # noqa
from test_toolkit import eq, ok, raises                              # noqa

TESTS = []
ROOT = pathlib.Path(__file__).resolve().parent.parent
RULES = ROOT / "rules" / "watermill-starter.json"
PRESETS = ROOT / "rules" / "watermill-buildings.json"


def test(fn):
    TESTS.append(fn)
    return fn


class Ctx:
    def __init__(self, engine_path):
        self.engine_path = engine_path
        self.engine = compiler.EngineRef.discover(engine_path)

    def session(self, tmp, name="project", provision=True, select=None):
        out = pathlib.Path(tmp) / name
        export.materialize(ROOT / "fixtures" / "watermill-art", out)
        s = session_mod.Session(out, self.engine,
                                draft_root=pathlib.Path(tmp) / "drafts")
        s.load_rules(RULES)
        s.load_presets(PRESETS)
        if provision:
            s.apply_provision()
        s.open_map("watermill_i")
        if select:
            s.select(select[:2], select[2:])
        return s

    def studio(self, tmp, name="launch"):
        out = pathlib.Path(tmp) / name
        export.materialize(ROOT / "fixtures" / "watermill-art", out)
        srv, st, _url = server_mod.build(out, self.engine_path,
                                        draft_root=pathlib.Path(tmp) / "d")
        srv.server_close()
        st.session.load_rules(RULES)
        st.session.load_presets(PRESETS)
        st.session.apply_provision()
        st.session.open_map("watermill_i")
        return st


def _hand_edit(s, cell):
    """One ordinary hand edit that REALLY changes the square.

    Painting a cell with what it already holds changes nothing and leaves the
    revision where it was, which is the correct behaviour and useless for a
    test about staleness.
    """
    x, y = cell
    here = s.doc.char_at(x, y)
    other = next(c for c in sorted(s.doc.map["legend"]) if c != here)
    s.set_brush(other)
    s.stroke([[x, y], [x, y]])
    return other


def reply(s, ops, **over):
    """A reply with this session's own echoed values. Hand-authored, always."""
    out = {
        "format": proposal.SEMANTIC_FORMAT,
        "map": s.doc.name,
        "base_revision": s.doc.revision,
        "summary": "a test",
        "operations": ops,
    }
    out.update(over)
    return out


# ============================================================== the brief ===

@test
def the_brief_says_what_an_assistant_needs_and_nothing_private(ctx):
    """Section 1: the right context, and only the right context."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp, select=[2, 2, 12, 16])
        handed = s.proposal_brief(ask="a street")
        b = handed["brief"]
        eq(b["format"], proposal.BRIEF_FORMAT)
        eq(b["selection"]["rect"], [2, 2, 12, 16])
        eq(b["map"]["width"], s.doc.width)
        ok(b["coordinates"].startswith("[x, y]"), b["coordinates"][:40])
        ok(b["terrain_in_selection"]["rows"], "the terrain is in it")
        eq(len(b["terrain_in_selection"]["rows"]), 15, "one row per row")
        ok(b["context_outside_selection"], "and a ring of context outside it")
        ok(b["example"]["operations"], "with a valid example")
        ok(b["reply_contract"]["required"], "and the contract for a reply")

        blob = json.dumps(handed)
        for private in (str(s.root), str(ROOT), "token", "password",
                        "/home", "Authorization"):
            ok(private not in blob,
               f"the brief does not carry {private!r}")
        ok("watermill_ii" not in blob,
           "and it does not carry another map's name or contents")


@test
def the_brief_advertises_only_what_this_project_can_do(ctx):
    """Section 2: resolve against the active project's capabilities.

    A brief that advertised a brush the artwork cannot draw would produce a
    reply Studio has to refuse, which is a worse outcome than not offering it.
    """
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp, provision=False)
        b = s.proposal_brief()["brief"]
        ready = [x["brush"] for x in b["brushes"] if x["ready"]]
        unready = [x for x in b["brushes"] if not x["ready"]]
        ok(unready, "before provisioning some brushes are not ready")
        for u in unready:
            ok(u["unavailable_because"],
               f"{u['brush']} says what is missing: {u}")
        s.apply_provision()
        after = [x["brush"] for x in s.proposal_brief()["brief"]["brushes"]
                 if x["ready"]]
        ok(len(after) > len(ready),
           "and provisioning makes more of them ready")


@test
def studio_issues_the_identifiers_and_computes_every_hash(ctx):
    """Section 1: echo Studio-issued identifiers; Studio computes the hashes."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp, select=[2, 2, 12, 16])
        handed = s.proposal_brief()
        echo = handed["brief"]["echo_these_verbatim"]
        eq(echo["map"], s.doc.name)
        eq(echo["base_revision"], s.doc.revision)
        ok(echo["brief_id"].startswith("brief-"), echo["brief_id"])
        # The same map, revision and region give the same id; a different
        # region gives a different one.
        again = s.proposal_brief()["brief"]["echo_these_verbatim"]["brief_id"]
        eq(again, echo["brief_id"], "the same question gets the same id")
        s.select([0, 0], [5, 5])
        other = s.proposal_brief()["brief"]["echo_these_verbatim"]["brief_id"]
        ok(other != echo["brief_id"], "a different region gets another id")


@test
def the_prompt_carries_the_designers_own_words(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        words = "a street and a grove, keep the bridge"
        text = s.proposal_brief(ask=words)["prompt"]
        ok(words in text, "the designer's own instructions are in the prompt")
        ok(proposal.SEMANTIC_FORMAT in text, "and the format to reply in")
        ok("no explanation around it" in text,
           "and the instruction to reply with JSON only")


@test
def a_blank_new_map_is_a_valid_target(ctx):
    """Section 1: a new blank map is a valid target."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        out = s.create_map("Empty Meadow", 24, 20, terrain="grass",
                           kind="village")
        s.open_map(out["name"])
        b = s.proposal_brief(ask="a village")["brief"]
        eq(b["map"]["name"], out["name"])
        eq(b["selection"]["whole_map"], True)
        ok(b["example"]["operations"], "and it still gets a usable example")


# =========================================================== the contract ===

@test
def the_schema_describes_the_format_it_parses(ctx):
    sch = proposal.schema()
    eq(sch["properties"]["format"]["const"], proposal.SEMANTIC_FORMAT)
    eq(sorted(sch["properties"]["operations"]["items"]["properties"]
              ["action"]["enum"]), sorted(proposal.ACTIONS))
    eq(sch["properties"]["operations"]["maxItems"],
       proposal.LIMITS["max_operations"])
    ok(sch["$id"], "it has an id to be referred to by")


@test
def version_one_proposals_still_load_and_apply(ctx):
    """nesmap-proposal/1 COMPATIBILITY. The old format is still read."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        old = proposal.make(s.doc, [(3, 3, s.doc.char_at(4, 3))], "a cell")
        path = proposal.save(old, pathlib.Path(tmp) / "old.json")
        got = s.load_proposal(path)
        ok(got is not None, "a version-1 proposal still previews")
        eq(got["staleness"]["state"], "current")
        s.apply_proposal(revision=s.doc.revision)
        eq(s.doc.char_at(3, 3), s.doc.char_at(4, 3), "and still applies")
        # And the version-2 path says so rather than mangling it.
        raises(session_mod.SessionError,
               lambda: s.import_proposal(text=json.dumps(old)),
               "nesmap-proposal/1")


# ============================================= everything arriving is data ==

@test
def malformed_input_is_refused_before_anything_is_planned(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        before = s.doc.revision
        bad = [
            ("not JSON at all", "}{"),
            ("prose around it", "Sure! Here is your JSON: {}"),
            ("a list", "[1, 2, 3]"),
            ("no format", json.dumps({"map": "watermill_i"})),
            ("another format", json.dumps({"format": "something/9"})),
            ("no map", json.dumps({"format": proposal.SEMANTIC_FORMAT,
                                   "base_revision": "0" * 16,
                                   "operations": []})),
            ("a made-up revision",
             json.dumps(reply(s, [])  | {"base_revision": "not-a-revision"})),
            ("operations that are not a list",
             json.dumps(reply(s, []) | {"operations": "lots"})),
            ("an unknown top-level field",
             json.dumps(reply(s, []) | {"run": "rm -rf /"})),
        ]
        for label, text in bad:
            raises(session_mod.SessionError,
                   lambda t=text: s.import_proposal(text=t), None)
        eq(s.doc.revision, before, "and none of it touched the map")


@test
def the_bounds_are_checked_before_the_work_is_expanded(ctx):
    """Section 2: bound input size, nesting, operation count and the work.

    Each of these is refused by the LIMIT, by name, before a cell is computed.
    """
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        huge = "x" * (proposal.LIMITS["max_bytes"] + 10)
        raises(session_mod.SessionError,
               lambda: s.import_proposal(text=huge), "limit")

        nested = {"format": proposal.SEMANTIC_FORMAT}
        node = nested
        for _ in range(proposal.LIMITS["max_depth"] + 4):
            node["operations"] = [{"x": {}}]
            node = node["operations"][0]["x"]
        raises(session_mod.SessionError,
               lambda: s.import_proposal(text=json.dumps(nested)), None)

        many = reply(s, [{"id": f"op{i}", "action": "area", "brush": "forest",
                          "rect": [0, 0, 1, 1]}
                         for i in range(proposal.LIMITS["max_operations"] + 1)])
        raises(session_mod.SessionError,
               lambda: s.import_proposal(text=json.dumps(many)),
               "the limit is")

        wide = reply(s, [{"id": "big", "action": "area", "brush": "forest",
                          "rect": [0, 0, 500, 500]}])
        raises(session_mod.SessionError,
               lambda: s.import_proposal(text=json.dumps(wide)), "squares")

        # Many operations, each legal on its own, that together cover more
        # than the toolkit will expand.
        spread = reply(s, [
            {"id": f"a{i}", "action": "area", "brush": "forest",
             "rect": [0, 0, 63, 63]}
            for i in range(20)])
        raises(session_mod.SessionError,
               lambda: s.import_proposal(text=json.dumps(spread)),
               "before any automatic shaping")

        long_points = reply(s, [
            {"id": "snake", "action": "route", "brush": "road_dirt",
             "points": [[i % 20, i % 15]
                        for i in range(proposal.LIMITS["max_points"] + 5)]}])
        raises(session_mod.SessionError,
               lambda: s.import_proposal(text=json.dumps(long_points)),
               "points")


@test
def ambiguous_and_duplicate_and_unknown_input_is_named(ctx):
    """Section 2: name the operation, the cause and the repair."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        cases = {
            "fractional coordinates": [
                {"id": "a", "action": "area", "brush": "forest",
                 "rect": [1.5, 2, 3, 4]}],
            "a coordinate that is text": [
                {"id": "a", "action": "area", "brush": "forest",
                 "rect": ["1", 2, 3, 4]}],
            "a boolean coordinate": [
                {"id": "a", "action": "building", "preset": "cottage",
                 "at": [True, 2]}],
            "an unknown action": [
                {"id": "a", "action": "summon", "label": "x"}],
            "a field the action does not use": [
                {"id": "a", "action": "area", "brush": "forest",
                 "rect": [1, 2, 3, 4], "preset": "cottage"}],
            "a missing required field": [
                {"id": "a", "action": "building", "preset": "cottage"}],
            "a duplicate id": [
                {"id": "a", "action": "area", "brush": "forest",
                 "rect": [1, 2, 3, 4]},
                {"id": "a", "action": "area", "brush": "forest",
                 "rect": [5, 6, 7, 8]}],
            "an id with punctuation in it": [
                {"id": "a b/c", "action": "area", "brush": "forest",
                 "rect": [1, 2, 3, 4]}],
            "a dependency that does not exist": [
                {"id": "a", "action": "area", "brush": "forest",
                 "rect": [1, 2, 3, 4], "depends_on": ["ghost"]}],
            "a dependency on itself": [
                {"id": "a", "action": "area", "brush": "forest",
                 "rect": [1, 2, 3, 4], "depends_on": ["a"]}],
            "a dependency that comes later": [
                {"id": "a", "action": "area", "brush": "forest",
                 "rect": [1, 2, 3, 4], "depends_on": ["b"]},
                {"id": "b", "action": "area", "brush": "forest",
                 "rect": [5, 6, 7, 8]}],
            "an approach from something that is not a building": [
                {"id": "a", "action": "area", "brush": "forest",
                 "rect": [1, 2, 3, 4]},
                {"id": "b", "action": "approach", "brush": "road_dirt",
                 "from_building": "a", "to": [5, 5]}],
        }
        for label, ops in cases.items():
            raises(session_mod.SessionError,
                   lambda o=ops: s.import_proposal(
                       text=json.dumps(reply(s, o))), None)


@test
def a_proposal_for_another_map_is_refused(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        other = dict(reply(s, []))
        other["map"] = "mill_interior"
        raises(session_mod.SessionError,
               lambda: s.import_proposal(text=json.dumps(other)),
               "mill_interior")


@test
def a_label_is_plain_text_and_nothing_else(ctx):
    """Section 2: render labels as plain text; execute nothing."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        nasty = "<img src=x onerror=alert(1)>\u0007 drop table maps;"
        got = s.import_proposal(text=json.dumps(reply(s, [
            {"id": "a", "action": "area", "brush": "forest",
             "rect": [3, 3, 4, 4], "label": nasty}])))
        label = got["operations"][0]["label"]
        ok("\u0007" not in label, "control characters are stripped")
        ok("<img" in label,
           "and the rest is kept VERBATIM as text -- it is shown with "
           "textContent, never parsed as markup")


@test
def nothing_in_the_path_reads_a_file_it_was_not_given(ctx):
    """Section 2: no script execution, no fetch, no arbitrary file access."""
    src = (ROOT / "nesmap" / "proposal.py").read_text()
    for forbidden in ("subprocess", "eval(", "exec(", "urllib", "requests",
                      "socket", "os.system", "__import__"):
        ok(forbidden not in src, f"proposal.py does not use {forbidden}")
    ok("pathlib.Path(path).read_text()" in src or "read_text()" in src,
       "it reads only the file the caller hands it")


@test
def the_service_confines_a_proposal_file_to_the_open_project(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        st = ctx.studio(tmp)
        for bad in ("../../etc/passwd", "/etc/passwd", "a/../../b.json",
                    "notes.txt", 7, None, "x" * 500):
            raises(Exception,
                   lambda v=bad: st.handle("proposal_import",
                                           {"path": v}))


# ================================================================ planning ==

@test
def every_action_resolves_through_the_editors_own_code(ctx):
    """Section 2: roads, rivers, woods, clearings, squares and buildings."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp, select=[2, 2, 14, 18])
        got = s.import_proposal(text=json.dumps(reply(s, [
            {"id": "road", "action": "route", "label": "a road",
             "brush": "road_dirt", "points": [[3, 16], [10, 16]]},
            {"id": "wood", "action": "area", "label": "a wood",
             "brush": "forest", "rect": [3, 3, 6, 5]},
            {"id": "clearing", "action": "clear", "label": "a clearing",
             "brush": "forest", "rect": [4, 4, 5, 4],
             "depends_on": ["wood"]},
            {"id": "house", "action": "building", "label": "a house",
             "preset": "cottage", "at": [8, 8], "size": [3, 3],
             "door_side": "south"},
            {"id": "path", "action": "approach", "label": "its path",
             "brush": "road_dirt", "from_building": "house", "to": [9, 16],
             "depends_on": ["house", "road"]},
        ])))
        states = {op["id"]: op["state"] for op in got["operations"]}
        eq(states, {"road": "enabled", "wood": "enabled",
                    "clearing": "enabled", "house": "enabled",
                    "path": "enabled"}, json.dumps(got["blocked"]))
        ok(got["changed"] > 20, f"{got['changed']} squares change")
        house = next(o for o in got["operations"] if o["id"] == "house")
        ok(house["door"], "the building reports its door")
        ok("approach_cell" in house, "and the square in front of it")
        road = next(o for o in got["operations"] if o["id"] == "road")
        shapes = {c["after"] for c in road["cells"]}
        ok(len(shapes) > 1,
           f"a connecting brush CHOSE ITS SHAPES rather than stamping one "
           f"metatile: the road used {sorted(shapes)}")
        # A fringe brush -- a river -- shapes squares OUTSIDE its own stroke,
        # and those are the ones reported as `shaped`.
        s.proposal_discard()
        wet = s.import_proposal(text=json.dumps(reply(s, [
            {"id": "brook", "action": "route", "brush": "river",
             "points": [[4, 12], [4, 16]]}])))
        brook = wet["operations"][0]
        ok(brook["shaped"] > 0,
           f"and a fringe brush shaped the banks beside it: "
           f"{brook['painted']} painted, {brook['shaped']} shaped")


@test
def an_unavailable_family_is_an_actionable_error(ctx):
    """Section 2: show actionable errors for unavailable families."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp, provision=False)
        got = s.import_proposal(text=json.dumps(reply(s, [
            {"id": "road", "action": "route", "brush": "road_dirt",
             "points": [[3, 16], [8, 16]]}])))
        op = got["operations"][0]
        eq(op["state"], "blocked")
        ok(any("artwork" in w or "map tile" in w for w in op["blocked"]),
           json.dumps(op["blocked"]))
        got2 = s.import_proposal(text=json.dumps(reply(s, [
            {"id": "road", "action": "route", "brush": "lava",
             "points": [[3, 16], [8, 16]]}])))
        ok(any("not a brush this project has" in w
               for w in got2["operations"][0]["blocked"]),
           json.dumps(got2["operations"][0]["blocked"]))
        ok(any("road_dirt" in w for w in got2["operations"][0]["blocked"]),
           "and it lists what IS available")


@test
def planning_is_deterministic(ctx):
    """Section 3: repeated planning with identical input yields identical
    results. Asserted on the whole plan, not on a count."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp, select=[2, 2, 14, 18])
        text = json.dumps(reply(s, [
            {"id": "road", "action": "route", "brush": "road_dirt",
             "points": [[3, 16], [10, 16]]},
            {"id": "wood", "action": "area", "brush": "forest",
             "rect": [3, 3, 6, 5]},
        ]))
        runs = []
        for _ in range(3):
            s.proposal_discard()
            got = s.import_proposal(text=text)
            runs.append(json.dumps(
                {k: got[k] for k in ("cells", "rows_after", "legend_after",
                                     "operations", "changed")},
                sort_keys=True))
        eq(len(set(runs)), 1, "three identical plans from identical input")


@test
def a_subset_is_replanned_from_the_baseline(ctx):
    """Section 3: recompute from the same baseline after every change."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp, select=[2, 2, 14, 18])
        s.import_proposal(text=json.dumps(reply(s, [
            {"id": "wood", "action": "area", "brush": "forest",
             "rect": [4, 4, 7, 6]},
            {"id": "clearing", "action": "clear", "brush": "forest",
             "rect": [5, 5, 6, 5], "depends_on": ["wood"]},
        ])))
        both = s.proposal_plan()
        only_wood = s.proposal_choose(enabled=["wood"])
        ok(only_wood["changed"] != both["changed"],
           "rejecting the clearing changes the result")
        clearing = next(o for o in only_wood["operations"]
                        if o["id"] == "clearing")
        eq(clearing["state"], "rejected")
        eq(clearing["changed"], 0, "and contributes nothing")
        back = s.proposal_choose(enabled=["wood", "clearing"])
        eq(json.dumps(back["cells"], sort_keys=True),
           json.dumps(both["cells"], sort_keys=True),
           "and putting it back reproduces the original plan exactly")


@test
def a_rejected_dependency_orphans_what_needed_it(ctx):
    """Section 3: explain dependencies; never silently re-enable."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp, select=[2, 2, 14, 18])
        s.import_proposal(text=json.dumps(reply(s, [
            {"id": "road", "action": "route", "brush": "road_dirt",
             "points": [[3, 16], [10, 16]]},
            {"id": "house", "action": "building", "preset": "cottage",
             "at": [8, 8], "size": [3, 3], "door_side": "south"},
            {"id": "path", "action": "approach", "brush": "road_dirt",
             "from_building": "house", "to": [9, 16],
             "depends_on": ["house", "road"]},
        ])))
        got = s.proposal_choose(enabled=["road", "path"])
        path = next(o for o in got["operations"] if o["id"] == "path")
        eq(path["state"], "orphaned")
        eq(path["changed"], 0, "an orphan writes nothing")
        ok(any("house" in w for w in path["orphan_because"]),
           json.dumps(path["orphan_because"]))
        eq([o["id"] for o in got["orphaned"]], ["path"],
           "and the plan names it at the top level too")
        back = s.proposal_choose(enabled=["road", "house", "path"])
        eq(next(o for o in back["operations"]
                if o["id"] == "path")["state"], "enabled",
           "accepting what it needed brings it back -- when the designer says")


@test
def individual_squares_can_be_excluded_where_they_are_independent(ctx):
    """Section 3: exclude individual cell changes where independent."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp, select=[2, 2, 14, 18])
        s.import_proposal(text=json.dumps(reply(s, [
            {"id": "wood", "action": "area", "brush": "forest",
             "rect": [4, 4, 7, 6]}])))
        full = s.proposal_plan()
        cells = [c["cell"] for c in full["operations"][0]["cells"]][:3]
        cut = s.proposal_choose(excluded=cells)
        ok(cut["changed"] < full["changed"],
           f"{cut['changed']} < {full['changed']}")
        eq(cut["operations"][0]["excluded"], 3, "and it says how many")
        ok(any("shaped again" in w
               for w in cut["operations"][0]["warnings"]),
           "and that the rest was shaped again around the gap")


@test
def a_building_is_the_smallest_thing_that_can_be_rejected(ctx):
    """Section 3: keep an indivisible structure intact and explain the unit."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp, select=[2, 2, 14, 18])
        got = s.import_proposal(text=json.dumps(reply(s, [
            {"id": "house", "action": "building", "preset": "cottage",
             "at": [8, 8], "size": [3, 3], "door_side": "south"}])))
        house = got["operations"][0]
        eq(house["divisible"], False)
        ok("whole or not at all" in house["unit_note"], house["unit_note"])
        cells = [c["cell"] for c in house["cells"]][:2]
        kept = s.proposal_choose(excluded=cells)
        eq(kept["operations"][0]["changed"], house["changed"],
           "excluding squares of a building changes nothing: it is one unit")


# ============================================================ protections ===

@test
def a_proposal_cannot_write_a_pin_a_character_or_a_door(ctx):
    """Section 3: protect pins, NPCs, starting positions, doors and arrivals."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.set_pin([5, 5], True)
        spawn = list(s.doc.map["spawn"])
        npc = list((s.doc.map["npcs"] or [])[0]["at"])
        door = list((s.doc.map["transitions"] or [])[0]["at"])
        for label, cell in (("a pin", [5, 5]), ("the start", spawn),
                            ("a character", npc), ("a door", door)):
            got = s.import_proposal(text=json.dumps(reply(s, [
                {"id": "over", "action": "area", "brush": "forest",
                 "rect": [cell[0], cell[1], cell[0], cell[1]]}])))
            op = got["operations"][0]
            eq(op["state"], "blocked", f"{label} at {cell} must be refused")
            ok(op["conflicts"], f"{label}: {json.dumps(op)[:200]}")
            eq(got["applicable"], False)
            s.proposal_discard()


@test
def a_proposal_cannot_write_outside_the_selection(ctx):
    """Section 3: every write inside the region, edge repairs included."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp, select=[2, 2, 8, 8])
        got = s.import_proposal(text=json.dumps(reply(s, [
            {"id": "wide", "action": "area", "brush": "forest",
             "rect": [6, 6, 12, 12]}])))
        op = got["operations"][0]
        eq(op["state"], "outside")
        ok(op["outside"], "the squares outside are named")
        ok(any("will not widen" in w for w in op["warnings"]),
           json.dumps(op["warnings"]))
        eq(got["applicable"], False, "and the plan is not applicable")
        eq(op["changed"], 0, "nothing of it is counted as a change")


@test
def automatic_edge_repair_is_inside_the_region_too(ctx):
    """Section 3: INCLUDING automatic edge repairs.

    A brush shapes the squares around what it draws. Drawing right up to the
    edge of the selection makes the rule want to shape the square outside it,
    and that is the case this checks -- it is the one that would otherwise
    widen a selection silently.
    """
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp, select=[4, 4, 10, 10])
        got = s.import_proposal(text=json.dumps(reply(s, [
            {"id": "edge", "action": "area", "brush": "forest",
             "rect": [4, 4, 10, 10]}])))
        op = got["operations"][0]
        ok(op["state"] in ("outside", "enabled"),
           f"either it fits or it is held back, never silently widened: "
           f"{op['state']}")
        if op["state"] == "enabled":
            for c in op["cells"]:
                x, y = c["cell"]
                ok(4 <= x <= 10 and 4 <= y <= 10,
                   f"({x},{y}) is outside the selection and was still written")


@test
def the_findings_tell_new_problems_from_old_ones(ctx):
    """Section 3: compare route, collision and capacity before and after."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp, select=[2, 2, 20, 20])
        got = s.import_proposal(text=json.dumps(reply(s, [
            {"id": "wood", "action": "area", "brush": "forest",
             "rect": [3, 3, 6, 5]}])))
        f = got["findings"]
        for key in ("before_count", "after_count", "new", "fixed",
                    "unchanged_count"):
            ok(key in f, f"the findings carry {key}")
        ok(got["capacity"]["before"]["total"], "and the capacity before")
        ok(got["capacity"]["after"]["total"], "and after")


@test
def a_proposal_that_breaks_a_route_says_so_as_a_NEW_problem(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp, select=[12, 10, 20, 16])
        # The fixture's bridge is the only way across the river. Paving it
        # with trees is exactly the thing the comparison is for.
        bridge = [(x, y) for y, row in enumerate(s.doc.map["rows"])
                  for x, ch in enumerate(row)
                  if (s.doc.map["legend"] or {}).get(ch) == "bridge"]
        if not bridge:
            return
        bx, by = bridge[0]
        s.select([bx - 1, by - 1], [bx + 1, by + 1])
        got = s.import_proposal(text=json.dumps(reply(s, [
            {"id": "block", "action": "area", "brush": "forest",
             "rect": [bx, by, bx, by]}])))
        op = got["operations"][0]
        ok(op["state"] == "blocked" or got["findings"]["new"],
           "blocking the only crossing is either refused outright or reported "
           "as a NEW problem -- never silently applied: "
           + json.dumps({"state": op["state"],
                         "new": len(got["findings"]["new"])}))


# =========================================================== the transaction

@test
def importing_and_previewing_write_nothing(ctx):
    """Section 4: import, preview, cancellation and rejection leave the
    document, the history and the saved files untouched."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp, select=[2, 2, 14, 18])
        s.save_project()
        before_disk = export.tree_hashes(s.root)
        before_rev = s.doc.revision
        before_hist = len(s.history._undo)
        text = json.dumps(reply(s, [
            {"id": "wood", "action": "area", "brush": "forest",
             "rect": [4, 4, 7, 6]},
            {"id": "road", "action": "route", "brush": "road_dirt",
             "points": [[3, 16], [10, 16]]}]))
        for _ in range(3):
            s.import_proposal(text=text)
            s.proposal_plan()
            s.proposal_choose(enabled=["wood"])
            s.proposal_choose(excluded=[[4, 4]])
            s.proposal_discard()
        eq(s.doc.revision, before_rev, "the document is untouched")
        eq(len(s.history._undo), before_hist, "the history is untouched")
        eq(export.tree_hashes(s.root), before_disk, "the files are untouched")


@test
def apply_is_one_undoable_transaction(ctx):
    """Section 4: exactly the reviewed subset, in one undoable transaction."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp, select=[2, 2, 14, 18])
        s.import_proposal(text=json.dumps(reply(s, [
            {"id": "wood", "action": "area", "brush": "forest",
             "rect": [4, 4, 7, 6]},
            {"id": "road", "action": "route", "brush": "road_dirt",
             "points": [[3, 16], [10, 16]]}])))
        planned = s.proposal_plan()
        rows_before = list(s.doc.map["rows"])
        hist = len(s.history._undo)
        done = s.apply_proposal_plan(revision=s.doc.revision)
        eq(done["applied"], True)
        eq(done["changed"], planned["changed"],
           "exactly what the preview promised")
        eq(list(s.doc.map["rows"]), list(planned["rows_after"]),
           "AND THE EXACT SQUARES: the applied map is the previewed map")
        eq(len(s.history._undo), hist + 1, "one history entry, not two")
        s.history.undo()
        eq(list(s.doc.map["rows"]), rows_before,
           "and one undo takes all of it back")
        s.history.redo()
        eq(list(s.doc.map["rows"]), list(planned["rows_after"]),
           "and redo puts all of it back")


@test
def only_the_reviewed_subset_is_applied(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp, select=[2, 2, 14, 18])
        s.import_proposal(text=json.dumps(reply(s, [
            {"id": "wood", "action": "area", "brush": "forest",
             "rect": [4, 4, 7, 6]},
            {"id": "road", "action": "route", "brush": "road_dirt",
             "points": [[3, 16], [10, 16]]}])))
        subset = s.proposal_choose(enabled=["road"])
        done = s.apply_proposal_plan(revision=s.doc.revision)
        eq(done["operations"], ["road"])
        eq(done["changed"], subset["changed"])
        eq(list(s.doc.map["rows"]), list(subset["rows_after"]),
           "the rejected operation left no trace")


@test
def a_stale_plan_is_refused_even_after_another_tab_edits(ctx):
    """Section 4: reject stale plans; never force a stale semantic plan."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp, select=[2, 2, 14, 18])
        s.import_proposal(text=json.dumps(reply(s, [
            {"id": "wood", "action": "area", "brush": "forest",
             "rect": [4, 4, 7, 6]}])))
        # ANOTHER TAB: an ordinary edit through the same session, which is
        # exactly what a second browser tab produces.
        _hand_edit(s, [20, 20])
        plan_now = s.proposal_plan()
        eq(plan_now["staleness"]["state"], "stale")
        ok("another tab" in plan_now["staleness"]["message"],
           plan_now["staleness"]["message"])
        raises(session_mod.SessionError,
               lambda: s.apply_proposal_plan(revision=s.doc.revision),
               "STALE")
        ok(not any(e.label.startswith("proposal:")
                   for e in s.history._undo),
           "and nothing was written")
        # There is NO force for a semantic plan. The version-1 override is a
        # separate contract and is still there.
        ok("force" not in str(
            s.apply_proposal_plan.__doc__ or ""),
           "apply_proposal_plan has no force door")


@test
def apply_refuses_when_the_map_moved_between_preview_and_apply(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp, select=[2, 2, 14, 18])
        got = s.import_proposal(text=json.dumps(reply(s, [
            {"id": "wood", "action": "area", "brush": "forest",
             "rect": [4, 4, 7, 6]}])))
        reviewed = got["expect_revision"]
        _hand_edit(s, [20, 20])
        raises(session_mod.SessionError,
               lambda: s.apply_proposal_plan(expect_revision=reviewed,
                                             revision=s.doc.revision),
               "moved between the preview and Apply")


@test
def an_empty_change_creates_no_history(ctx):
    """Section 4: empty changes create no history."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp, select=[2, 2, 14, 18])
        s.import_proposal(text=json.dumps(reply(s, [
            {"id": "wood", "action": "area", "brush": "forest",
             "rect": [4, 4, 7, 6]}])))
        s.apply_proposal_plan(revision=s.doc.revision)
        hist = len(s.history._undo)
        # The same proposal again, against the result: nothing to change.
        s.import_proposal(text=json.dumps(reply(s, [
            {"id": "wood", "action": "area", "brush": "forest",
             "rect": [4, 4, 7, 6]}])))
        again = s.proposal_plan()
        eq(again["changed"], 0, "an identical second pass changes nothing")
        raises(session_mod.SessionError,
               lambda: s.apply_proposal_plan(revision=s.doc.revision),
               "nothing")
        eq(len(s.history._undo), hist, "and made no history entry")


@test
def a_failure_during_apply_leaves_no_partial_edit(ctx):
    """Section 4: roll back completely on error. Prove no partial edits.

    The write is ONE call -- `document.apply_result` swaps rows, legend and
    editor metadata together or not at all -- so the way to prove this is to
    make that call fail and look at everything afterwards.
    """
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp, select=[2, 2, 14, 18])
        s.import_proposal(text=json.dumps(reply(s, [
            {"id": "wood", "action": "area", "brush": "forest",
             "rect": [4, 4, 7, 6]},
            {"id": "road", "action": "route", "brush": "road_dirt",
             "points": [[3, 16], [10, 16]]}])))
        rows_before = list(s.doc.map["rows"])
        legend_before = dict(s.doc.map["legend"])
        rev_before = s.doc.revision
        hist_before = len(s.history._undo)

        boom = RuntimeError("the disk caught fire")
        real = s.doc.apply_result

        def explode(*a, **k):
            raise boom

        s.doc.apply_result = explode
        try:
            raises(RuntimeError,
                   lambda: s.apply_proposal_plan(revision=s.doc.revision),
                   "disk caught fire")
        finally:
            s.doc.apply_result = real
        eq(list(s.doc.map["rows"]), rows_before, "no row changed")
        eq(dict(s.doc.map["legend"]), legend_before, "no legend entry changed")
        eq(s.doc.revision, rev_before, "the revision did not move")
        eq(len(s.history._undo), hist_before, "and no history was made")
        # And the proposal is still there to try again.
        ok(s.pending_semantic, "the reviewed proposal survives the failure")


@test
def applying_does_not_save_or_export(ctx):
    """Section 4: Save Project and Export stay explicit."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp, select=[2, 2, 14, 18])
        s.save_project()
        before = export.tree_hashes(s.root)
        s.import_proposal(text=json.dumps(reply(s, [
            {"id": "wood", "action": "area", "brush": "forest",
             "rect": [4, 4, 7, 6]}])))
        s.apply_proposal_plan(revision=s.doc.revision)
        eq(export.tree_hashes(s.root), before,
           "applying wrote nothing to disk")
        ok(s.doc.dirty, "the map is dirty, and saving is still the designer's")


@test
def the_result_survives_a_save_and_a_reopen(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp, select=[2, 2, 14, 18])
        s.import_proposal(text=json.dumps(reply(s, [
            {"id": "wood", "action": "area", "brush": "forest",
             "rect": [4, 4, 7, 6]}])))
        planned = s.proposal_plan()
        s.apply_proposal_plan(revision=s.doc.revision)
        s.save_project()
        again = session_mod.Session(s.root, ctx.engine,
                                    draft_root=pathlib.Path(tmp) / "d2")
        again.load_rules(RULES)
        again.open_map("watermill_i")
        eq(list(again.doc.map["rows"]), list(planned["rows_after"]),
           "the applied result came back after a restart")


@test
def a_proposal_exports_through_the_existing_gates(ctx):
    """Section 4: the compiler, validation and destructive gates remain
    authoritative."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp, select=[2, 2, 14, 18])
        s.import_proposal(text=json.dumps(reply(s, [
            {"id": "wood", "action": "area", "brush": "forest",
             "rect": [4, 4, 6, 5]}])))
        s.apply_proposal_plan(revision=s.doc.revision)
        done = s.export_playable()
        eq(done.get("ok"), True, json.dumps(done.get("errors")))


# ========================================================== portability ====

@test
def the_same_proposal_shape_works_on_another_legend(ctx):
    """Section 5: semantic portability.

    The SAME operations, with the brush and preset names taken from each
    project's own brief, applied to a map whose legend is different. A
    version-1 proposal -- a list of legend characters -- could not do this at
    all, which is the whole reason version 2 exists.
    """
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        # A second map in the same project with a DIFFERENT legend: a blank
        # interior, filled with floor, which shares no characters with the
        # village beyond what it is given.
        out = s.create_map("Other Ground", 24, 20, terrain="grass",
                           kind="village")
        s.open_map(out["name"])
        before_legend = dict(s.doc.map["legend"])
        b = s.proposal_brief()["brief"]
        road = next(x["brush"] for x in b["brushes"]
                    if x["ready"] and x["connects"] and x["walkable"])
        got = s.import_proposal(text=json.dumps(reply(s, [
            {"id": "road", "action": "route", "brush": road,
             "points": [[3, 10], [12, 10]]}])))
        eq(got["operations"][0]["state"], "enabled",
           json.dumps(got["operations"][0]["blocked"]))
        ok(got["legend_added"],
           "the map gained the legend entries the brush needed, as part of "
           "the same transaction")
        s.apply_proposal_plan(revision=s.doc.revision)
        ok(dict(s.doc.map["legend"]) != before_legend,
           "and the legend really changed")
        s.history.undo()
        eq(dict(s.doc.map["legend"]), before_legend,
           "one undo takes the legend back with the squares")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="build/engine-m2f6")
    ap.add_argument("--only")
    a = ap.parse_args()
    path = pathlib.Path(a.engine).expanduser()
    if not path.is_absolute():
        path = (ROOT / path).resolve()
    ctx = Ctx(path)
    chosen = [t for t in TESTS if not a.only or a.only in t.__name__]
    passed, failed = 0, []
    for t in chosen:
        try:
            t(ctx)
            passed += 1
            print(f"  ok    {t.__name__}")
        except Exception as exc:
            failed.append((t.__name__, exc))
            print(f"  FAIL  {t.__name__}: {exc}")
    print(f"\n{passed} passed, {len(failed)} failed, of {len(chosen)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
