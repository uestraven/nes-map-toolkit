#!/usr/bin/env python3
"""MAP-5-R1: the playtest snapshot, start options, preview audio and isolation.

    python3 tests/test_map5r1.py --engine build/engine-m2f6

WHAT THIS SUITE COVERS, AND WHAT IT CANNOT. The simulator itself is a browser
program -- movement, collision, the camera, the keyboard and the drawing are
qualified in `tools/studio_checks.py` groups V and W, through a real browser
with real keystrokes, because nothing else can qualify them honestly. What is
testable without a browser is everything the browser ASKS FOR: the snapshot it
plays, the start options it offers, the audio metadata it stores, the one media
route that serves a preview track, and the promise that none of it writes
anything. That is what is here.

THE LINE THIS SUITE DEFENDS. A playtest reads. Every route it uses is a reader;
the only writer in the whole feature is `set_music`, which stores a path as
editor metadata and is an ordinary authored edit like any other. A test that
found the snapshot saving, exporting or touching a resource tree would be
reporting the feature's one unforgivable defect.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from nesmap import (compiler, export, project as project_mod,         # noqa
                    session as session_mod)
from nesmap.studio import server as server_mod                        # noqa
from test_toolkit import eq, ok, raises                               # noqa

TESTS = []
ROOT = pathlib.Path(__file__).resolve().parent.parent
RULES = ROOT / "rules" / "watermill-starter.json"
PRESETS = ROOT / "rules" / "watermill-buildings.json"

sys.path.insert(0, str(ROOT / "tools"))
import make_test_sound                                                # noqa


def test(fn):
    TESTS.append(fn)
    return fn


class Ctx:
    def __init__(self, engine_path):
        self.engine_path = engine_path
        self.engine = compiler.EngineRef.discover(engine_path)

    def session(self, tmp, name="project"):
        out = pathlib.Path(tmp) / name
        export.materialize(ROOT / "fixtures" / "watermill-art", out)
        s = session_mod.Session(out, self.engine,
                                draft_root=pathlib.Path(tmp) / "drafts")
        s.load_rules(RULES)
        s.load_presets(PRESETS)
        return s

    def studio(self, tmp, name="launch"):
        out = pathlib.Path(tmp) / name
        export.materialize(ROOT / "fixtures" / "watermill-art", out)
        srv, st, _url = server_mod.build(out, self.engine_path,
                                        draft_root=pathlib.Path(tmp) / "d")
        srv.server_close()
        st.session.load_rules(RULES)
        st.session.load_presets(PRESETS)
        return st


# ===================================================== the snapshot it plays

@test
def the_snapshot_is_one_consistent_read_of_every_live_map(ctx):
    """Section 7: a consistent snapshot of every relevant map.

    Not the open one. A door leads somewhere, and a simulator that had only
    the open map would have to go back to the service mid-walk -- by which
    time the project may have moved.
    """
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        snap = s.playtest_snapshot()
        eq(sorted(snap["maps"]), ["mill_interior", "watermill_i",
                                  "watermill_ii", "watermill_iii"],
           "every map in the project, not just the open one")
        eq(snap["open_map"], "watermill_i")
        for name, m in snap["maps"].items():
            ok(m["rows"], f"{name} carries its rows")
            eq(len(m["rows"]), m["height"], f"{name} has every row")
            eq(len(m["rows"][0]), m["width"], f"{name} has every column")
            ok("legend" in m, f"{name} carries its legend")
        ok(snap["metatiles"], "and the collision table the walk needs")
        for name, mt in snap["metatiles"].items():
            ok("walkable" in mt and "collision" in mt,
               f"{name} says whether it can be walked on")


@test
def the_snapshot_reads_unsaved_work(ctx):
    """Section 1: the live project, including what has not been saved.

    This is the whole feature. A preview of the file on disk would answer a
    question nobody asked.
    """
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        before = s.playtest_snapshot()["maps"]["watermill_i"]["rows"][12]
        blocking = {mt["name"] for mt in s.tileset["metatiles"]
                    if mt.get("collision") not in (None, "open")}
        ch, solid = next((c, n) for c, n in s.doc.map["legend"].items()
                         if n in blocking)
        s.set_brush(ch)
        s.stroke([[4, 12], [4, 12]])
        snap = s.playtest_snapshot()
        after = snap["maps"]["watermill_i"]
        ok(after["rows"][12] != before, "the unsaved edit is in the snapshot")
        eq(after["unsaved"], True, "and the map is marked unsaved")
        ch = after["rows"][12][4]
        eq(after["legend"][ch], solid,
           "the square the designer just painted reads back as solid")
        eq(snap["metatiles"][solid]["walkable"], False,
           "and the collision table agrees, so the player cannot cross it")


@test
def the_snapshot_carries_every_authored_npc_field(ctx):
    """Section 5: still, animated and pacing characters, reproduced from the
    fields as they are now -- so every field has to be in the snapshot."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        npcs = s.playtest_snapshot()["maps"]["watermill_i"]["npcs"]
        ok(npcs, "the fixture has characters")
        for n in npcs:
            for field in ("at", "facing", "behaviour", "flags", "interact"):
                ok(field in n, f"a character carries its {field}")
        carter = next(n for n in npcs if n["name"] == "carter")
        eq("solid" in carter["flags"], True,
           "and solidity is carried, because it is collision")
        # An appearance, once assigned, has to reach the simulator or it
        # cannot draw the character the designer chose.
        idx = next(n["index"] for n in s.npcs() if n["name"] == "carter")
        s.set_npc_field(idx, "appearance", "player")
        again = s.playtest_snapshot()["maps"]["watermill_i"]["npcs"]
        eq(next(n for n in again if n["name"] == "carter")["appearance"],
           "player", "an assigned appearance reaches the simulator")


@test
def editor_visibility_and_locks_are_not_in_the_snapshot_at_all(ctx):
    """Section 5: hiding a layer in the editor must never remove collision.

    The strongest way to keep that promise is for the simulator to have no way
    to know: the snapshot does not carry visibility or locks.
    """
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        blob = json.dumps(s.playtest_snapshot())
        for word in ("\"hidden\"", "\"locked\"", "\"visible\""):
            ok(word not in blob,
               f"the snapshot does not carry {word} for the walk to consult")


@test
def the_snapshot_says_where_it_differs_from_the_engine(ctx):
    """Section 8: report where the simulation differs from engine behaviour.

    Written down in the payload, not in a document nobody opens, so the page
    can show it next to the thing it qualifies.
    """
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        snap = s.playtest_snapshot()
        eq(snap["preview"], True)
        ok(snap["preview_note"], "and it says so in words")
        diffs = snap["differences"]
        ok(len(diffs) >= 5, f"the differences are enumerated: {len(diffs)}")
        joined = " ".join(d.lower() for d in diffs)
        for topic in ("budget", "dialogue", "marker", "music"):
            ok(topic in joined, f"including {topic}")


@test
def nothing_about_a_snapshot_writes_anything(ctx):
    """Section 7: no playtest may save, export, or touch a resource.

    Hashed before and after, which is the only form of this test worth having.
    """
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        before = export.tree_hashes(s.root)
        for _ in range(3):
            s.playtest_snapshot()
            s.playtest_starts()
            s.playtest_starts([5, 5])
        eq(export.tree_hashes(s.root), before,
           "reading a snapshot three times changed nothing on disk")
        eq(s.doc.dirty, False, "and did not mark the map dirty")


# ======================================================= where a run starts

@test
def every_start_option_says_whether_it_is_available_and_why(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        starts = s.playtest_starts()
        kinds = {o["kind"]: o for o in starts["options"]}
        ok("spawn" in kinds, "the authored start is offered")
        ok("any" in kinds, "and a walkable square, for a map without one")
        for o in starts["options"]:
            ok("available" in o and "label" in o and "why" in o,
               "every option carries its own verdict and reason")
        eq(kinds["spawn"]["cell"], s.doc.map["spawn"],
           "the authored start is the authored start")


@test
def a_map_with_no_starting_position_can_still_be_walked(ctx):
    """Section 2: for an absent start, offer a walkable square -- WITHOUT
    assigning one. A playtest that quietly authored a spawn would make a
    diagnostic into an edit."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        out = s.create_map("Nowhere Yet", 16, 15, terrain="floor",
                           kind="interior")
        s.open_map(out["name"])
        eq(s.doc.map.get("spawn"), None, "the new map has no start")
        starts = s.playtest_starts()
        spawn = next(o for o in starts["options"] if o["kind"] == "spawn")
        eq(spawn["available"], False, "so that option is refused")
        ok(spawn["why"], f"with a reason: {spawn['why']!r}")
        any_sq = next(o for o in starts["options"] if o["kind"] == "any")
        eq(any_sq["available"], True, "and a walkable square is offered")
        ok("assign" in starts["note"] or "not" in starts["note"].lower(),
           f"and the note promises nothing is assigned: {starts['note']!r}")
        eq(s.doc.map.get("spawn"), None,
           "ASKING DID NOT ASSIGN A STARTING POSITION")


@test
def a_map_with_nowhere_to_stand_says_so_rather_than_failing(ctx):
    """Section 2: explain when no walkable square exists."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        solid = next(mt["name"] for mt in s.tileset["metatiles"]
                     if mt.get("collision") not in (None, "open"))
        out = s.create_map("Solid Rock", 16, 15, terrain=solid,
                           kind="interior")
        s.open_map(out["name"])
        starts = s.playtest_starts()
        eq([o for o in starts["options"] if o["available"]], [],
           "nothing is offered, because nothing is walkable")
        for o in starts["options"]:
            ok(o["why"], f"and each refusal has a reason: {o['why']!r}")
        eq(starts["any_available"], False)


@test
def a_blocked_or_absent_destination_is_offered_with_its_reason(ctx):
    """Section 2: a chosen connected map. A broken door is not a reason to
    refuse to explore the map you are on."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        starts = s.playtest_starts()
        conn = starts["connected"]
        ok(conn, "the mill door is offered as somewhere to start")
        for c in conn:
            ok("exists" in c and "enter" in c and "label" in c,
               "with its arrival square and whether the map is there")
        eq(all(c["exists"] for c in conn), True,
           "and the fixture's own door points somewhere real")


@test
def a_picked_square_is_judged_but_never_authored(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        spawn_before = list(s.doc.map["spawn"])
        good = next(o for o in s.playtest_starts([6, 12])["options"]
                    if o["kind"] == "picked")
        eq(good["cell"], [6, 12])
        solid_cell = None
        for y, row in enumerate(s.doc.map["rows"]):
            for x, ch in enumerate(row):
                mt = s.doc.metatile_at(x, y)
                if mt and mt.get("collision") not in (None, "open"):
                    solid_cell = [x, y]
                    break
            if solid_cell:
                break
        bad = next(o for o in s.playtest_starts(solid_cell)["options"]
                   if o["kind"] == "picked")
        eq(bad["available"], False, "a wall is refused as a start")
        ok(bad["why"], f"with a reason: {bad['why']!r}")
        eq(s.doc.map["spawn"], spawn_before,
           "AND NEITHER QUESTION MOVED THE AUTHORED START")


# ============================================================ preview audio

@test
def preview_music_is_editor_metadata_and_says_it_is(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        out = s.set_music("audio/village.wav")
        eq(out["ok"], True)
        eq(out["playable_in_rom"], False)
        ok("not compiled" in out["message"], out["message"])
        rec = s.live("watermill_i")
        meta = rec.get("$editor") or {}
        eq(meta.get("music"), "audio/village.wav",
           "it is stored under $editor, where the compiler never looks")
        note = json.dumps(meta)
        ok("compiler" in note.lower() or "rom" in note.lower(),
           f"beside a note saying what it is not: {note[:200]}")


@test
def preview_music_survives_a_save_and_a_reopen(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        s.set_music("audio/village.wav")
        s.save_project()
        again = session_mod.Session(s.root, ctx.engine,
                                    draft_root=pathlib.Path(tmp) / "drafts2")
        again.open_map("watermill_i")
        eq((again.live("watermill_i").get("$editor") or {}).get("music"),
           "audio/village.wav", "the assignment came back")
        eq(again.playtest_snapshot()["maps"]["watermill_i"]["music"],
           "audio/village.wav", "and the simulator still sees it")


@test
def preview_music_never_reaches_the_export(ctx):
    """Section 3: do not imply that preview audio ships in a ROM. The strongest
    form of that promise is that the exported record does not contain it."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        s.set_music("audio/village.wav")
        done = s.export_playable()
        eq(done.get("ok"), True, json.dumps(done.get("errors")))
        staged = json.loads(
            (s.root / "maps" / "watermill_i.json").read_text())
        blob = json.dumps(staged)
        ok("village.wav" not in blob.replace("$editor", "")
           or "music" not in json.dumps(
               {k: v for k, v in staged.items() if k != "$editor"}),
           "no music field reaches anything the compiler reads")
        eq("music" in {k for k in staged if not k.startswith("$")}, False,
           "the record the compiler reads has no music in it")


@test
def a_music_path_outside_the_project_is_refused(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        st = ctx.studio(tmp)
        st.session.open_map("watermill_i")
        for bad in ("../secrets.wav", "/etc/passwd", "audio/../../x.wav",
                    "http://example.com/a.wav", "audio/song.exe",
                    "audio/\u00e9.wav", 42, {"path": "a.wav"}):
            raises(Exception,
                   lambda v=bad: st.handle("set_music", {"path": v}))
        eq((st.session.live("watermill_i").get("$editor") or {}).get("music"),
           None, "and none of them were stored")


@test
def the_media_route_serves_audio_from_the_project_and_nothing_else(ctx):
    """The only new reader in the service. It is checked by shape, because a
    handler test here is worth more than a comment about the handler."""
    import re as _re
    src = (ROOT / "nesmap" / "studio" / "server.py").read_text()
    body = src[src.index("def _media"):src.index("def _static")]
    for promise in ("relative_to(root)", "MEDIA_TYPES", "\"..\" in rel",
                    "resolve()"):
        ok(promise in body, f"the media route checks {promise}")
    eq(sorted(_re.findall(r"\"(\.\w+)\": \"audio", src)),
       [".mp3", ".ogg", ".wav"], "and serves three audio extensions, no more")
    ok("_send(200" in body and "read_bytes()" in body,
       "it reads a file and sends it, and does nothing else")


@test
def the_toolkit_can_make_its_own_test_sound(ctx):
    """Section 3: provide a rights-cleared local test sound. Synthesised, so
    there is no licence question and no third-party material at all."""
    with tempfile.TemporaryDirectory() as tmp:
        out = make_test_sound.write_wav(
            pathlib.Path(tmp) / "audio" / "preview-loop.wav")
        data = out.read_bytes()
        eq(data[:4], b"RIFF")
        eq(data[8:12], b"WAVE")
        ok(len(data) > 10000, f"and it has a waveform in it: {len(data)} bytes")
        import wave
        with wave.open(str(out)) as w:
            eq(w.getnchannels(), 1)
            eq(w.getsampwidth(), 2)
            ok(w.getnframes() > 1000, "with frames to play")
        src = (ROOT / "tools" / "make_test_sound.py").read_text()
        ok("no third-party" in src and "SYNTHESISES" in src,
           "and the tool says where it came from")


# ======================================================= the simulator's own
#                                                         promises, in its code

@test
def the_simulator_reads_collision_and_not_editor_state(ctx):
    """Section 5, stated as a property of the source: the only inputs to the
    collision decision are metatile collision and the authored solid flag."""
    src = (ROOT / "nesmap" / "studio" / "static" / "playtest.js").read_text()
    body = src[src.index("function blockedReason"):
               src.index("function nameOfMetatile")]
    import re as _re
    for word in ("hidden", "locked", "visible", "layer"):
        ok(not _re.search(rf"\b{word}\b", body),
           f"the collision rule does not consult {word!r}")
    ok("mt.walkable" in body, "it reads metatile collision")
    ok("solid" in body, "and the authored solid flag")


@test
def the_simulator_implements_the_engines_arrival_rule_not_its_comment(ctx):
    """MAP-5-R1 found that the engine's own comment block above `trans_check`
    describes a `trans_armed` flag the code does not have. The code suppresses
    the ARRIVAL SQUARE ONLY. This test pins the simulator to the code.
    """
    src = (ROOT / "nesmap" / "studio" / "static" / "playtest.js").read_text()
    ok("RUN.suppress" in src, "the simulator tracks a suppressed square")
    ok("armed" not in src.replace("suppress", ""),
       "and does not carry the stale flag")
    engine = (ctx.engine.root / "src" / "world" / "player.s")
    if engine.is_file():
        code = engine.read_text()
        ok("trans_sup_valid" in code,
           "the engine really does use arrival suppression")
        ok("sta trans_sup_x" in code,
           "and sets it from the arrival metatile")
    trace = (ROOT / "docs" / "MAP5_CAPABILITY_TRACE.md").read_text()
    ok("trans_sup_x/y" in trace or "trans_sup" in trace,
       "and the trace was corrected to say so")
    ok("stale" in trace.lower(),
       "and says the engine's comment is stale, so nobody re-derives it")


@test
def a_frames_distance_is_spent_on_distance_travelled(ctx):
    """Section 4: movement is driven by ELAPSED TIME.

    The first version stopped at the first cell boundary in a frame and threw
    the rest of the frame away, and subtracted the intended hop rather than
    the distance actually moved. Measured with the simulated frame clock, that
    was a 7.8% slow walk at 33ms frames and 1.7% at 8ms; it is 0.000% now.
    `tools/run_map5r1_timing.py` measures it, and this pins the two lines that
    made it true so a tidy-up cannot undo them.
    """
    src = (ROOT / "nesmap" / "studio" / "static" / "playtest.js").read_text()
    body = src[src.index("function step(dt)"):src.index("function arrivedOnCell")]
    ok("remaining -= Math.abs(mx) + Math.abs(my);" in body,
       "the frame's budget is reduced by what actually moved")
    ok("guard++ < 64" in body,
       "and a frame may cross more than one square, under a bound")
    ok("Math.min(remaining, TILE)" in body,
       "one square at a time, so collision cannot be skipped")
    ok("RUN.map !== was || RUN.dialogue" in body,
       "and a crossing or an interruption ends the frame rather than "
       "carrying distance through a door")
    figures = ROOT / "evidence" / "map5r1" / "timing.json"
    if figures.is_file():
        f = json.loads(figures.read_text())
        rate = f["figures"]["movement rate (simulated clock)"]
        for which in ("walk", "run"):
            ok(rate[which]["error_percent"] <= 0.5,
               f"the measured {which} rate is within half a percent of the "
               f"engine's: {rate[which]}")


@test
def a_debug_crossing_is_counted_separately_from_a_real_one(ctx):
    """Section 6: a debug crossing cannot falsely validate a required route."""
    src = (ROOT / "nesmap" / "studio" / "static" / "playtest.js").read_text()
    ok("debugMoves" in src, "debug moves are counted")
    cov = src[src.index("function renderCoverage"):
              src.index("function reachableFromStart")]
    ok("EXCLUDED" in cov or "excluded" in cov,
       "and the traversal figures say they are excluded")
    flood = src[src.index("function flood"):src.index("function describeBlockers")]
    ok("free: false" in flood,
       "the reachability flood always uses ORDINARY collision")


@test
def the_simulator_never_calls_save_or_export(ctx):
    """Section 1 and 7: never invoke Save or Export, and never mutate.

    Read off the source, because this is a promise about what the program does
    not do and no run can prove an absence.
    """
    src = (ROOT / "nesmap" / "studio" / "static" / "playtest.js").read_text()
    import re as _re
    for route in ("save_project", "export_playable", "'save'", "'export'",
                  "stroke", "undo", "redo", "set_spawn"):
        ok(not _re.search(rf"api\(['\"]?{route}", src),
           f"the simulator does not call {route}")
    calls = set()
    for line in src.splitlines():
        if "api(" in line and "function api" not in line:
            for q in ("'", '"'):
                if f"api({q}" in line:
                    calls.add(line.split(f"api({q}")[1].split(q)[0])
    # THE EXACT ROUTE LIST, and the three that are not readers are named here
    # rather than waved at: putting the editor back on the map, mode and brush
    # the designer left it on is the ONLY thing a playtest writes, and it
    # writes it to the editing session, never to a resource.
    eq(sorted(calls), ["brush", "mode", "open_map", "playtest",
                       "playtest_starts"],
       f"the only routes it calls are the two readers and the three that put "
       f"the editor back: {sorted(calls)}")


@test
def leaving_a_playtest_restores_the_editor_and_stops_everything(ctx):
    src = (ROOT / "nesmap" / "studio" / "static" / "playtest.js").read_text()
    body = src[src.index("async function restoreEditor"):
               src.index("function openUI")]
    for promise in ("stopAudio()", "cancelAnimationFrame", "offAll()",
                    "closeUI()", "scrollLeft", "focus("):
        ok(promise in body, f"leaving a run does {promise}")
    ok("catch" in body,
       "and a failure on the way out still leaves the editor usable")


# ================================================== the sample, and the guide

@test
def the_sample_village_is_a_complete_five_minute_walk(ctx):
    """Section 9: one runnable disposable sample with a linked cottage, a
    resident, a draft line, a temporary object and local preview audio."""
    tool = ROOT / "tools" / "make_map5r1_sample.py"
    ok(tool.is_file(), "the sample builder is in the toolkit")
    src = tool.read_text()
    for part in ("link_doors", "set_dialogue_draft", "add_marker",
                 "set_music", "write_wav"):
        ok(part in src, f"and it builds the {part} part of the walk")
    ok("build/" in src or "disposable" in src.lower(),
       "and it is disposable by construction")


@test
def the_guide_explains_playtesting_offline(ctx):
    """Section 8: guide updates, searchable offline, with the limitations."""
    guide = (ROOT / "nesmap" / "studio" / "static" / "guide.js").read_text()
    for topic in ("Playtest", "F5", "free movement", "preview"):
        ok(topic.lower() in guide.lower(), f"the guide covers {topic!r}")
    ok("STUDIO PREVIEW" in guide or "Studio preview" in guide,
       "and names the simulation for what it is")
    ok("Mesen" in guide, "while pointing at the production path")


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
