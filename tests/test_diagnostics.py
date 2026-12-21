#!/usr/bin/env python3
"""MAP-3-R1 tests: the message catalog, the grouping, and the preview warnings.

    python3 tests/test_diagnostics.py --engine ~/workplace/jrpg-engine

TWO KINDS OF CHECK, DELIBERATELY SEPARATE.

  * **Presentation regression.** A fixed list of findings goes in and a fixed
    presentation comes out. No validator runs. This is the Executive's exact
    reported input, preserved verbatim, so a change to the catalog or the
    grouping can be seen rather than inferred.

  * **The live validator.** The same terrain change is made in a real project
    and the real checkers run. Its findings are compared with the pasted ones
    BY IDENTITY AND MULTIPLICITY, independent of ordering, and any difference
    is reported rather than tolerated.

The second is what makes the first trustworthy: a presentation test alone would
keep passing after the validator stopped producing the findings it presents.
"""

from __future__ import annotations

import argparse
import collections
import json
import pathlib
import shutil
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from nesmap import (compiler, diagnostics as dg, export, session as session_mod,
                    validate)
from test_toolkit import eq, ok                              # noqa: E402

TESTS = []


def test(fn):
    TESTS.append(fn)
    return fn


# =================================== the Executive's reported input, as given =
#
# FIVE FINDINGS, PRESERVED EXACTLY. These are abbreviated records: a code, a
# cell and nothing else -- no map, no period, no route identity. That is the
# point of keeping them. A presenter handed this much and no more must NOT
# claim a shared cause, because none has been demonstrated to it.

EXECUTIVE_REPORT = [
    {"code": "BLOCKED_SPAWN", "severity": "error", "map": None,
     "cell": [3, 12], "message": "The player cannot start here.", "detail": {}},
    {"code": "ROUTE_START_BLOCKED", "severity": "error", "map": None,
     "cell": [3, 12], "message": "The route to the mill door cannot start.",
     "detail": {}},
    {"code": "ROUTE_UNREACHABLE", "severity": "error", "map": None,
     "cell": [3, 12],
     "message": "Check whether the return route ends at the blocked west "
                "approach.", "detail": {}},
    {"code": "ROUTE_START_BLOCKED", "severity": "error", "map": None,
     "cell": [3, 12],
     "message": "The route to the west bridge approach cannot start.",
     "detail": {}},
    {"code": "NPC_IN_TERRAIN", "severity": "error", "map": None,
     "cell": [6, 10], "message": "Carter cannot stand here.", "detail": {}},
]

#: The terrain the regression case paints, and what was there to start with.
#: Recorded so a repair can be checked against the original rather than against
#: an assumption about it.
CASE_CELLS = {
    (3, 12): {"was": "path", "role": "the starting position and the west "
                                     "approach landmark"},
    (6, 10): {"was": "grass", "role": "Carter's position"},
}
CASE_BRUSH = "Z"          # stone_wall: solid, therefore not walkable


def multiset(findings):
    """`{(code, cell): count}` -- identity and multiplicity, order-free."""
    return collections.Counter(
        (f["code"], tuple(f["cell"]) if f.get("cell") else None)
        for f in findings)


class Ctx:
    def __init__(self, engine_path, repo):
        self.repo = repo
        self.engine_path = engine_path
        self.engine = compiler.EngineRef.discover(engine_path)

    def session(self, tmp):
        out = pathlib.Path(tmp) / "project"
        export.materialize(self.repo / "fixtures" / "watermill-art", out)
        return session_mod.Session(out, self.engine,
                                   draft_root=pathlib.Path(tmp) / "drafts")

    def present(self, s):
        project = dg.Project(s.merged_maps(), s.tileset)
        issues = dg.group(dg.present(s.findings(), project=project), project)
        return [i.as_dict() for i in issues]


# ============================================ presentation, no validator run ==

@test
def the_pasted_report_presents_without_a_project(ctx):
    """Abbreviated records must still read as something."""
    issues = [i.as_dict() for i in dg.present(EXECUTIVE_REPORT)]
    eq(len(issues), 5, "one issue per finding before grouping")
    for i in issues:
        ok(i["headline"], f"{i['codes']} has no headline")
        ok(i["consequence"], f"{i['codes']} has no consequence")
        ok(i["repair"], f"{i['codes']} has no repair")
        eq(i["severity"], "error", "every one of the five is blocking")
        eq(i["severity_label"], "Must fix", "and says so in words")
        ok(i["technical"], "the original finding is preserved")


@test
def abbreviated_records_do_not_invent_a_shared_cause(ctx):
    """UNCERTAINTY IS PRESERVED. Nothing proved these five hinge on one cell.

    Four of them carry the same coordinates, which is exactly the coincidence
    a careless presenter would group on. With no map, no period and no route
    identity, there is no demonstrated cause, so they stay separate.
    """
    project = dg.Project([], {})
    grouped = dg.group(dg.present(EXECUTIVE_REPORT, project=project), project)
    eq(len(grouped), 5, "no grouping without evidence")
    eq(sum(len(g.findings) for g in grouped), 5, "and nothing was lost")


@test
def the_pasted_report_claims_no_terrain_it_cannot_see(ctx):
    """With no project, there is no terrain to name -- so none is named."""
    issues = [i.as_dict() for i in dg.present(EXECUTIVE_REPORT)]
    for i in issues:
        eq(i["locate"], None, "no location can be offered without a map")
        ok(i["action"] is not None,
           f"{i['codes']} offers nothing instead of a location")
        ok("stone_wall" not in i["consequence"],
           "terrain must not be invented")


@test
def every_finding_survives_grouping(ctx):
    """The property that makes grouping safe, stated as a test."""
    project = dg.Project([], {})
    grouped = dg.group(dg.present(EXECUTIVE_REPORT, project=project), project)
    got = multiset([f for g in grouped for f in g.findings])
    eq(got, multiset(EXECUTIVE_REPORT),
       "the grouped issues contain exactly the findings that went in")


@test
def an_unknown_code_gets_a_safe_fallback(ctx):
    """Never a traceback in a headline, and never an invented fix."""
    made_up = [{"code": "SOMETHING_NEW_42", "severity": "error",
                "map": "watermill_i", "cell": [1, 1],
                "message": "Traceback (most recent call last): boom",
                "detail": {"internal": True}}]
    i = dg.present(made_up)[0].as_dict()
    ok("SOMETHING_NEW_42" in i["headline"], i["headline"])
    ok("Traceback" not in i["headline"],
       "a traceback must not be promoted into the headline")
    ok("Draft" in i["repair"], "the fallback offers the one safe action")
    eq(i["severity"], "error", "the severity is the checker's, not ours")
    ok("Traceback" in json.dumps(i["technical"]),
       "but the original text is still preserved in full")


@test
def the_catalog_covers_every_code_the_toolkit_can_raise(ctx):
    """Inventory. A code with no entry falls back, which is safe but generic.

    This test does not fail on a gap -- it REPORTS one, because the fallback is
    deliberate. It fails only if the coverage figure is not recorded.
    """
    import re
    codes = set()
    for mod in ("validate", "routes", "safety", "shared", "periods"):
        src = (pathlib.Path(__file__).resolve().parent.parent / "nesmap"
               / f"{mod}.py").read_text()
        codes |= set(re.findall(r'Finding\(\s*\n?\s*"([A-Z0-9_]+)"', src))
    missing = sorted(c for c in codes if c not in dg.CATALOG)
    covered = len(codes) - len(missing)
    print(f"        catalog covers {covered} of {len(codes)} codes"
          + (f"; falling back for {', '.join(missing)}" if missing else ""))
    ok(covered >= len(codes) - 12,
       f"too many codes fall back: {missing}")
    for c in codes:
        entry = dg.CATALOG.get(c) or dg.unknown_entry(c)
        ok(entry["topic"] in {t for t in GUIDE_TOPICS},
           f"{c} points at guide topic {entry['topic']!r}, which does not exist")


#: The guide topic ids, read from the front end so the two cannot drift.
GUIDE_TOPICS = set()


def _load_guide_topics():
    src = (pathlib.Path(__file__).resolve().parent.parent / "nesmap" / "studio"
           / "static" / "guide.js").read_text()
    import re
    GUIDE_TOPICS.update(re.findall(r"^\s*id:\s*'([a-z-]+)',", src, re.M))


# ========================================================== the live validator =

@test
def the_live_validator_reproduces_the_reported_findings(ctx):
    """IDENTITY AND MULTIPLICITY, order-free -- and differences reported."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        for (x, y), info in CASE_CELLS.items():
            got = s.doc.metatile_at(x, y)
            eq(got["name"], info["was"],
               f"({x},{y}) should start as {info['was']}")
        s.set_brush(CASE_BRUSH)
        for cell in CASE_CELLS:
            s.stroke([list(cell)])

        live = s.findings()
        errors = [f for f in live if f["severity"] == "error"]
        want = multiset(EXECUTIVE_REPORT)
        got = multiset([dict(f, cell=f["cell"]) for f in errors])
        # The Executive reported errors only; the live run also warns.
        warnings = [f for f in live if f["severity"] != "error"]
        print(f"        live: {len(errors)} errors, {len(warnings)} warnings")
        if got != want:
            print(f"        DIFFERENCE  live-only: "
                  f"{sorted((got - want).elements())}  "
                  f"reported-only: {sorted((want - got).elements())}")
        eq(got, want,
           "the live errors match the reported five by identity and count")
        # Documented difference, asserted so it cannot change silently.
        eq(sorted(f["code"] for f in warnings),
           ["LANDMARK_INCOMPLETE", "LANDMARK_INCOMPLETE",
            "LANDMARK_TERRAIN_DRIFT"],
           "the live run adds three warnings the report omitted")


@test
def the_live_run_shows_two_primary_issues_with_all_five_checks(ctx):
    """What the assignment asks for, once the route metadata is there."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.set_brush(CASE_BRUSH)
        for cell in CASE_CELLS:
            s.stroke([list(cell)])
        issues = ctx.present(s)
        blocking = [i for i in issues if i["blocking"]]
        eq(len(blocking), 2, "two primary issues")
        eq(sum(i["checks"] for i in blocking), 5,
           "with all five checks accessible")

        spawn = next(i for i in blocking if i["locate"]["cell"] == [3, 12])
        npc = next(i for i in blocking if i["locate"]["cell"] == [6, 10])
        eq(spawn["checks"], 4, "four checks hinge on the starting position")
        eq(sorted(spawn["codes"]),
           ["BLOCKED_SPAWN", "ROUTE_START_BLOCKED", "ROUTE_UNREACHABLE"],
           "and they are the ones the report named")
        ok("starting position" in spawn["headline"].lower(), spawn["headline"])
        ok("paths start here" in spawn["consequence"], spawn["consequence"])
        ok("Carter" in npc["headline"], npc["headline"])
        eq(npc["checks"], 1, "the character is its own problem")

        # Location, terrain and walkability -- all of it, for both.
        for i in blocking:
            loc = i["locate"]
            eq(loc["map"], "watermill_i", "the right map")
            eq(loc["period"], 1, "the right period")
            eq(loc["terrain"], "stone_wall", "the terrain it found")
            eq(loc["walkable"], False, "reported as not walkable")
        eq(spawn["locate"]["landmarks"], ["west_approach"],
           "and the landmark on that square is named")


@test
def distinct_routes_stay_distinct_in_the_technical_block(ctx):
    """Two routes with the same code AND the same cell must not collapse."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.set_brush(CASE_BRUSH)
        s.stroke([[3, 12]])
        issues = ctx.present(s)
        spawn = next(i for i in issues
                     if i["locate"] and i["locate"]["cell"] == [3, 12]
                     and i["blocking"])
        starts = [f for f in spawn["technical"]
                  if f["code"] == "ROUTE_START_BLOCKED"]
        eq(len(starts), 2, "both blocked starts are present")
        eq(len({f["detail"]["route"] for f in starts}), 2,
           "and they are different routes, kept apart by their identity")


@test
def repairing_the_start_leaves_the_character_visible(ctx):
    """Step by step, exactly as the assignment's walkthrough has it."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.set_brush(CASE_BRUSH)
        s.stroke([[3, 12]])
        s.stroke([[6, 10]])
        eq(len([i for i in ctx.present(s) if i["blocking"]]), 2, "two to fix")

        s.set_brush("#")                      # path -- what (3,12) was
        s.stroke([[3, 12]])
        after = [i for i in ctx.present(s) if i["blocking"]]
        eq(len(after), 1, "repairing the start leaves one")
        ok("Carter" in after[0]["headline"],
           f"and it is the character: {after[0]['headline']}")

        s.set_brush(".")                      # grass -- what (6,10) was
        s.stroke([[6, 10]])
        eq([i for i in ctx.present(s) if i["blocking"]], [],
           "repairing both leaves a clean baseline")
        eq(s.doc.metatile_at(3, 12)["name"], "path", "the original terrain")
        eq(s.doc.metatile_at(6, 10)["name"], "grass", "and the other")


@test
def the_clean_baseline_can_still_be_saved(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.set_brush(CASE_BRUSH)
        s.stroke([[3, 12]])
        s.stroke([[6, 10]])
        refused = s.save()
        eq(refused["ok"], False, "the broken map is refused")
        s.set_brush("#")
        s.stroke([[3, 12]])
        s.set_brush(".")
        s.stroke([[6, 10]])
        saved = s.save()
        ok(saved["ok"], f"the repaired map saves: {saved}")


@test
def an_independent_crossing_failure_survives_the_start_repair(ctx):
    """The bridge problem is NOT the starting position's problem.

    While the start is blocked the route analysis never floods, so the crossing
    failure is not yet visible -- that is the validator's own behaviour. The
    moment the start is repaired it must appear, on its own, unmerged.
    """
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.set_brush(CASE_BRUSH)
        s.stroke([[3, 12]])
        s.stroke([[x, 12] for x in range(14, 18)])      # the only bridge
        first = [i for i in ctx.present(s) if i["blocking"]]
        eq(len(first), 1, "the blocked start is all that can be reported yet")

        s.set_brush("#")
        s.stroke([[3, 12]])
        after = [i for i in ctx.present(s) if i["blocking"]]
        ok(len(after) >= 1, "the crossing failure is revealed immediately")
        codes = {c for i in after for c in i["codes"]}
        eq(codes, {"ROUTE_UNREACHABLE"},
           f"and it is a path failure, not a start failure: {codes}")
        ok(all("start" not in i["headline"].lower() for i in after),
           "none of them is presented as a blocked start")
        # The one whose DESTINATION is blocked gets the destination repair;
        # the ones blocked in between get the other.
        dest = [i for i in after
                if i["locate"] and i["locate"]["walkable"] is False]
        mid = [i for i in after
               if i["locate"] and i["locate"]["walkable"] is True]
        ok(dest and all("paint it" in i["repair"] for i in dest),
           "a blocked destination is told to paint that square")
        ok(mid and all("between the two ends" in i["repair"] for i in mid),
           f"an obstruction in between is told to look for it: "
           f"{[i['repair'][:40] for i in mid]}")


@test
def a_nearby_but_unrelated_failure_is_not_absorbed(ctx):
    """Adjacency is not evidence."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.set_brush(CASE_BRUSH)
        s.stroke([[3, 12]])                 # the starting position
        s.stroke([[x, 12] for x in range(14, 18)])
        s.set_brush("#")
        s.stroke([[3, 12]])                 # repaired, so the flood runs
        issues = ctx.present(s)
        blocking = [i for i in issues if i["blocking"]]
        for i in blocking:
            eq(i["checks"], 1,
               f"{i['codes']} absorbed something it should not have")


@test
def the_same_cell_in_two_periods_is_two_problems(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        for name in ("watermill_i", "watermill_ii"):
            s.open_map(name)
            s.set_brush(CASE_BRUSH)
            s.stroke([[3, 12]])
        issues = [i for i in ctx.present(s) if i["blocking"]]
        eq(len(issues), 2, "one per period, not one merged")
        eq(sorted(i["locate"]["map"] for i in issues),
           ["watermill_i", "watermill_ii"], "named separately")
        eq(sorted(i["locate"]["period"] for i in issues), [1, 2],
           "and their periods are distinguished")
        for i in issues:
            eq(i["checks"], 4, "each keeps its own four checks")


@test
def a_capacity_failure_has_no_location_and_says_so(ctx):
    """A non-spatial failure must offer something useful instead of a cell."""
    made_up = [{"code": "BANK_OVERFLOW", "severity": "error", "map": None,
                "cell": None,
                "message": "the maps need 8321 bytes of an 8192-byte bank",
                "detail": {"used": 8321, "cap": 8192}}]
    i = dg.present(made_up)[0].as_dict()
    eq(i["locate"], None, "there is no square to show")
    ok(i["action"], "so something else is offered")
    eq(i["action"]["kind"], "capacity", "the Capacity panel")
    ok("8321" in i["consequence"] and "8192" in i["consequence"],
       f"actual usage and limit are shown: {i['consequence']}")
    ok("129 over" in i["consequence"],
       f"and the excess is stated: {i['consequence']}")
    ok("map storage" in i["headline"].lower(),
       f"in the designer's words: {i['headline']}")


@test
def capacity_wording_uses_the_designers_terms(ctx):
    for code, word in (("TILE_CAPACITY", "graphics memory"),
                       ("BANK_OVERFLOW", "map storage"),
                       ("METATILE_CAPACITY", "map tiles")):
        i = dg.present([{"code": code, "severity": "error", "map": None,
                         "cell": None, "message": "x",
                         "detail": {"used": 10, "cap": 5}}])[0].as_dict()
        text = (i["headline"] + " " + i["consequence"]).lower()
        ok(word in text, f"{code} does not say {word!r}: {text}")
        ok(i["terms"], f"{code} keeps no technical terms for lookup")


# ================================================== the preview warnings =====

@test
def a_blocking_stroke_warns_before_it_is_painted(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.set_brush(CASE_BRUSH)
        w = s.preview_warnings([[3, 12], [6, 10], [9, 9]])
        ok(w["warn"], "it warns")
        kinds = sorted(h["kind"] for h in w["hits"])
        eq(kinds, ["npc", "spawn"], "about the two that matter")
        ok("(3,12)" in w["summary"] and "(6,10)" in w["summary"], w["summary"])
        eq(s.dirty, False, "and NOTHING was painted by asking")
        eq(s.history.entries(), [], "no undo step was created")


@test
def a_walkable_replacement_does_not_warn(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.set_brush(".")
        w = s.preview_warnings([[3, 12], [6, 10]])
        eq(w["warn"], False, "grass over the spawn is not a problem")
        eq(w["walkable"], True, "because it is walkable")
        eq(w["hits"], [], "so there is nothing to report")


@test
def a_large_gesture_is_summarised_once(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.set_brush(CASE_BRUSH)
        cells = [[x, y] for y in range(8, 14) for x in range(2, 20)]
        w = s.preview_warnings(cells)
        eq(w["cells"], len(cells), "the whole gesture was considered")
        ok(w["summary"].count(".") <= 3,
           f"one short summary, not a list of 108: {w['summary']}")
        ok(str(len(cells)) in w["summary"],
           "and it says how many squares it covers")


@test
def a_warning_names_an_arrival_square(ctx):
    """A doorway's far end is the third thing that cannot be blocked."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        arrivals = [e["cell"] for e in s.snapshot()["map"]["entrances"]]
        ok(arrivals, "the fixture has an arrival square to test with")
        s.set_brush(CASE_BRUSH)
        w = s.preview_warnings([list(arrivals[0])])
        ok(w["warn"], "blocking an arrival square warns")
        ok(any(h["kind"] == "entrance" for h in w["hits"]), json.dumps(w))


@test
def the_warning_never_repairs_anything(ctx):
    """Stated as a test because it is a promise, not an implementation detail."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.set_brush(CASE_BRUSH)
        before = json.dumps(s.snapshot())
        for cells in ([[3, 12]], [[6, 10]], [[x, 12] for x in range(14, 18)]):
            s.preview_warnings(cells)
        eq(json.dumps(s.snapshot()), before,
           "asking for warnings changed nothing at all")


# ========================================= presentation changes no verdict ====

@test
def presentation_does_not_change_findings_or_the_save_decision(ctx):
    """The guarantee the whole module rests on."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.set_brush(CASE_BRUSH)
        s.stroke([[3, 12]])
        s.stroke([[6, 10]])

        before = multiset(s.findings())
        verdict_before = s.validate(force=True)["ok"]
        errors_before = len(s.validate()["errors"])

        ctx.present(s)                 # presentation runs, repeatedly
        ctx.present(s)
        s.issues()

        eq(multiset(s.findings()), before, "the findings are unchanged")
        eq(s.validate(force=True)["ok"], verdict_before, "the verdict too")
        eq(len(s.validate()["errors"]), errors_before, "and the error count")
        eq(s.save()["ok"], False, "and the save is still refused")


@test
def the_snapshot_carries_both_the_findings_and_the_issues(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.set_brush(CASE_BRUSH)
        s.stroke([[3, 12]])
        snap = s.snapshot()
        ok(snap["findings"], "the raw findings are still there")
        ok(snap["issues"], "and the presented issues beside them")
        eq(multiset(snap["findings"]), multiset(s.findings()),
           "the raw list is exactly the validator's")
        got = multiset([f for i in snap["issues"] for f in i["technical"]])
        eq(got, multiset(snap["findings"]),
           "and every finding is reachable through an issue")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="~/workplace/jrpg-engine")
    ap.add_argument("--only")
    a = ap.parse_args()
    _load_guide_topics()
    ctx = Ctx(pathlib.Path(a.engine).expanduser(),
              pathlib.Path(__file__).resolve().parent.parent)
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
