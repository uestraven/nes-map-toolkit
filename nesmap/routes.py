"""Required routes: which places must be walkable from where, and which must not.

MAP-0 CHECKED ONE THING AND IT WAS TOO BLUNT. It flooded from the spawn and
required every transition trigger to be in the flood. That catches a bridge
removed from under a door, which is the hazard it was written for -- and it
ALSO condemns every deliberate story gate, because an exit nobody can reach yet
looks exactly like an exit nobody can reach ever. MAP-1 D3 asks for the
difference to be stated by the author rather than guessed by the tool.

So a map may declare `$editor.routes`, and a route says three things:

    {"from": "spawn", "to": "landmark:mill_door", "requirement": "required"}

  * FROM -- a place the player can legitimately begin from in this map:
      `spawn`                      the authored spawn
      `entrance`                   EVERY cell another map's transition
                                   arrives on in this map
      `entrance:<map>`             only the ones arriving from that map
      `entrance:<map>:<index>`     one specific arrival
      `cell:X,Y`                   an arbitrary cell, for a route that starts
                                   mid-map
  * TO -- a place that must or must not be walkable to:
      `landmark:<id>`              a cell named in `$editor.landmarks`
      `exit:<map>`                 the transition trigger(s) leading there
      `cell:X,Y`
  * REQUIREMENT --
      `required`   must be reachable from every resolved start. FAILURE.
      `optional`   may or may not be. Reported, never failed.
      `gated`      must NOT be reachable yet, by design. Reachable is a
                   WARNING, not an error, because a gate that has quietly
                   opened is a design question and not a build break.

ENTRANCES, NOT JUST THE SPAWN, AND THAT IS THE OTHER HALF OF D3. A map reached
through a door is entered at that door's arrival cell, and the player's route
begins there -- not at the spawn, which they may never stand on. Assignment
item 4 says "from the relevant spawn or entrance", so every start is resolved
and every required route is checked from all of them.

WHAT THIS CANNOT MODEL, stated here rather than discovered later: the engine
holds ONE STATIC MAP PER ID. There is no runtime terrain mutation, no key, no
switch and no flag that opens a path -- a world state change is expressed by
authoring a DIFFERENT MAP, which is what the period model is for. So `gated`
records an author's intent and a MAP-5 dependency; it does not describe a lock
the engine can open. See `DYNAMIC_STATE_LIMITS`.
"""

from __future__ import annotations

import collections

EDITOR_KEY = "$editor"

REQUIREMENTS = ("required", "optional", "gated")

#: What a route declaration cannot express, because the engine cannot express
#: it either. Quoted verbatim into the MAP-1 report so the limitation travels
#: with the feature rather than living only in a document.
DYNAMIC_STATE_LIMITS = [
    "The engine stores ONE static map per id. Terrain cannot change at "
    "runtime, so no route can become walkable during play. A world state "
    "change is a different authored map -- the period model.",
    "There is no key, switch, flag or quest variable in the map format. "
    "`gated` records that an author INTENDS an exit to be unreachable for now; "
    "the engine enforces nothing and opens nothing.",
    "A transition's trigger is a metatile the player stands on. An exit cannot "
    "be conditionally disabled, so a 'locked door' must be authored as "
    "unreachable terrain or as a map with no such transition at all.",
    "NPCs are not obstacles for this analysis. A solid NPC can block a "
    "one-tile gap in play, and the flood here walks terrain only -- the "
    "engine's own `validate_npcs` owns the cut-vertex check and this module "
    "deliberately does not duplicate it.",
    "Reachability is four-way over walkable terrain from a standing start. "
    "The engine has no jumping, swimming, vehicle or warp movement to model.",
]


class RouteError(Exception):
    pass


# ------------------------------------------------------------- parsing ----

def declared_routes(m: dict) -> list:
    """The map's own route declarations, validated for shape."""
    meta = m.get(EDITOR_KEY) or {}
    out = []
    for i, r in enumerate(meta.get("routes") or []):
        if not isinstance(r, dict):
            raise RouteError(f"map {m.get('name')!r} route {i} is {r!r}, "
                             f"expected an object")
        for key in ("from", "to"):
            if not isinstance(r.get(key), str) or not r[key]:
                raise RouteError(f"map {m.get('name')!r} route {i} has "
                                 f"{key} {r.get(key)!r}, expected a string")
        req = r.get("requirement", "required")
        if req not in REQUIREMENTS:
            raise RouteError(
                f"map {m.get('name')!r} route {i} has requirement {req!r}; "
                f"expected one of {', '.join(REQUIREMENTS)}")
        if req == "gated" and not r.get("gate"):
            raise RouteError(
                f"map {m.get('name')!r} route {i} is gated but names no "
                f"`gate`. A gate without a name is indistinguishable from a "
                f"broken route, which is the thing this field exists to "
                f"prevent")
        out.append(dict(r, requirement=req, _index=i))
    return out


def has_routes(m: dict) -> bool:
    return bool((m.get(EDITOR_KEY) or {}).get("routes"))


# ------------------------------------------------------------ resolving ---

def entrances(map_name: str, maps: list) -> list:
    """Every cell another map's transition arrives on in `map_name`.

    `[{"cell": (x, y), "from_map": str, "index": int, "facing": str}, ...]`
    """
    out = []
    for src in maps:
        for i, t in enumerate(src.get("transitions") or []):
            if t.get("to") != map_name:
                continue
            enter = t.get("enter")
            if (isinstance(enter, list) and len(enter) == 2
                    and all(isinstance(v, int) for v in enter)):
                out.append({"cell": (enter[0], enter[1]),
                            "from_map": src.get("name"),
                            "index": i, "facing": t.get("facing")})
    return out


def resolve_from(spec: str, m: dict, maps: list) -> list:
    """`[(label, (x, y)), ...]` -- every start a `from` spec names.

    A spec that resolves to NOTHING is an error, not an empty pass: a route
    declared from an entrance that does not exist is a stale declaration, and
    silently skipping it would make the route look satisfied.
    """
    name = m.get("name")
    if spec == "spawn":
        sp = m.get("spawn")
        if not sp:
            raise RouteError(f"map {name!r}: a route starts at `spawn` but the "
                             f"map declares none")
        return [("spawn", (sp[0], sp[1]))]

    if spec == "entrance" or spec.startswith("entrance:"):
        parts = spec.split(":")
        want_map = parts[1] if len(parts) > 1 and parts[1] else None
        want_idx = int(parts[2]) if len(parts) > 2 and parts[2] else None
        found = [e for e in entrances(name, maps)
                 if (want_map is None or e["from_map"] == want_map)
                 and (want_idx is None or e["index"] == want_idx)]
        if not found:
            raise RouteError(
                f"map {name!r}: a route starts at {spec!r} but no transition "
                f"in the map set arrives there. A route from an entrance that "
                f"does not exist is a stale declaration")
        return [(f"entrance from {e['from_map']}[{e['index']}]", e["cell"])
                for e in found]

    if spec.startswith("cell:"):
        return [(spec, _cell(spec, name))]

    raise RouteError(
        f"map {name!r}: route `from` {spec!r} is not understood. Use `spawn`, "
        f"`entrance`, `entrance:<map>`, `entrance:<map>:<index>` or `cell:X,Y`")


def resolve_to(spec: str, m: dict, landmarks: dict) -> list:
    """`[(label, (x, y)), ...]` -- every goal a `to` spec names."""
    name = m.get("name")
    if spec.startswith("landmark:"):
        lid = spec.split(":", 1)[1]
        if lid not in landmarks:
            raise RouteError(
                f"map {name!r}: a route targets landmark {lid!r}, which this "
                f"map does not declare. Known: "
                f"{', '.join(sorted(landmarks)) or 'none'}")
        return [(spec, landmarks[lid])]

    if spec.startswith("exit:"):
        dest = spec.split(":", 1)[1]
        found = [(f"exit[{i}] to {dest}", (t["at"][0], t["at"][1]))
                 for i, t in enumerate(m.get("transitions") or [])
                 if t.get("to") == dest and isinstance(t.get("at"), list)]
        if not found:
            raise RouteError(
                f"map {name!r}: a route targets {spec!r} but the map has no "
                f"transition to {dest!r}")
        return found

    if spec.startswith("cell:"):
        return [(spec, _cell(spec, name))]

    raise RouteError(
        f"map {name!r}: route `to` {spec!r} is not understood. Use "
        f"`landmark:<id>`, `exit:<map>` or `cell:X,Y`")


def _cell(spec: str, where: str) -> tuple:
    try:
        x, y = spec.split(":", 1)[1].split(",")
        return int(x), int(y)
    except ValueError:
        raise RouteError(f"map {where!r}: {spec!r} is not `cell:X,Y`")


# --------------------------------------------------------- reachability ---

def reachable_from(ts: dict, grid, start, blocked=()) -> set:
    """Four-way flood over walkable terrain. The engine has no other movement.

    `blocked` is an optional set of cells to treat as impassable ON TOP OF the
    terrain -- solid characters, for MAP-5's obstruction check. It defaults to
    empty, so every existing caller gets the terrain-only answer it has always
    got, and the difference between the two floods is exactly the obstruction
    a character causes.
    """
    from .validate import walkable_at
    blocked = set(map(tuple, blocked))
    sx, sy = start
    if not walkable_at(ts, grid, sx, sy):
        return set()
    seen = {(sx, sy)}
    queue = collections.deque([(sx, sy)])
    while queue:
        x, y = queue.popleft()
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if ((nx, ny) not in seen and (nx, ny) not in blocked
                    and walkable_at(ts, grid, nx, ny)):
                seen.add((nx, ny))
                queue.append((nx, ny))
    return seen


def path_between(ts: dict, grid, start, goal) -> list:
    """The shortest four-way walk, or `[]`. Used to EVIDENCE a valid crossing.

    A route check that only says "reachable" cannot show that the player goes
    over the bridge rather than around it, and item 4 asks for a demonstrated
    crossing. The path is the demonstration.
    """
    from .validate import walkable_at
    if not walkable_at(ts, grid, *start) or not walkable_at(ts, grid, *goal):
        return []
    prev = {start: None}
    queue = collections.deque([start])
    while queue:
        cur = queue.popleft()
        if cur == goal:
            out = []
            while cur is not None:
                out.append(cur)
                cur = prev[cur]
            return list(reversed(out))
        x, y = cur
        for nxt in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if nxt not in prev and walkable_at(ts, grid, *nxt):
                prev[nxt] = cur
                queue.append(nxt)
    return []


# -------------------------------------------------------------- checking --

def check_map(m: dict, ts: dict, grid, maps: list) -> list:
    """Route findings for one map, in `nesmap.validate.Finding` form.

    Reports the FAILING MAP, START AND DESTINATION, which is what item 4 asks
    for: "unreachable" without a start is not actionable, because a map with
    four entrances has four different answers.
    """
    from .validate import Finding, walkable_at
    from . import periods

    name = m.get("name")
    out = []
    try:
        routes = declared_routes(m)
        marks = periods.landmarks(m)
    except (RouteError, periods.PeriodError) as exc:
        return [Finding("ROUTE_DECLARATION", "error", name, None, str(exc))]

    if not routes:
        # ---- THE IMPLICIT RULE, AND IT STAYS STRICT ON PURPOSE ----------
        # An undeclared exit is by definition not declared gated. Downgrading
        # the check for maps that declare nothing would mean a map silently
        # loses its reachability guarantee by saying nothing, which is the
        # opposite of what D3 asks for. Declaring a gate is how an author opts
        # out, and the finding below names that escape hatch.
        return _implicit_check(m, ts, grid, maps)

    starts_cache = {}
    for r in routes:
        # AN UNASSIGNED START IS NOT A STALE DECLARATION. A route rooted at
        # `spawn` on a map that has no starting position yet is the ordinary
        # state of a map being built, and reporting it as a malformed route
        # declaration sends the designer to the wrong place -- the route is
        # fine, the START is missing, and `SPAWN_MISSING` beside it says so.
        # Its own code lets the grouped diagnostics put both under one heading
        # and point at the Set Starting Position tool.
        if r["from"] == "spawn" and not m.get("spawn"):
            out.append(Finding(
                "ROUTE_START_UNASSIGNED", "error", name, None,
                f"route {r['_index']} starts at the player's starting "
                f"position, and this map has none yet"
                + (f". Author's note: {r['note']}" if r.get("note") else ""),
                {"route": r["_index"], "requirement": r["requirement"],
                 "from_label": "spawn", "goal_label": str(r.get("to")),
                 **({"note": r["note"]} if r.get("note") else {})}))
            continue
        try:
            starts = starts_cache.setdefault(r["from"],
                                             resolve_from(r["from"], m, maps))
            goals = resolve_to(r["to"], m, marks)
        except RouteError as exc:
            out.append(Finding("ROUTE_DECLARATION", "error", name, None,
                               str(exc), {"route": r["_index"]}))
            continue

        for slabel, start in starts:
            if not walkable_at(ts, grid, *start):
                out.append(Finding(
                    "ROUTE_START_BLOCKED", "error", name, start,
                    f"route {r['_index']} starts at {slabel} ({start[0]},"
                    f"{start[1]}), which is not walkable terrain",
                    # THE ROUTE'S FULL IDENTITY, not just its index. Two
                    # declared paths can start on the same square, and a reader
                    # has to be able to tell which is which; presentation must
                    # not have to re-derive it from the message.
                    {"route": r["_index"], "start": list(start),
                     "start_label": slabel, "start_blocked": True,
                     "requirement": r["requirement"],
                     "goal_label": str(r.get("to")),
                     **({"note": r["note"]} if r.get("note") else {})}))
                continue
            flood = reachable_from(ts, grid, start)
            for glabel, goal in goals:
                ok = goal in flood
                out += _verdict(m, r, slabel, start, glabel, goal, ok, flood,
                                ts, grid)
    return out


def _verdict(m, r, slabel, start, glabel, goal, ok, flood, ts, grid) -> list:
    from .validate import Finding, walkable_at
    name = m.get("name")
    req = r["requirement"]
    where = (f"from {slabel} ({start[0]},{start[1]}) to {glabel} "
             f"({goal[0]},{goal[1]})")
    # `goal_blocked` DISTINGUISHES AN OBSTRUCTED DESTINATION FROM AN
    # OBSTRUCTED PATH, which are different problems with different repairs: one
    # is "paint that square", the other is "something in between is in the
    # way". The verdict is unchanged -- `ok` already decided it -- this only
    # records which of the two it was, so presentation never has to guess.
    detail = {"route": r["_index"], "requirement": req,
              "start": list(start), "goal": list(goal),
              "start_label": slabel, "goal_label": glabel,
              "reachable": ok, "reachable_cells": len(flood),
              "goal_blocked": not walkable_at(ts, grid, *goal),
              "start_blocked": not walkable_at(ts, grid, *start)}
    if r.get("note"):
        detail["note"] = r["note"]

    if req == "required":
        if ok:
            return []
        return [Finding(
            "ROUTE_UNREACHABLE", "error", name, goal,
            f"REQUIRED route {where} cannot be walked. {len(flood)} metatiles "
            f"are reachable from that start; the destination is not among "
            f"them" + (f". Author's note: {r['note']}" if r.get("note") else ""),
            detail)]

    if req == "gated":
        if not ok:
            return []
        return [Finding(
            "GATE_OPEN", "warning", name, goal,
            f"GATED route {where} IS walkable, and the author declared it "
            f"should not be yet (gate {r['gate']!r}). Either the gate has "
            f"opened by accident, or the declaration is stale"
            + (f". Author's note: {r['note']}" if r.get("note") else ""),
            dict(detail, gate=r["gate"]))]

    # optional: reported, never failed.
    return [Finding(
        "ROUTE_OPTIONAL", "info", name, goal,
        f"optional route {where} is "
        f"{'walkable' if ok else 'NOT walkable'}"
        + (f". Author's note: {r['note']}" if r.get("note") else ""),
        detail)]


def _implicit_check(m: dict, ts: dict, grid, maps: list) -> list:
    """No declared routes: every exit must be reachable from every start.

    This is MAP-0's check widened to entrances. A map entered through a door
    and then unable to reach its own way out is a trap, and a spawn-only flood
    cannot see it -- the spawn may be in a region the arriving player never
    stands in.
    """
    from .validate import Finding, walkable_at
    name, out = m.get("name"), []
    trans = m.get("transitions") or []
    if not trans:
        return out

    starts = []
    if m.get("spawn"):
        starts.append(("spawn", tuple(m["spawn"])))
    for e in entrances(name, maps):
        starts.append((f"entrance from {e['from_map']}[{e['index']}]",
                       e["cell"]))
    if not starts:
        return out

    for slabel, start in starts:
        if not walkable_at(ts, grid, *start):
            continue            # BLOCKED_SPAWN / TRANSITION_ENTER_BLOCKED own it
        flood = reachable_from(ts, grid, start)
        for i, t in enumerate(trans):
            at = t.get("at")
            if not (isinstance(at, list) and len(at) == 2):
                continue
            cell = (at[0], at[1])
            if cell in flood:
                continue
            out.append(Finding(
                "ROUTE_UNREACHABLE", "error", name, cell,
                f"exit {i} to {t.get('to')!r} cannot be walked to from "
                f"{slabel} ({start[0]},{start[1]}). {len(flood)} metatiles are "
                f"reachable from there; this exit is not. If the exit is "
                f"unreachable BY DESIGN, declare it in $editor.routes with "
                f'requirement "gated" and a gate name',
                {"implicit": True, "start": list(start),
                 "start_label": slabel, "goal": list(cell),
                 "destination": t.get("to"), "reachable_cells": len(flood),
                 "requirement": "required",
                 "goal_blocked": not walkable_at(ts, grid, *cell),
                 "start_blocked": False}))   # a blocked start was skipped above
    return out


def check_set(maps: list, ts: dict, grids: dict) -> list:
    out = []
    for m in maps:
        out += check_map(m, ts, grids.get(m.get("name")) or [], maps)
    return out


# ---------------------------------------------------------------- report --

def route_table(maps: list, ts: dict, grids: dict) -> list:
    """Every declared route with its verdict, for a report rather than a gate."""
    from . import periods
    rows = []
    for m in maps:
        name = m.get("name")
        grid = grids.get(name) or []
        if not grid:
            continue
        try:
            routes, marks = declared_routes(m), periods.landmarks(m)
        except (RouteError, periods.PeriodError):
            continue
        for r in routes:
            # A ROUTE WITH NO START IS STILL A ROW. Dropping it silently was
            # what the first version did, and it meant a designer who had not
            # placed the player yet saw a SHORTER route table rather than a
            # reason -- the readiness review has to keep showing the route, and
            # separately show why it cannot be judged.
            if r["from"] == "spawn" and not m.get("spawn"):
                rows.append({
                    "map": name, "route": r["_index"],
                    "requirement": r["requirement"], "gate": r.get("gate"),
                    "from": "the starting position (UNASSIGNED)",
                    "from_cell": None,
                    "to": str(r.get("to")), "to_cell": None,
                    "reachable": None, "steps": None,
                    "unassigned_start": True,
                    "note": r.get("note"),
                })
                continue
            try:
                starts = resolve_from(r["from"], m, maps)
                goals = resolve_to(r["to"], m, marks)
            except RouteError:
                continue
            for slabel, start in starts:
                flood = reachable_from(ts, grid, start)
                for glabel, goal in goals:
                    path = path_between(ts, grid, start, goal)
                    rows.append({
                        "map": name, "route": r["_index"],
                        "requirement": r["requirement"],
                        "gate": r.get("gate"),
                        "from": slabel, "from_cell": list(start),
                        "to": glabel, "to_cell": list(goal),
                        "reachable": goal in flood,
                        "steps": max(0, len(path) - 1) if path else None,
                        "note": r.get("note", ""),
                    })
    return rows


def format_route_table(rows: list) -> str:
    if not rows:
        return "  no map declares $editor.routes"
    out = [f"  {'map':<14} {'requirement':<11} {'from':<30} {'to':<26} "
           f"{'walk':>5}  verdict"]
    for r in rows:
        if r["requirement"] == "required":
            verdict = "OK" if r["reachable"] else "UNREACHABLE -- FAIL"
        elif r["requirement"] == "gated":
            verdict = (f"GATE OPEN -- warn ({r['gate']})" if r["reachable"]
                       else f"closed as declared ({r['gate']})")
        else:
            verdict = "walkable" if r["reachable"] else "not walkable"
        steps = "-" if r["steps"] is None else str(r["steps"])
        out.append(f"  {r['map']:<14} {r['requirement']:<11} {r['from']:<30} "
                   f"{r['to']:<26} {steps:>5}  {verdict}")
    return "\n".join(out)
