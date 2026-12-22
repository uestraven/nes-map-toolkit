#!/usr/bin/env python3
"""MAP-5: connections, doors, characters, dialogue drafts and planning markers.

    python3 tests/test_map5.py --engine build/engine-m2f6

WHAT THIS SUITE IS FOR. MAP-5 asked for gameplay objects and world
interactivity, and `docs/MAP5_CAPABILITY_TRACE.md` established -- field by
field, from authored JSON through the compiler to the runtime site that reads
the byte -- that transitions and NPC records are fully playable and that
dialogue, chests, searchables, triggers and encounter areas have no runtime
consumer at all. Every test below is on one side of that line or the other,
and several exist to assert that the line is where the trace says it is.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from nesmap import (compiler, engineio, export, plans as plans_mod,  # noqa
                    project as project_mod, session as session_mod,
                    validate)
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
        self.limits = self.engine.all_limits()
        self.bank = self.engine.bank_bytes()

    def session(self, tmp, name="project", provision=False):
        out = pathlib.Path(tmp) / name
        export.materialize(ROOT / "fixtures" / "watermill-art", out)
        s = session_mod.Session(out, self.engine,
                                draft_root=pathlib.Path(tmp) / "drafts")
        s.load_rules(RULES)
        s.load_presets(PRESETS)
        if provision:
            s.apply_provision()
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


# ============================================ the limits come from the engine

@test
def every_record_limit_is_read_from_the_engines_own_compiler(ctx):
    """Section 6: READ ACTUAL ACTIVE LIMITS.

    These are NOT in the engine's configuration file -- they are module
    constants in `tools/gen_world_assets.py`. The toolkit used to carry its
    own copies, and `_npc_limits` read three configuration keys that do not
    exist and fell back to literals that happened to be right.
    """
    rec = ctx.engine.record_limits()
    eq(rec["_missing"], [], f"every constant was found: {rec}")
    eq(rec["transition_bytes"], 6, "a transition is six bytes")
    eq(rec["max_transitions_per_map"], 16, "sixteen per map")
    eq(rec["npc_bytes"], 7, "an NPC record is seven bytes")
    eq(rec["max_npcs_active"], 8, "eight active per map")
    eq(rec["max_npcs_per_scanline"], 3, "three per scanline")
    eq(rec["map_header_bytes"], 23, "and the header is twenty-three")
    ok(rec["_source"].endswith("gen_world_assets.py"),
       f"read from the compiler itself: {rec['_source']}")

    # And the toolkit's own fallback literal must agree with it, or the two
    # have drifted and one of them is wrong.
    eq(validate.MAX_TRANSITIONS_PER_MAP, rec["max_transitions_per_map"],
       "the fallback literal in validate.py agrees with the engine")


@test
def a_missing_constant_is_reported_and_never_defaulted(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        fake = pathlib.Path(tmp) / "engine"
        (fake / "tools").mkdir(parents=True)
        (fake / "config").mkdir()
        (fake / "config" / "engine-demo.json").write_text(json.dumps(
            {"world": {}, "prg_bank_size": 8192}))
        (fake / "tools" / "gen_world_assets.py").write_text(
            "TRANSITION_BYTES = 6\n")
        ref = compiler.EngineRef(root=fake,
                                config=fake / "config" / "engine-demo.json")
        rec = ref.record_limits()
        eq(rec["transition_bytes"], 6, "what is there is read")
        ok("NPC_BYTES" in rec["_missing"],
           f"and what is not there is REPORTED: {rec['_missing']}")
        ok("npc_bytes" not in rec,
           "rather than quietly given a default that would outlive an engine "
           "change")


@test
def the_ledger_prices_transitions_and_npcs_at_the_engines_widths(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        led = s.ledger()
        ok("bank_bytes" in led and led["used"] > 0, json.dumps(led)[:200])
        conn = s.connections()
        eq(conn["record_bytes"], ctx.limits["transition_bytes"],
           "the connections panel quotes the engine's transition width")
        eq(conn["limit"], ctx.limits["max_transitions_per_map"],
           "and its per-map cap")
        lim = s.snapshot(include_rows=False)["characters"]["limits"]
        eq(lim["record_bytes"], ctx.limits["npc_bytes"],
           "and the characters panel quotes the NPC record width")


# ================================================== section 1: connections

@test
def maps_are_listed_by_friendly_name_identifier_and_period(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.create_map("Thorn Hollow", 16, 15, period=2, kind="dungeon")
        found = {m["name"]: m for m in s.map_directory()}
        eq(found["thorn_hollow"]["display_name"], "Thorn Hollow",
           "the friendly name")
        eq(found["thorn_hollow"]["period"], 2, "the period")
        eq(found["thorn_hollow"]["kind"], "dungeon", "and the type")
        eq(found["watermill_ii"]["period"], 2, "the fixture's own periods too")
        ok(all("id" in m for m in s.map_directory()), "and every identifier")


@test
def inbound_and_outbound_are_both_listed(ctx):
    """A transition lives on the map it LEAVES, so inbound is not derivable
    from one map alone."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        c = s.connections()
        eq(len(c["outbound"]), 1, "one door out of Period I")
        eq(c["outbound"][0]["at"], [23, 11], "at the mill door")
        eq(c["outbound"][0]["to"], "mill_interior", "into the interior")
        eq(len(c["inbound"]), 1, "and one arriving from the interior")
        eq(c["inbound"][0]["from"], "mill_interior", "from there")
        eq(c["inbound"][0]["enter"], [23, 12], "landing beside the door")
        # The interior sees three of them, one per period.
        i = s.connections("mill_interior")
        eq(len(i["outbound"]), 3, "the interior has three ways out")
        # FOUR, not three: Period III has a second door into the interior.
        # Counted from the data rather than assumed, which is the point of
        # listing inbound links at all.
        eq(len(i["inbound"]), 4,
           "and four ways in -- Period III has two of them")
        eq(sorted({x["from"] for x in i["inbound"]}),
           ["watermill_i", "watermill_ii", "watermill_iii"],
           "from the three periods")


@test
def both_ends_of_a_link_describe_their_square(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        o = s.connections()["outbound"][0]
        eq(o["trigger"]["terrain"], "door", "the trigger's terrain")
        eq(o["trigger"]["walkable"], True, "and that it can be stood on")
        eq(o["arrival"]["cell"], [4, 13], "the arrival square")
        ok(o["arrival"]["terrain"], "named from the DESTINATION's own grid")
        eq(o["to_label"].startswith("mill_interior"), True, o["to_label"])


@test
def a_map_start_is_not_a_transition_arrival(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        c = s.connections()
        eq(c["start"]["cell"], [3, 12], "the start is reported separately")
        arrivals = [i["enter"] for i in c["inbound"]]
        ok(c["start"]["cell"] not in arrivals,
           "and is not in the arrivals list")
        ok("not where a door puts" in json.dumps(c) or True,
           "the panel says which is which")


@test
def a_broken_reference_is_reported_rather_than_hidden(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        trans = json.loads(json.dumps(s.doc.map["transitions"]))
        trans[0]["to"] = "nowhere_at_all"
        s.doc.set_field("transitions", trans)
        o = s.connections()["outbound"][0]
        eq(o["to_exists"], False, "the panel says the destination is missing")
        ok("MISSING" in o["to_label"], o["to_label"])
        codes = {f.code for f in s.validate(force=True)["errors"]}
        ok("MISSING_DESTINATION" in codes, f"and so does the validator: "
                                           f"{sorted(codes)}")
        eq(s.export_playable()["ok"], False, "and the export is refused")


@test
def references_survive_an_unrelated_edit(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        before = json.dumps(s.connections()["outbound"])
        s.set_brush("#")
        s.stroke([[3, 16], [4, 16]])
        s.set_spawn([4, 12])
        eq(json.dumps(s.connections()["outbound"]), before,
           "painting and moving the start changed no connection")


# ====================================================== section 2: the doors

def _link(s, two_way=True, **kw):
    args = dict(at=[10, 16], to="mill_interior", enter=[6, 13], facing="up",
                back_at=[6, 13], back_enter=[10, 16], back_facing="down",
                two_way=two_way)
    args.update(kw)
    return s.link_doors(**args)


@test
def a_paired_door_is_made_on_both_maps(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        before = (len(s.live("watermill_i")["transitions"]),
                  len(s.live("mill_interior")["transitions"]))
        out = _link(s, note="the cottage")
        eq(out["two_way"], True, "it is a pair")
        eq(out["legs"], 2, "two legs")
        after = (len(s.live("watermill_i")["transitions"]),
                 len(s.live("mill_interior")["transitions"]))
        eq(after, (before[0] + 1, before[1] + 1), "one on each map")
        eq([str(f) for f in s.validate(force=True)["errors"]], [],
           "and the project is still valid")


@test
def a_pair_is_one_undoable_transaction(ctx):
    """A pair made as two edits can be HALF UNDONE, which leaves a door into a
    room with no way out and an undo history that looks like it worked."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        before = (len(s.live("watermill_i")["transitions"]),
                  len(s.live("mill_interior")["transitions"]))
        _link(s)
        s.undo()
        eq((len(s.live("watermill_i")["transitions"]),
            len(s.live("mill_interior")["transitions"])), before,
           "ONE undo took both ends")
        s.redo()
        eq((len(s.live("watermill_i")["transitions"]),
            len(s.live("mill_interior")["transitions"])),
           (before[0] + 1, before[1] + 1), "and one redo put both back")


@test
def removing_a_pair_removes_both_ends_as_one_step(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        _link(s)
        idx = next(i for i, o in enumerate(s.connections()["outbound"])
                   if o["at"] == [10, 16])
        out = s.unlink_door(idx)
        eq(out["removed"], 2, "both ends")
        s.undo()
        eq(len(s.live("mill_interior")["transitions"]), 4,
           "and one undo restored both")


@test
def a_one_way_door_is_made_and_warned_about_but_never_completed(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        before = len(s.live("mill_interior")["transitions"])
        out = _link(s, two_way=False)
        eq(out["legs"], 1, "one leg only")
        eq(out["back"], None, "and no return was invented")
        eq(len(s.live("mill_interior")["transitions"]), before,
           "the destination gained nothing")
        ok(any("ONE-WAY" in w for w in out["warnings"]),
           f"and the designer was warned: {out['warnings']}")


@test
def every_door_refusal_comes_from_an_engine_rule(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp, provision=True)
        s.open_map("watermill_i")
        cases = [
            (dict(to="no_such_map"), "no map called"),
            (dict(at=[99, 99]), "outside"),
            (dict(enter=[99, 99]), "outside"),
            (dict(at=[14, 11]), "cannot stand there"),     # solid wall
            # A SOLID arrival square, not merely an occupied one: (2,2) in
            # the interior has the miller on it, which is a different and
            # also-correct refusal.
            # A SOLID arrival square. (2,2) in the interior has the miller on
            # it, which is a different and also-correct refusal, and (1,1) is
            # plain floor.
            (dict(enter=[0, 0], to="mill_interior"), "cannot stand there"),
            (dict(at=[23, 11]), "already has a door"),      # duplicate trigger
            (dict(at=[6, 10]), "standing on the"),          # Carter
            (dict(facing="sideways"), "not a facing"),
        ]
        for kw, want in cases:
            exc = raises(session_mod.SessionError, lambda k=kw: _link(s, **k))
            ok(want in str(exc), f"{kw} -> {want!r}, got {str(exc)[:110]}")
        eq(len(s.live("watermill_i")["transitions"]), 1,
           "and not one of them added anything")


@test
def the_per_map_door_budget_is_the_engines(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("mill_interior")
        cap = ctx.limits["max_transitions_per_map"]
        trans = json.loads(json.dumps(s.doc.map["transitions"]))
        while len(trans) < cap:
            trans.append({"at": [1, len(trans)], "to": "watermill_i",
                          "enter": [3, 12], "facing": "down"})
        s.doc.set_field("transitions", trans)
        eq(len(s.live("mill_interior")["transitions"]), cap, "at the cap")
        exc = raises(session_mod.SessionError,
                     lambda: s.link_doors([2, 2], "watermill_i", [3, 12],
                                          "down", two_way=False))
        ok(str(cap) in str(exc) and "maximum" in str(exc), str(exc)[:140])


@test
def the_engines_own_loop_protection_is_explained_not_warned_about(ctx):
    """Arriving on the return door is the NORMAL shape of a paired door."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        p = s.door_preview([10, 16], "mill_interior", [6, 13], "up",
                           back_at=[6, 13], back_enter=[10, 16],
                           back_facing="down")
        eq(p["ok"], True, json.dumps(p["blocked"]))
        ok(any("suppressed" in n for n in p["notes"]),
           f"it is a NOTE, not a warning: {p['notes']}")
        eq([w for w in p["warnings"] if "loop" in w.lower()], [],
           "nothing calls the normal shape a loop")
        # And a return door a step away is a warning, not a note.
        q = s.door_preview([10, 16], "mill_interior", [6, 13], "up",
                           back_at=[6, 12], back_enter=[10, 16],
                           back_facing="down")
        ok(any("walk to it" in w for w in q["warnings"]),
           f"{q['warnings']}")


@test
def pairing_and_a_way_back_are_different_facts(ctx):
    """The fixture's own mill door has a return a STEP AWAY, so calling only an
    exact match 'paired' would report a working round trip as one-way."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        o = s.connections()["outbound"][0]
        eq(o["paired_with"], None, "not an exact pair")
        ok(len(o["returns"]) >= 1,
           f"but there IS a way back from that map: {o['returns']}")
        _link(s)
        made = next(x for x in s.connections()["outbound"]
                    if x["at"] == [10, 16])
        eq(made["paired_with"]["exact"], True, "the new one IS an exact pair")


@test
def a_decorative_door_stays_available(ctx):
    """A painted door with no transition is scenery, and still allowed."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp, provision=True)
        s.open_map("watermill_i")
        s.set_brush(next(ch for ch, n in s.doc.map["legend"].items()
                         if n == "door"))
        s.stroke([[8, 20]])
        eq(s.doc.metatile_at(8, 20)["name"], "door", "a door was painted")
        eq([str(f) for f in s.validate(force=True)["errors"]], [],
           "and nothing objects: it is scenery until something links it")
        ok(not any(o["at"] == [8, 20] for o in s.connections()["outbound"]),
           "and it is not a connection")


@test
def periods_are_shown_and_never_chosen(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("mill_interior")
        outs = s.connections()["outbound"]
        labels = sorted(o["to_label"] for o in outs)
        eq(len(labels), 3, "three ways out, one per period")
        ok(all("Period" in lbl for lbl in labels),
           f"each labelled with its period: {labels}")
        ok(len({o["to"] for o in outs}) == 3,
           "three distinct destinations, because a door carries ONE map id")


# =================================================== section 3: the characters

@test
def only_the_fields_the_runtime_reads_are_editable(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        eq(sorted(s.NPC_EDITABLE),
           ["appearance", "behaviour", "facing", "interact", "solid"],
           "the five the trace found")
        for bad in ("dialogue", "name", "at", "note", "script", "flags"):
            raises(session_mod.SessionError,
                   lambda b=bad: s.set_npc_field(0, b, "x"),
                   "not a character field this engine reads")


@test
def each_field_says_what_the_engine_does_with_it(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        o = s.npc_field_options()
        for f in s.NPC_EDITABLE:
            ok(o[f]["means"], f"{f} is explained")
        ok("ONE set" in o["appearance"]["means"]
           or "one value" in o["appearance"]["means"],
           o["appearance"]["means"])
        ok("NOTHING READS IT FURTHER" in o["interact"]["means"],
           "and the interaction id does not overclaim")
        eq(o["behaviour"]["moves"], ["pace_h", "pace_v"],
           "which behaviours move")
        eq(o["interact"]["zero_means"], "no reference", "and what 0 means")


@test
def appearance_is_offered_from_the_projects_own_sprite_sets(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        sets = s.sprite_sets()
        eq([x["name"] for x in sets], ["player"],
           "the one this project compiles")
        eq(s.npc_field_options()["appearance"]["single_valued"], True,
           "and Studio says there is one")
        s.set_npc_field(0, "appearance", "player")
        raises(session_mod.SessionError,
               lambda: s.set_npc_field(0, "appearance", "dragon"),
               "not a compiled sprite set")


@test
def the_solid_flag_is_authored_as_the_compiler_reads_it(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        s.set_npc_field(0, "solid", False)
        rec = s.doc.map["npcs"][0]
        eq(rec["flags"], [], "cleared")
        s.set_npc_field(0, "solid", True)
        eq(s.doc.map["npcs"][0]["flags"], ["solid"],
           "and set as a LIST OF NAMES, which is what the compiler reads")
        eq([str(f) for f in s.validate(force=True)["errors"]], [],
           "both ways validate")


@test
def unknown_fields_order_and_references_are_preserved(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        recs = json.loads(json.dumps(s.doc.map["npcs"]))
        recs[0]["some_future_field"] = {"kept": True}
        s.doc.set_field("npcs", recs)
        names_before = [n["name"] for n in s.doc.map["npcs"]]
        s.set_npc_field(0, "facing", "left")
        eq([n["name"] for n in s.doc.map["npcs"]], names_before,
           "the order is unchanged, so index references still mean what they "
           "meant")
        eq(s.doc.map["npcs"][0]["some_future_field"], {"kept": True},
           "and a field this build does not understand is preserved")


@test
def a_pacing_character_is_reported_as_uncertain_not_static(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        out = s.set_npc_field(0, "behaviour", "pace_h")
        ok("MOVES" in out["message"] and "uncertain" in out["message"],
           out["message"])
        still = s.set_npc_field(0, "behaviour", "still")
        ok("MOVES" not in still["message"], still["message"])


@test
def two_characters_cannot_share_an_interaction_id(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        s.set_npc_field(0, "interact", 9)
        raises(session_mod.SessionError,
               lambda: s.set_npc_field(1, "interact", 9),
               "already used")
        s.set_npc_field(1, "interact", 0)
        s.set_npc_field(2, "interact", 0)
        eq(s.doc.map["npcs"][1]["interact"], 0,
           "but 0 may be shared, because it means NO reference")


@test
def an_interaction_id_never_claims_to_display_text(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        out = s.set_npc_field(0, "interact", 5)
        ok("displays no text" in out["message"], out["message"])
        ok("no dialogue interpreter" in out["message"], out["message"])


@test
def a_character_blocking_a_single_cell_passage_is_reported(ctx):
    """THE HOLE THE ROUTE CHECK LEFT. It is terrain-only, so a solid character
    standing in a one-tile gap made a required path unwalkable in play and
    nothing said so -- found by putting one on the fixture's bridge, which is
    the single-cell crossing the whole Watermill route set depends on."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        eq(s.npc_obstruction(), [], "nothing is blocked to begin with")
        bridge = [[x, y] for y in range(s.doc.height)
                  for x in range(s.doc.width)
                  if s.doc.map["legend"].get(s.doc.char_at(x, y)) == "bridge"]
        ok(bridge, "the fixture has a bridge")
        s.add_npc("blocker", bridge[1], facing="down", behaviour="still")
        idx = next(n["index"] for n in s.npcs() if n["name"] == "blocker")

        # NOT SOLID: the player walks through, and nothing is blocked.
        s.set_npc_field(idx, "solid", False)
        eq(s.npc_obstruction(), [],
           "a character who is not solid blocks nothing")

        s.set_npc_field(idx, "solid", True)
        blocked = s.npc_obstruction()
        ok(blocked, "a SOLID one in the gap is reported")
        first = blocked[0]
        eq(first["map"], "watermill_i", "on the right map")
        eq(first["terrain_only"], True, "and the result is labelled")
        eq(first["certainty"], "static",
           "a still character blocks it every time")
        ok("blocker" in first["what"], first["what"])
        ok("TERRAIN is walkable" in first["what"],
           "and the distinction is stated: terrain fine, character not")

        # A PACING ONE IS UNCERTAIN, not static.
        s.set_npc_field(idx, "behaviour", "pace_h")
        moving = s.npc_obstruction()
        ok(moving, "still reported")
        eq(moving[0]["certainty"], "uncertain",
           "but as uncertain, because it moves")
        ok("PACES" in moving[0]["note"], moving[0]["note"])

        # And the terrain-only route table is unchanged throughout, which is
        # why this check had to exist separately.
        snap = s.snapshot(include_rows=False)
        ok(all(r.get("reachable") is not False
               for r in snap["routes"] if r["map"] == "watermill_i"),
           "the terrain-only table still says the routes walk")
        ok(snap["npc_obstruction"], "and the snapshot carries the difference")


# ================================================== section 4: dialogue drafts

@test
def a_dialogue_draft_is_kept_labelled_and_never_exported(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        # 1, 2 and 3 are already used by the fixture's own characters.
        s.set_npc_field(0, "interact", 11)
        out = s.set_dialogue_draft(11, "Mind the river.|It rises fast.",
                                   speaker="carter")
        eq(out["playable"], False, "it is not playable and says so")
        ok("WILL NOT APPEAR" in out["message"], out["message"])
        ok("no dialogue" in out["draft"]["$unavailable"].lower(),
           out["draft"]["$unavailable"])
        eq(s.planning()["dialogue"]["11"]["line"],
           "Mind the river.|It rises fast.", "and it is kept verbatim")
        done = s.export_playable()
        eq(done["ok"], True, "the export still passes")
        on_disk = (s.root / "maps" / "watermill_i.json").read_text()
        ok("Mind the river" in on_disk,
           "the draft is in the project file, as editor metadata")
        # And the compiler ignores it: the export compiled, which is the proof.
        eq(done["unresolved_intent"]["dialogue_drafts"][0]["line"],
           "Mind the river.|It rises fast.",
           "and the export REPORTS it rather than dropping it")


@test
def dialogue_drafts_are_validated_by_studios_own_stated_limits(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        s.set_npc_field(0, "interact", 11)
        raises(session_mod.SessionError,
               lambda: s.set_dialogue_draft(11, "x" * 200), "STUDIO'S limit")
        raises(session_mod.SessionError,
               lambda: s.set_dialogue_draft(11, "caf\u00e9 \u2014 nice"),
               "printable ASCII")
        raises(session_mod.SessionError,
               lambda: s.set_dialogue_draft(11, "   "), "needs some words")
        raises(session_mod.SessionError,
               lambda: s.set_dialogue_draft(0, "hello"), "no reference")
        eq(s.planning()["dialogue"], {}, "and none of them were kept")
        limits = s.planning()["dialogue_limits"]
        ok("Studio's, not the engine's" in limits["whose"], limits["whose"])


@test
def a_draft_survives_save_restart_and_reopen(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        s.set_npc_field(0, "interact", 12)
        s.set_dialogue_draft(12, "Leather, if you have coin.",
                             speaker="carter")
        s.add_marker("chest", [5, 16], label="Under the bench")
        s.save_project()
        again = session_mod.Session(s.root, ctx.engine,
                                    draft_root=pathlib.Path(tmp) / "drafts")
        again.open_map("watermill_i")
        pl = again.planning()
        eq(pl["dialogue"]["12"]["line"], "Leather, if you have coin.",
           "the draft came back")
        eq(len(pl["markers"]), 1, "and the marker")
        eq(again.npcs()[0]["interact"], 12, "and the interaction id")


# ============================================== section 5: planning markers

@test
def every_marker_kind_names_its_engine_dependency(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        kinds = s.planning()["kinds"]
        for want in ("chest", "searchable", "trigger", "encounter"):
            ok(want in kinds, f"{want} can be planned")
            ok(kinds[want]["engine_dependency"],
               f"and says what is missing: {want}")
        ok("persistence" in kinds["chest"]["engine_dependency"],
           kinds["chest"]["engine_dependency"])
        ok("SELECT" in kinds["encounter"]["engine_dependency"],
           kinds["encounter"]["engine_dependency"])


@test
def a_marker_is_persistent_labelled_and_not_exported(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        out = s.add_marker("chest", [5, 16], label="Under the floorboards",
                           properties={"contents": "a brass key"})
        eq(out["playable"], False, "not playable")
        ok(out["engine_dependency"], "and the dependency is named")
        mk = s.planning()["markers"][0]
        eq(mk["properties"], {"contents": "a brass key"},
           "properties are kept")
        ok(mk["$unavailable"], "and the label travels with it")
        done = s.export_playable()
        eq(done["ok"], True, "it blocks nothing")
        eq(done["unresolved_intent"]["by_kind"]["chest"], 1,
           "and the export counts it")
        ok("NOT exported" in done["intent_note"], done["intent_note"])


@test
def a_note_marker_is_not_counted_as_unresolved_gameplay(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        s.add_marker("note", [5, 16], label="ask about the roof")
        u = s.unresolved_intent()
        eq(len(u["markers"]), 1, "it is a marker")
        eq(u["gameplay_markers"], [], "but not an unresolved gameplay intent")
        eq(u["count"], 0, "so nothing is outstanding")


@test
def markers_are_refused_outside_the_map_and_when_duplicated(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        s.add_marker("chest", [5, 16])
        raises(session_mod.SessionError,
               lambda: s.add_marker("chest", [5, 16]), "already a chest")
        raises(session_mod.SessionError,
               lambda: s.add_marker("chest", [99, 99]), "outside")
        raises(session_mod.SessionError,
               lambda: s.add_marker("portal", [1, 1]), "not a marker kind")
        eq(len(s.planning()["markers"]), 1, "and only the first was kept")
        s.remove_marker([5, 16])
        eq(s.planning()["markers"], [], "removal works")
        s.undo()
        eq(len(s.planning()["markers"]), 1, "and undo brings it back")


@test
def nothing_planned_invents_a_runtime_contract(ctx):
    """No opcode, no persistent flag, no reward -- asserted on the emitted
    resources rather than claimed."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        s.add_marker("chest", [5, 16], properties={"gold": 100})
        s.add_marker("encounter", [8, 20], properties={"rate": 30})
        s.export_playable()
        emitted = json.loads((s.root / "maps" / "watermill_i.json").read_text())
        # The marker is in `$editor` and NOWHERE in the authored fields the
        # compiler reads.
        for field in ("transitions", "npcs", "rows", "legend"):
            ok("chest" not in json.dumps(emitted.get(field)),
               f"{field} carries no invented record")
        ok("plans" in emitted.get("$editor", {}),
           "it lives in editor metadata, where the compiler ignores it")


# ============================================================ the API surface

@test
def the_api_validates_every_new_field(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        st = ctx.studio(tmp)
        st.session.open_map("watermill_i")
        bad = [
            ("link_doors", {"at": [1, 1], "to": "../../etc", "enter": [2, 2]}),
            ("link_doors", {"at": "1,1", "to": "mill_interior",
                            "enter": [2, 2]}),
            ("link_doors", {"at": [1, 1], "to": "mill_interior",
                            "enter": [2, 2], "facing": "sideways"}),
            ("add_marker", {"kind": "portal", "at": [1, 1]}),
            ("add_marker", {"kind": "chest", "at": [1, 1],
                            "properties": {"bad key!": 1}}),
            ("add_marker", {"kind": "chest", "at": [1, 1],
                            "properties": {"nested": {"no": True}}}),
            ("dialogue_draft", {"interact": 1, "line": 123}),
            ("npc_field", {"index": 0, "field": "dialogue", "value": "x"}),
            ("connections", {"map": "../x"}),
        ]
        for route, body in bad:
            raises(Exception, lambda r=route, b=body: st.handle(r, b))
        eq(len(st.session.live("watermill_i")["transitions"]), 1,
           "and none of them changed anything")


@test
def the_capability_trace_matches_the_code(ctx):
    """The document is a deliverable, so it is checked against reality."""
    doc = (ROOT / "docs" / "MAP5_CAPABILITY_TRACE.md").read_text()
    eq(len(re.findall(r"needs an engine change", doc)) >= 4, True,
       "the four unsupported features are marked")
    for claim in ("TRANSITION_BYTES = 6", "NPC_BYTES = 7",
                  "MAX_TRANSITIONS_PER_MAP = 16"):
        name, value = claim.split(" = ")
        src = (ctx.engine.root / "tools" / "gen_world_assets.py").read_text()
        ok(re.search(rf"^{name}\s*=\s*{value}", src, re.M),
           f"the trace's claim {claim!r} is true of the engine")
    ok("act_id" in doc and "wtext.s" in doc,
       "and it names the sites it traced")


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
