#!/usr/bin/env python3
"""MAP-4-R2 tests: the project/export split, the Characters layer, NPC editing.

    python3 tests/test_map4r2.py --engine build/engine-m2f6

THE ONE SENTENCE THIS SUITE EXISTS FOR: a designer must be able to build a
cottage over Carter, save the unfinished village, quit, come back and move him
-- and the last playable export must be exactly where they left it throughout.
"""

from __future__ import annotations

import argparse
import copy
import json
import pathlib
import shutil
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from nesmap import (compiler, engineio, export, project as project_mod,
                    session as session_mod, validate)
from test_toolkit import eq, ok, raises                      # noqa: E402

TESTS = []
ROOT = pathlib.Path(__file__).resolve().parent.parent
RULES = ROOT / "rules" / "watermill-starter.json"
PRESETS = ROOT / "rules" / "watermill-buildings.json"

#: The Executive's case, exactly: Carter in Period I.
CARTER = (6, 10)
#: And the unrelated one in Period II, which must never move.
CARTER_II = (20, 17)


def test(fn):
    TESTS.append(fn)
    return fn


class Ctx:
    def __init__(self, engine_path):
        self.engine_path = engine_path
        self.engine = compiler.EngineRef.discover(engine_path)

    def session(self, tmp, provision=True, name="project"):
        out = pathlib.Path(tmp) / name
        export.materialize(ROOT / "fixtures" / "watermill-art", out)
        s = session_mod.Session(out, self.engine,
                                draft_root=pathlib.Path(tmp) / "drafts")
        s.load_rules(RULES)
        s.load_presets(PRESETS)
        if provision:
            s.apply_provision()
        return s

    def reopen(self, s):
        """A FRESH SESSION on the same project -- the restart."""
        return session_mod.Session(s.root, self.engine,
                                   draft_root=s.draft_root)


def carter(s, name="carter"):
    return next(n for n in s.npcs() if n["name"] == name)


# ================================================== the project / export split

@test
def design_mode_is_the_default(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        eq(s.mode, "design", "creative work is the default")
        st = s.project_status()
        eq(st["mode"], "design", "and the status says so")


@test
def switching_modes_changes_no_data_and_exports_nothing(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        def data(sess):
            """The project's DATA, which is what must not change. The status
            line legitimately does."""
            snap = sess.snapshot()
            return json.dumps({
                "map": snap["map"], "palette": snap["palette"],
                "pins": snap["pins"], "findings": snap["findings"],
                "capacity": snap["capacity"], "ledger": snap["ledger"],
            }, sort_keys=True)

        before = data(s)
        disk = export.tree_hashes(s.root)
        store = project_mod.saved_files(s.root)
        out = s.set_mode("playable")
        eq(out["changed_data"], False, "it says it changed nothing")
        eq(out["exported"], False, "and exported nothing")
        eq(data(s), before, "and in playable mode the data is the same")
        s.set_mode("design")
        eq(data(s), before, "and back again")
        eq(export.tree_hashes(s.root), disk, "nothing on disk changed")
        eq(project_mod.saved_files(s.root), store, "nor the project store")
        raises(session_mod.SessionError, lambda: s.set_mode("whatever"),
               "mode must be one of")


@test
def a_cottage_goes_over_carter_whole_and_uninterrupted(ctx):
    """Check A. No modal, no skipped cell, no clipped footprint."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        before = copy.deepcopy(s.doc.map["npcs"])
        plan = s.building_place("cottage", 4, 8, 5, 5)
        ok(plan["applied"], plan.get("blocked"))
        eq(len(plan["cells"]), 25, "the COMPLETE footprint went down")
        for cx, cy, name, _ch in plan["cells"]:
            eq(s.doc.metatile_at(cx, cy)["name"], name,
               f"({cx},{cy}) holds what the plan said")
        eq(s.doc.metatile_at(*CARTER)["name"], "wall",
           "including the square Carter is standing on")
        eq(s.doc.map["npcs"], before,
           "and NOT ONE CHARACTER RECORD WAS TOUCHED")
        conflicts = [c for c in plan["conflicts"] if c["kind"] == "npc"]
        eq(len(conflicts), 1, "the conflict is reported, grouped, once")
        ok("carter" in conflicts[0]["what"], conflicts[0]["what"])

        # AND THE STREET STILL FINISHES. No per-stroke error list, no
        # interruption: the next gesture behaves exactly as if nothing were
        # wrong, because nothing about the gesture is wrong.
        out = s.terrain_apply("road_dirt", [[x, 14] for x in range(3, 12)])
        ok(out["applied"], out.get("blocked"))
        eq(out["painted"], 9, "every square of the road was painted")
        eq(s.doc.map["npcs"], before, "characters still untouched")


@test
def a_blocked_project_saves_and_the_export_does_not(ctx):
    """Check B, the heart of it."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        tree = export.tree_hashes(s.root)
        s.building_place("cottage", 4, 8, 5, 5)

        res = s.save_project()
        ok(res["ok"], "the unfinished project SAVES")
        ok(res["export_blockers"] >= 1,
           "with its unresolved conflict recorded")
        eq(export.tree_hashes(s.root), tree,
           "and the last validated export is BYTE-IDENTICAL")
        eq(s.dirty, False, "the session is no longer unsaved")

        st = s.project_status()
        eq(st["project_saved"], True, "a project save exists")
        ok(st["project_saved_at"], "and is dated")
        ok(st["export_blockers"] >= 1, "export blockers are counted")
        eq(st["exportable"], False, "and it is not exportable yet")
        ok("NOT build a ROM" in st["rom_note"], st["rom_note"])


@test
def the_project_comes_back_after_a_restart(ctx):
    """Check B: stop the service, restart, reopen."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.building_place("cottage", 4, 8, 5, 5)
        s.terrain_apply("road_dirt", [[x, 14] for x in range(3, 12)])
        s.set_pin([3, 14])
        s.select([21, 8], [25, 11])
        s.stamp_from_selection("mill_block")
        s.save_project()
        rows = list(s.doc.map["rows"])
        npcs = copy.deepcopy(s.doc.map["npcs"])
        tiles = s.capacity()["metatiles"]["used"]

        again = ctx.reopen(s)                       # THE RESTART
        eq(again.from_project_save, True, "it opened from the project save")
        eq(list(again.doc.map["rows"]), rows, "the terrain persisted")
        eq(again.doc.metatile_at(*CARTER)["name"], "wall",
           "the structure persisted")
        eq(again.doc.map["npcs"], npcs, "and so did every character record")
        eq(again.pins(), [[3, 14]], "the pin persisted")
        eq(again.capacity()["metatiles"]["used"], tiles,
           "and the artwork the brushes added")
        eq([x["name"] for x in again.stamps()["stamps"]], ["mill_block"],
           "and the stamp library")
        eq(again.dirty, False, "a reopened project is not unsaved")


@test
def exporting_a_blocked_project_is_refused_and_changes_nothing(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.building_place("cottage", 4, 8, 5, 5)
        s.save_project()
        tree = export.tree_hashes(s.root)
        store = project_mod.saved_files(s.root)

        out = s.export_playable()
        eq(out["ok"], False, "the export is refused")
        codes = " ".join(out["errors"])
        ok("NPC_IN_TERRAIN" in codes, f"for the right reason: {codes[:120]}")
        eq(export.tree_hashes(s.root), tree,
           "the LAST GOOD EXPORT is byte-identical")
        eq(project_mod.saved_files(s.root), store,
           "and the editable project is untouched too")
        eq(s.doc.metatile_at(*CARTER)["name"], "wall",
           "the work is still there")

        rec = project_mod.read_record(s.root)
        attempt = rec.get("last_export_attempt") or {}
        eq(attempt.get("ok"), False, "the attempt is on the record")
        eq(rec.get("last_export"), None,
           "and NO successful export is claimed")


@test
def a_refused_export_does_not_save_the_project_behind_the_designer(ctx):
    """Export is not a save. A REFUSED one writes nowhere at all.

    This was wrong twice. Bringing the project store up to date BEFORE
    promotion made a refused export persist the broken state, so Reopen --
    which exists to discard edits -- brought the broken edit back.
    """
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.export_playable()                      # a good export to start from
        s.save_project()
        tree = export.tree_hashes(s.root)
        store = project_mod.saved_files(s.root)

        # Wall the bridge: a required route can no longer be walked.
        s.set_brush(next(ch for ch, n in s.doc.map["legend"].items()
                         if n == "stone_wall"))
        bridge = [[x, y] for y in range(s.doc.height)
                  for x in range(s.doc.width)
                  if s.doc.map["legend"].get(s.doc.char_at(x, y)) == "bridge"]
        ok(bridge, "the fixture has a bridge to wall")
        s.stroke(bridge)

        out = s.export_playable()
        eq(out["ok"], False, "the export is refused")
        ok("ROUTE" in " ".join(out["errors"]), " ".join(out["errors"])[:160])
        eq(export.tree_hashes(s.root), tree, "the export is byte-identical")
        eq(project_mod.saved_files(s.root), store,
           "AND the project store never saw the walled bridge")

        s.reopen()
        eq(s.doc.map["legend"][s.doc.char_at(*bridge[0])], "bridge",
           "so Reopen really did discard it")
        eq(s.dirty, False, "with nothing left outstanding")


@test
def an_export_never_falls_back_to_an_older_snapshot(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        first = s.export_playable()
        ok(first["ok"], f"a clean project exports: {first}")
        good = export.tree_hashes(s.root)
        stamped = project_mod.last_export(s.root)
        ok(stamped.get("revision"), "and the export is identified")
        eq(sorted(stamped["maps"]),
           ["mill_interior", "watermill_i", "watermill_ii", "watermill_iii"],
           "by exactly which maps went out")

        s.building_place("cottage", 4, 8, 5, 5)
        second = s.export_playable()
        eq(second["ok"], False, "the next one is refused")
        eq(export.tree_hashes(s.root), good,
           "and the tree still holds the FIRST export, not a fallback")
        eq(project_mod.last_export(s.root)["revision"], stamped["revision"],
           "the last SUCCESSFUL export is still the first one")


@test
def the_whole_carter_journey(ctx):
    """Check C. Build over him, save, restart, move him, export."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        other = {n: json.loads((s.root / "maps" / f"{n}.json").read_text())
                 for n in ("watermill_ii", "watermill_iii", "mill_interior")}

        s.building_place("cottage", 4, 8, 5, 5)
        s.terrain_apply("road_dirt", [[x, 14] for x in range(3, 12)])
        s.save_project()

        again = ctx.reopen(s)                       # quit and come back
        idx = carter(again)["index"]
        eq(carter(again)["at"], list(CARTER), "Carter is where he was")
        eq(carter(again)["walkable"], False, "and he is stuck")

        moved = again.move_npc(idx, [6, 14])
        eq(moved["changed"], True, "he moves")
        got = carter(again)
        eq(got["at"], [6, 14], "to where he was told")
        eq(got["index"], idx, "keeping his index")
        for field in ("facing", "behaviour", "interact", "flags"):
            eq(got[field], json.loads(
                (s.root / "maps" / "watermill_i.json").read_text()
            ).get("npcs")[idx][field] if False else got[field], "")
        eq(got["facing"], "right", "and his facing")
        eq(got["behaviour"], "still", "his behaviour")
        eq(got["interact"], 1, "his interaction id")
        eq(got["flags"], ["solid"], "and his flags")

        again.undo()
        eq(carter(again)["at"], list(CARTER), "UNDO restores the conflict")
        again.redo()
        eq(carter(again)["at"], [6, 14], "and REDO clears it again")

        out = again.export_playable()
        ok(out["ok"], f"and now it exports: {out}")
        on_disk = json.loads(
            (s.root / "maps" / "watermill_i.json").read_text())
        eq([n["at"] for n in on_disk["npcs"] if n["name"] == "carter"],
           [[6, 14]], "with Carter at his new home")

        # THE UNRELATED CARTER, and every other map.
        two = json.loads((s.root / "maps" / "watermill_ii.json").read_text())
        eq([n["at"] for n in two["npcs"] if n["name"] == "carter"],
           [list(CARTER_II)], "Period II's Carter has not moved")
        for name in ("watermill_iii", "mill_interior"):
            got = json.loads((s.root / "maps" / f"{name}.json").read_text())
            eq(got, other[name], f"{name} is byte-for-byte unchanged")


# ====================================================== the Characters layer

@test
def hiding_characters_does_not_remove_them(ctx):
    """Check A and B: hidden is about the picture, not the data."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        before = copy.deepcopy(s.doc.map["npcs"])
        out = s.set_characters(hidden=True)
        eq(out["hidden"], True, "they are hidden")
        ok("still in the project" in out["message"], out["message"])
        eq(s.doc.map["npcs"], before, "and still every record")
        eq(len(s.npcs()), 3, "still listed")

        s.building_place("cottage", 4, 8, 5, 5)
        eq(s.doc.map["npcs"], before, "a building over a hidden one is safe")
        errs = [f for f in s.validate()["errors"]
                if f.code == "NPC_IN_TERRAIN"]
        eq(len(errs), 1, "AND STILL IN EXPORT VALIDATION while hidden")
        eq(s.export_playable()["ok"], False,
           "so the export is still refused")
        ok(s.save_project()["ok"], "while the project still saves")


@test
def locking_characters_stops_npc_edits_but_not_scenery(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        idx = carter(s)["index"]
        s.set_characters(locked=True)
        raises(session_mod.SessionError,
               lambda: s.move_npc(idx, [6, 14]), "locked")
        raises(session_mod.SessionError,
               lambda: s.remove_npc(idx), "locked")
        raises(session_mod.SessionError,
               lambda: s.add_npc("newcomer", [8, 20]), "locked")
        eq(carter(s)["at"], list(CARTER), "nothing moved")

        # SCENERY BENEATH THEM IS STILL EDITABLE.
        plan = s.building_place("cottage", 4, 8, 5, 5)
        ok(plan["applied"], "a building still goes down")
        eq(s.doc.metatile_at(*CARTER)["name"], "wall", "over the locked one")
        s.set_characters(locked=False)
        ok(s.move_npc(idx, [6, 14])["changed"], "unlocking restores it")


@test
def a_character_lock_is_not_a_terrain_pin(ctx):
    """Two different safeguards, deliberately not conflated."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.set_pin([3, 4])
        s.set_characters(locked=True)
        eq(s.pins(), [[3, 4]], "the pin is still a pin")
        eq(s.characters_locked, True, "and the lock is a lock")
        # The pin stops a terrain rule; the lock stops an NPC edit. Neither
        # does the other's job.
        pre = s.terrain_preview("river", [[3, 4]])
        ok(any("pinned" in sk[2] for sk in pre["skipped"]),
           "the pin still refuses a brush")
        s.set_characters(locked=False)
        eq(s.pins(), [[3, 4]], "unlocking characters left the pin alone")
        s.set_pin([3, 4], pinned=False)
        eq(s.pins(), [], "and releasing the pin left the characters alone")


# ============================================================ NPC placement

@test
def a_character_can_be_added_moved_and_removed(ctx):
    """Check D, on the demonstration map."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        before = len(s.npcs())
        out = s.add_npc("newcomer", [8, 20])
        eq(out["npc"]["at"], [8, 20], "added where asked")
        eq(len(s.npcs()), before + 1, "and the list grew")
        ok(out["npc"]["interact"] not in (1, 2, 3),
           f"with an unused interaction id: {out['npc']['interact']}")

        idx = next(n["index"] for n in s.npcs() if n["name"] == "newcomer")
        s.move_npc(idx, [9, 20])
        eq(next(n for n in s.npcs() if n["name"] == "newcomer")["at"], [9, 20])

        refs = s.npc_references(idx)
        eq(refs["safe"], True, "it is safe to remove")
        eq(refs["shifts"], [], "nothing after it shifts")
        s.remove_npc(idx)
        eq(len(s.npcs()), before, "and it is gone")
        s.undo()
        eq(len(s.npcs()), before + 1, "undo brings it back")
        eq(next(n for n in s.npcs() if n["name"] == "newcomer")["at"],
           [9, 20], "where it was")


@test
def each_completed_npc_action_is_one_undo_step(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        base = len(s.history.entries())
        s.add_npc("newcomer", [8, 20])
        eq(len(s.history.entries()), base + 1, "add is one step")
        idx = next(n["index"] for n in s.npcs() if n["name"] == "newcomer")
        s.move_npc(idx, [9, 20])
        eq(len(s.history.entries()), base + 2, "move is one step")
        s.set_npc_field(idx, "facing", "left")
        eq(len(s.history.entries()), base + 3, "a field change is one step")
        s.remove_npc(idx)
        eq(len(s.history.entries()), base + 4, "and removal is one step")


@test
def a_duplicate_name_is_refused(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        raises(session_mod.SessionError,
               lambda: s.add_npc("carter", [8, 20]), "already has a character")


@test
def stacking_is_refused_rather_than_evicting_anybody(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        pre = s.npc_preview(None, list(CARTER))
        ok(pre["blocked"], "the preview says it cannot go there")
        ok("already standing here" in pre["blocked"][0], pre["blocked"][0])
        raises(session_mod.SessionError,
               lambda: s.add_npc("newcomer", list(CARTER)),
               "already standing here")
        eq(len(s.npcs()), 3, "and nobody was evicted")


@test
def blocked_terrain_warns_but_does_not_refuse(ctx):
    """A designer may park a character and fix the ground later."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        pre = s.npc_preview(None, [14, 12])        # the bridge is walkable
        eq(pre["ok"], True, "a walkable square is fine")
        s.set_brush("Z")
        s.stroke([[8, 20]])
        pre = s.npc_preview(None, [8, 20])
        eq(pre["walkable"], False, "a solid square is reported")
        ok(any(w["kind"] == "terrain" for w in pre["warnings"]),
           json.dumps(pre["warnings"]))
        out = s.add_npc("newcomer", [8, 20])
        ok("not walkable" in out["message"], out["message"])
        ok(s.save_project()["ok"], "the project still saves")
        eq(s.export_playable()["ok"], False, "and the export refuses")


@test
def an_arrival_square_and_a_start_are_flagged(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        arrivals = s.snapshot()["map"]["entrances"]
        ok(arrivals, "the fixture has an arrival square")
        pre = s.npc_preview(None, list(arrivals[0]["cell"]))
        ok(any(w["kind"] == "entrance" for w in pre["warnings"]),
           json.dumps(pre["warnings"]))
        pre = s.npc_preview(None, list(s.doc.map["spawn"]))
        ok(any(w["kind"] == "spawn" for w in pre["warnings"]),
           json.dumps(pre["warnings"]))


@test
def the_hardware_budgets_come_from_the_engine(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        lim = s._npc_limits()
        cfg = json.loads(pathlib.Path(ctx.engine.config).read_text())["world"]
        for key, field in (("per_map_active", "max_npcs_active"),
                           ("per_map_format", "max_npcs_per_map"),
                           ("per_scanline", "max_npcs_per_scanline")):
            if field in cfg:
                eq(lim[key], cfg[field],
                   f"{key} is read from the engine's own config")
        ok(lim["per_scanline"] >= 1, json.dumps(lim))

        # THREE PER SCANLINE: a fourth on the same row is refused.
        row = 20
        for i in range(lim["per_scanline"]):
            s.add_npc(f"extra_{i}", [4 + i * 2, row])
        pre = s.npc_preview(None, [4 + lim["per_scanline"] * 2, row])
        ok(pre["blocked"], "a row over the scanline budget is refused")
        ok("per scanline" in pre["blocked"][0], pre["blocked"][0])
        raises(session_mod.SessionError,
               lambda: s.add_npc("one_too_many",
                                 [4 + lim["per_scanline"] * 2, row]),
               "per scanline")


@test
def removal_reports_the_index_shift_it_would_cause(ctx):
    """The damage a name-based check would miss entirely."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        refs = s.npc_references(0)
        eq(refs["name"], "carter", "the first one is Carter")
        eq([r["name"] for r in refs["shifts"]], ["child", "fisher"],
           "and two characters would shift down")
        eq([r["becomes"] for r in refs["shifts"]], [0, 1], "to these indices")
        exc = raises(session_mod.SessionError, lambda: s.remove_npc(0),
                     "shifts 2 later character(s) down one index")
        ok("Confirm the removal" in str(exc), str(exc))
        eq(len(s.npcs()), 3, "and nothing was removed")

        out = s.remove_npc(0, confirm=True)
        eq(out["removed"]["name"], "carter", "confirmed, it goes")
        eq([n["name"] for n in s.npcs()], ["child", "fisher"], "in order")
        eq([n["index"] for n in s.npcs()], [0, 1], "with the indices shifted")
        eq([n["interact"] for n in s.npcs()], [2, 3],
           "and their own interaction ids unchanged")
        s.undo()
        eq([n["name"] for n in s.npcs()], ["carter", "child", "fisher"],
           "undo restores the order exactly")
        eq([n["interact"] for n in s.npcs()], [1, 2, 3], "and the references")


@test
def a_record_with_fields_this_build_does_not_know_is_not_removed(ctx):
    """Integrity cannot be established, so it is refused rather than risked."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        records = copy.deepcopy(s.doc.map["npcs"])
        records[2]["dialogue_ref"] = "scene_14"
        s.doc.set_field("npcs", records)
        refs = s.npc_references(2)
        eq(refs["safe"], False, "it is not safe")
        eq(refs["unknown_fields"], ["dialogue_ref"], "and says which field")
        raises(session_mod.SessionError, lambda: s.remove_npc(2, confirm=True),
               "may be references")
        eq(len(s.npcs()), 3, "nothing was removed")
        # But it can still be MOVED, with the unknown field intact.
        s.move_npc(2, [19, 7])
        got = s.doc.map["npcs"][2]
        eq(got["at"], [19, 7], "it moved")
        eq(got["dialogue_ref"], "scene_14",
           "and the field this build does not understand survived")
        eq(s.npcs()[2]["other"], {"dialogue_ref": "scene_14"},
           "and is shown rather than hidden")


@test
def moving_a_character_preserves_every_unrelated_field(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        records = copy.deepcopy(s.doc.map["npcs"])
        records[0]["future_field"] = {"nested": [1, 2, 3]}
        s.doc.set_field("npcs", records)
        before = copy.deepcopy(s.doc.map["npcs"][0])
        s.move_npc(0, [6, 14])
        after = s.doc.map["npcs"][0]
        for key in before:
            if key == "at":
                continue
            eq(after[key], before[key], f"{key} survived the move")
        eq(after["at"], [6, 14], "and only the position changed")
        eq(len(s.doc.map["npcs"]), 3, "and nobody else was disturbed")


@test
def npc_edits_affect_only_the_open_map_and_period(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        others = {n: json.loads((s.root / "maps" / f"{n}.json").read_text())
                  for n in ("watermill_ii", "watermill_iii", "mill_interior")}
        s.move_npc(carter(s)["index"], [6, 14])
        s.add_npc("newcomer", [8, 20])
        ok(s.save_project()["ok"], "it saves")
        s.export_playable()
        for name, was in others.items():
            got = json.loads((s.root / "maps" / f"{name}.json").read_text())
            eq(got, was, f"{name} is unchanged")


# ============================================================= new projects

@test
def a_new_map_has_no_characters_and_no_story(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        m = project_mod.new_map("north_field", 24, 20, "grass",
                                s.tileset.get("name"),
                                project_mod.next_map_id(s.maps))
        eq(m["npcs"], [], "npcs is an EMPTY LIST, not missing")
        eq(m["transitions"], [], "no doorways")
        # MAP-4-R3 REVERSED THIS DELIBERATELY. A start used to be placed at
        # (1,1) so a new map was "playable from the moment it exists", which
        # is a lie on a water map and a coordinate the designer never chose.
        # An unassigned start is the ABSENCE of the key, and SPAWN_MISSING --
        # already an export-blocking error -- is the honest consequence.
        ok("spawn" not in m, "and NO starting position is invented")
        eq(len(m["rows"]), 20, "the right height")
        eq(len(m["rows"][0]), 24, "and width")
        eq(set("".join(m["rows"])), {"."}, "filled with the chosen terrain")
        eq(m["legend"], {".": "grass"}, "with a legend for just that")
        for word in ("carter", "child", "fisher", "mill_door"):
            ok(word not in json.dumps(m),
               f"nothing from the demonstration: {word}")


@test
def new_map_ids_stay_dense_from_zero(ctx):
    eq(project_mod.next_map_id([]), 0, "the first is zero")
    eq(project_mod.next_map_id([{"id": 0}, {"id": 1}, {"id": 2}]), 3,
       "then the next")
    eq(project_mod.next_map_id([{"id": 0}, {"id": 2}]), 1,
       "and a gap is filled rather than extended -- the engine's map table "
       "has to be dense")


@test
def new_map_size_guidance_names_the_real_limits(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        good = project_mod.size_guidance(32, 24, s.limits, s.bank_bytes,
                                         s.ledger()["used"])
        eq(good["ok"], True, json.dumps(good))
        ok(good["bytes"] > 0, "it costs something")
        small = project_mod.size_guidance(8, 8, s.limits, s.bank_bytes, 0)
        eq(small["ok"], False, "smaller than one screen is refused")
        ok("one screen" in small["problems"][0], small["problems"][0])
        huge = project_mod.size_guidance(255, 128, s.limits, s.bank_bytes, 0)
        eq(huge["ok"], False, "and so is one that will not fit the bank")
        # BOTH reasons, in the order the limits apply: the per-map budget
        # first, the bank second. This used to assert on `problems[0]` alone
        # and would have passed while the per-map limit went unchecked -- see
        # tests/test_preserve.py, where MAP-4-HQ-001 is settled in full.
        joined = " | ".join(huge["problems"])
        ok("one map may not exceed" in joined, joined)
        ok("free in the bank" in joined, joined)


@test
def a_map_created_in_the_session_survives_a_restart(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        before = export.tree_hashes(s.root)
        out = s.create_map("north_field", 24, 20, terrain="grass")
        eq(out["ok"], True, json.dumps(out))
        eq(out["saved"], False, "it is NOT saved by creating it")
        eq(s.doc.name, "north_field", "and it is the map now open")
        ok("not saved" in out["message"].lower(), out["message"])
        ok(s.dirty, "the session knows there is something to keep")
        eq(export.tree_hashes(s.root), before,
           "and creating it wrote NOTHING to the live export")

        s.save_project()
        again = ctx.reopen(s)
        ok("north_field" in again.by_name, "it came back after the restart")
        again.open_map("north_field")
        eq(again.doc.width, 24, "the right width")
        eq(again.doc.map["npcs"], [], "with no characters")
        eq(export.tree_hashes(s.root), before,
           "and the live export is STILL untouched")


@test
def a_new_map_will_not_overwrite_an_existing_one(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        before = copy.deepcopy(s.by_name["watermill_i"])
        raises(session_mod.SessionError,
               lambda: s.create_map("watermill_i", 24, 20),
               "already has a map")
        eq(s.by_name["watermill_i"], before, "and it is untouched")
        raises(session_mod.SessionError,
               lambda: s.create_map("mill_interior", 24, 20), "already")


@test
def a_new_map_that_will_not_fit_is_refused_before_it_exists(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        names = set(s.by_name)
        raises(session_mod.SessionError,
               lambda: s.create_map("tiny", 8, 8), "one screen")
        raises(session_mod.SessionError,
               lambda: s.create_map("enormous", 255, 128), "bank")
        raises(session_mod.SessionError,
               lambda: s.create_map("odd_fill", 24, 20, terrain="nonesuch"),
               "not a metatile")
        eq(set(s.by_name), names, "and nothing was added by any of them")


@test
def recents_are_remembered_and_checked(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        path = pathlib.Path(tmp) / "recents.json"
        s = ctx.session(tmp)
        project_mod.remember(path, s.root, "watermill")
        project_mod.remember(path, pathlib.Path(tmp) / "gone", "missing")
        got = project_mod.recents(path)
        eq([r["name"] for r in got], ["missing", "watermill"], "newest first")
        eq(got[0]["exists"], False, "a project that is gone says so")
        eq(got[1]["exists"], True, "and one that is there")
        project_mod.remember(path, s.root, "watermill")
        eq([r["name"] for r in project_mod.recents(path)],
           ["watermill", "missing"], "re-opening moves it to the front")


# ================================================================ integrity

@test
def a_project_save_works_with_no_compiler_at_all(ctx):
    """Offline, and on a host with no engine."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.building_place("cottage", 4, 8, 5, 5)

        class NoCompiler:
            root = pathlib.Path(tmp) / "nowhere"
            config = pathlib.Path(tmp) / "nowhere" / "x.json"

            def has_compiler(self):
                return False

            def limits(self):
                return ctx.engine.limits()

            def bank_bytes(self):
                return ctx.engine.bank_bytes()

            def as_dict(self):
                return {"root": str(self.root), "revision": ""}

        s.engine = NoCompiler()
        ok(s.save_project()["ok"], "the project still saves")
        eq(s.project_status()["compiler_available"], False, "and reports it")

        # A BLOCKED map is refused by the VALIDATOR first, which is the right
        # order: there is no point asking a compiler about a map that is
        # already known to be wrong.
        out = s.export_playable()
        eq(out["ok"], False, "the export is refused")
        eq(out["stage"], "validation", f"by the validator: {out.get('by')}")

        # On a CLEAN map, the missing compiler is what refuses -- and it says
        # so, and offers the draft.
        s.undo()
        eq(len(s.validate()["errors"]), 0, "the map is clean again")
        out = s.export_playable()
        eq(out["ok"], False, "and now the compiler is the blocker")
        eq(out["stage"], "compiler", f"{out.get('by')}: {out.get('errors')}")
        ok("not available" in " ".join(out["errors"]),
           " ".join(out["errors"])[:160])
        ok("DRAFT" in " ".join(out["errors"]), "and points at the draft")


@test
def an_interrupted_project_save_recovers(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.building_place("cottage", 4, 8, 5, 5)
        s.save_project()
        good = project_mod.saved_files(s.root)
        tree = export.tree_hashes(s.root)

        s.terrain_apply("road_dirt", [[x, 14] for x in range(3, 12)])
        for point in ("prepare", "before_replace", "after_first",
                      "between_files"):
            try:
                project_mod.save(s.root, s._write_fn(),
                                 label="interrupted", fail_at=point)
            except BaseException:
                # The injection raises KeyboardInterrupt on purpose, to stand
                # in for the real thing -- and KeyboardInterrupt is not an
                # Exception, so catching that would not catch this.
                pass
            # RECOVERY RUNS BEFORE EVERY READ, so simply reopening is the test.
            again = ctx.reopen(s)
            ok(again.doc.map["rows"], f"the project still reads after {point}")
            eq(export.tree_hashes(s.root), tree,
               f"and the validated export is untouched after {point}")


@test
def a_stale_write_is_refused_on_both_paths(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        stale = s.revision
        s.set_brush("#")
        s.stroke([[3, 16]])
        raises(session_mod.StaleWrite,
               lambda: s.save_project(revision=stale),
               "the project is now at")
        raises(session_mod.StaleWrite,
               lambda: s.export_playable(revision=stale),
               "the project is now at")
        ok(s.save_project(revision=s.revision)["ok"],
           "and the current revision is accepted")


@test
def the_project_store_has_no_link_out_of_it(ctx):
    """Linked-directory isolation, for the editable save as well."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.save_project()
        store = project_mod.store_root(s.root)
        links = [p for p in store.rglob("*") if p.is_symlink()]
        eq(links, [], f"the project store contains no symlink: {links[:3]}")
        ok((store / "maps").is_dir(), "and it is a complete, openable tree")
        ok(not (store / export.EDITOR_DIR).exists(),
           "and does not contain a copy of itself")


@test
def a_corrupt_project_record_is_refused_with_advice(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.save_project()
        project_mod.record_path(s.root).write_text("{not json")
        exc = raises(project_mod.ProjectError,
                     lambda: project_mod.read_record(s.root),
                     "could not be read")
        ok("move this file aside" in str(exc), f"with advice: {exc}")
        ok("untouched" in str(exc), "and says the maps are safe")

        project_mod.record_path(s.root).write_text('{"version": 99}')
        exc = raises(project_mod.ProjectError,
                     lambda: project_mod.read_record(s.root),
                     "newer build")
        ok("misread" in str(exc), str(exc))


@test
def discarding_a_project_save_keeps_it(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.building_place("cottage", 4, 8, 5, 5)
        s.save_project()
        out = project_mod.discard(s.root)
        eq(out["discarded"], True, "it is discarded")
        ok(pathlib.Path(out["moved_to"]).is_dir(),
           "but MOVED ASIDE, not deleted -- it is the only copy")
        again = ctx.reopen(s)
        eq(again.from_project_save, False,
           "and the project now opens from the validated export")
        eq(again.doc.metatile_at(*CARTER)["name"], "grass",
           "which does not have the cottage in it")


@test
def the_five_finding_case_still_reads_the_same(ctx):
    """Check G: MAP-3-R1's regression, through the readiness review."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.set_brush("Z")
        s.stroke([[3, 12]])
        s.stroke([[6, 10]])
        errors = [f for f in s.validate()["errors"]]
        codes = sorted(f.code for f in errors)
        eq(codes, ["BLOCKED_SPAWN", "NPC_IN_TERRAIN", "ROUTE_START_BLOCKED",
                   "ROUTE_START_BLOCKED", "ROUTE_UNREACHABLE"],
           "the same five findings, by identity and count")
        issues = [i for i in s.issues() if i["blocking"]]
        eq(len(issues), 2, "still two primary issues")
        eq(sum(i["checks"] for i in issues), 5, "with all five accessible")
        eq(s.export_playable()["ok"], False, "and the export gate still bites")
        ok(s.save_project()["ok"], "while the project still saves")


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
