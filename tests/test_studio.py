#!/usr/bin/env python3
"""MAP-3 Rev 2 tests: the session, the service and its security boundary.

    python3 tests/test_studio.py --engine ~/workplace/jrpg-engine

NO BROWSER HERE. These exercise `nesmap.session` and `nesmap.studio.server`
directly, which is the point of keeping the decisions out of the front end: the
whole editing workflow, every refusal and the whole HTTP boundary can be tested
without a display. `tools/studio_checks.py` is the companion that drives a real
Firefox and checks that the front end is wired to all of this.

Separate from the MAP-0/1/2/3 suites, all retained, so "new checks" stays a
number anyone can read off.
"""

from __future__ import annotations

import argparse
import http.client
import json
import pathlib
import shutil
import socket
import sys
import tempfile
import threading
import urllib.error
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from nesmap import compiler, engineio, export, session as session_mod
from nesmap.studio import server as server_mod
from test_toolkit import eq, ok, raises                      # noqa: E402

TESTS = []


def test(fn):
    TESTS.append(fn)
    return fn


class Ctx:
    def __init__(self, engine_path, repo):
        self.repo = repo
        self.engine_path = engine_path
        self.engine = compiler.EngineRef.discover(engine_path)

    def project(self, tmp, name="project") -> pathlib.Path:
        """A fresh, fully MATERIALIZED copy of the art fixture.

        Materialized, not linked: a test that saves must not be able to reach
        the engine checkout or the fixture whatever it does.
        """
        out = pathlib.Path(tmp) / name
        export.materialize(self.repo / "fixtures" / "watermill-art", out)
        return out

    def session(self, tmp, **kw) -> session_mod.Session:
        return session_mod.Session(self.project(tmp), self.engine,
                                   draft_root=pathlib.Path(tmp) / "drafts",
                                   **kw)


# ============================================================ the session ===

@test
def the_session_opens_without_importing_tkinter(ctx):
    """Studio must start on a host with no Tk and no display."""
    tk = [m for m in sys.modules if m.split(".")[0] in ("tkinter", "Tkinter")]
    eq(tk, [], "a Studio import pulled in Tk")


@test
def a_fresh_session_is_clean_and_knows_the_whole_set(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        eq(s.state, "clean", "a freshly opened project is clean")
        eq(len(s.maps), 4, "the fixture's four maps")
        eq(s.dirty, False, "nothing is dirty before an edit")
        snap = s.snapshot()
        eq(snap["map"]["name"], "watermill_i", "the first map is open")
        eq([snap["map"]["width"], snap["map"]["height"]], [32, 24], "its size")
        ok(snap["viewport"] == [16, 15],
           f"the engine's screen is 16x15 metatiles, got {snap['viewport']}")
        ok(snap["palette"], "the legend is offered as a palette")
        ok(snap["capacity"]["tiles"]["cap"] == 128,
           "the EFFECTIVE tile cap is 128, not the declared 256")


@test
def a_stroke_paints_and_reports_what_changed(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.set_brush("#")
        before = s.doc.map["rows"][16]
        r = s.stroke([[2, 16], [3, 16], [4, 16], [5, 16]])
        eq(r["changed"], 4, "four cells changed")
        eq(s.doc.map["rows"][16][2:6], "####", "the cells are path now")
        eq(s.doc.map["rows"][16][6:], before[6:], "nothing else moved")
        eq(s.state, "dirty", "the session is dirty")
        eq(len(s.history.entries()), 1, "ONE undo step for the whole stroke")


@test
def painting_the_brush_over_itself_changes_nothing(ctx):
    """A gesture with no effect must say so rather than invent an undo step."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.set_brush("#")
        r = s.stroke([[2, 12], [3, 12]])     # row 12 is already path
        eq(r["changed"], 0, "no cell changed")
        eq(s.dirty, False, "and the project is still clean")
        eq(s.history.entries(), [], "no undo step was recorded")


@test
def a_fill_is_seeded_at_the_clicked_cell(ctx):
    """D10. MAP-2's fill flooded from (0,0) whatever was clicked."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.set_brush(",")
        s.fill([6, 12])
        row = s.doc.map["rows"][12]
        eq(row[1:14], "," * 13, "the connected run west of the river filled")
        eq(row[14:18], "HHHH", "the bridge stopped it")
        eq(row[18:25], "#" * 7, "the eastern path is untouched")
        eq(row[0], ".", "it did not leak into the grass")


@test
def a_paste_over_the_edge_is_clipped_and_counted(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.select([21, 8], [23, 9])
        c = s.copy()
        eq([c["width"], c["height"]], [3, 2], "a 3x2 clip")
        r = s.paste([30, 23])
        ok(r["clipped"] > 0, "the cells past the edge were clipped")
        eq(len(s.doc.map["rows"][23]), 32, "the map did not grow")
        eq(len(s.doc.map["rows"]), 24, "and did not gain a row")


# ------------------------------------------- the multi-period data path ---

@test
def switching_maps_keeps_the_edits(ctx):
    """The defect this fixed: open_map reloaded from disk and dropped them."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.set_brush("#")
        s.stroke([[2, 16], [3, 16]])
        eq(s.doc.map["rows"][16][2:4], "##", "period I was painted")

        s.open_map("watermill_ii")
        eq(s.doc.map["rows"][16][2:4], "..",
           "period II shows its own rows, not period I's")
        s.set_brush(",")
        s.stroke([[4, 20], [5, 20]])

        s.open_map("watermill_i")
        eq(s.doc.map["rows"][16][2:4], "##",
           "period I's edit SURVIVED the round trip")
        eq(sorted(d.name for d in s.edited_documents()),
           ["watermill_i", "watermill_ii"], "both are reported as edited")
        eq(s.snapshot()["dirty"]["maps"],
           ["watermill_i", "watermill_ii"], "and the snapshot says so")


@test
def a_save_writes_every_edited_period(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        root = s.root
        s.set_brush("#")
        s.stroke([[2, 16], [3, 16]])
        s.open_map("watermill_ii")
        s.set_brush(",")
        s.stroke([[4, 20], [5, 20]])
        third = export.tree_hashes(root)["maps/watermill_iii.json"]

        res = s.save()
        ok(res["ok"], f"the save was refused: {res}")
        one = json.loads((root / "maps" / "watermill_i.json").read_text())
        two = json.loads((root / "maps" / "watermill_ii.json").read_text())
        eq(one["rows"][16][2:4], "##", "period I is on disk")
        eq(two["rows"][20][4:6], ",,", "period II is on disk TOO")
        eq(export.tree_hashes(root)["maps/watermill_iii.json"], third,
           "the period nobody edited is byte-identical")
        eq(s.dirty, False, "the session is clean after the save")
        eq(s.history.entries(), [], "the undo timeline was cleared")


@test
def undo_follows_the_scope_to_the_kept_document(ctx):
    """An edit's closures mutate the object they were made from."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.set_brush("#")
        s.stroke([[2, 16], [3, 16]])
        s.open_map("watermill_ii")
        s.undo()
        eq(s.doc.name, "watermill_i", "the view followed the undone edit")
        eq(s.doc.map["rows"][16][2:4], "..", "and the undo is VISIBLE")
        eq(s.dirty, False, "nothing is dirty any more")


# ----------------------------------------------------- the initial view ---

@test
def the_initial_view_snaps_and_stays_inside_the_map(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        r = s.move_viewport([4, 6])
        eq(r["init_view"], [4, 6], "an even origin is accepted")
        # The message has to explain the hardware reason, not just refuse.
        raises(session_mod.SessionError, lambda: s.move_viewport([5, 6]),
               "even boundary")
        raises(session_mod.SessionError, lambda: s.move_viewport([24, 6]),
               "falls outside")
        raises(session_mod.SessionError, lambda: s.move_viewport([0, 12]),
               "falls outside")
        eq(s.doc.map["init_view"], [4, 6], "the refusals changed nothing")


# ------------------------------------------------------ refusal and risk ---

@test
def a_broken_required_route_refuses_the_save_and_writes_nothing(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        before = export.tree_hashes(s.root)
        s.set_brush("Z")                      # stone_wall: solid
        bridge = [[x, 12] for x in range(14, 18)]
        s.stroke(bridge)
        res = s.save()
        eq(res["ok"], False, "walling the bridge must be refused")
        ok("valid" in res["by"] or "route" in " ".join(res["errors"]).lower(),
           f"the refusal names its reason: {res['by']} / {res['errors'][:2]}")
        eq(export.tree_hashes(s.root), before,
           "the live project is BYTE-IDENTICAL after the refusal")
        eq(s.state, "failed", "and the state says so")
        eq(s.dirty, True, "the edits are still open")


@test
def a_draft_is_written_outside_the_project_and_labelled(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        before = export.tree_hashes(s.root)
        s.set_brush("Z")
        s.stroke([[x, 12] for x in range(14, 18)])
        d = s.save_draft()
        out = pathlib.Path(d["path"])
        ok(out.is_dir(), "the draft exists")
        ok(s.root not in out.parents and out != s.root,
           f"the draft {out} is outside the live project {s.root}")
        ok((out / "DRAFT-NOT-A-PROJECT.md").is_file(),
           "it says plainly that it is not a project")
        ok(d["errors"] > 0, "it records why it was not a live export")
        eq(export.tree_hashes(s.root), before,
           "the live project is byte-identical")
        eq(s.state, "draft", "the state distinguishes a draft from a save")


@test
def a_stale_revision_is_refused_before_anything_is_touched(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.set_brush("#")
        stale = s.revision
        s.stroke([[2, 16]])
        rows = list(s.doc.map["rows"])
        raises(session_mod.StaleWrite,
               lambda: s.stroke([[9, 9]], revision=stale),
               "the project is now at")
        eq(list(s.doc.map["rows"]), rows, "and it changed nothing")
        r = s.stroke([[9, 9]], revision=s.revision)
        eq(r["changed"], 1, "the same write succeeds against the current one")


@test
def the_universal_backdrop_is_applied_to_all_four_palettes(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        r = s.set_palette_colour(1, 0, "0F")
        eq(sorted(r["applied_to"]), [0, 1, 2, 3],
           "entry 0 is shared by every background palette")
        got = [p["colours"][0] for p in s.tileset["palettes"]]
        eq(got, ["0F"] * 4, "all four now hold it")
        eq(len(s.history.entries()), 1, "and it is ONE undo step")


@test
def a_local_copy_changes_only_the_periods_it_was_asked_for(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        plan = s.plan_variant("bank_dry", ["watermill_iii"], "_weathered")
        eq(plan["plan"]["new_tile"], "bank_dry_weathered", "the plan names it")
        eq(plan["problems"], [], "and it fits")
        r = s.apply_variant("bank_dry", ["watermill_iii"], "_weathered")
        usage = s.tile_usage()
        eq(sorted(usage["bank_dry_weathered"]["cells"]), ["watermill_iii"],
           "only the chosen period uses the local copy")
        ok("watermill_iii" not in usage["bank_dry"]["cells"],
           "and it no longer uses the shared tile")
        ok("watermill_i" in usage["bank_dry"]["cells"],
           "which the other periods still do")
        eq(sorted(r["untouched_maps"]), ["watermill_i", "watermill_ii"],
           "and Studio can name the periods left on the shared art "
           "(mill_interior does not use this tile at all)")


@test
def the_ledger_agrees_with_the_compiler_after_a_studio_save(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.set_brush("#")
        s.stroke([[2, 16], [3, 16], [4, 16]])
        res = s.save()
        ok(res["ok"], f"the save was refused: {res}")
        ledger = dict(s.ledger())
        out = pathlib.Path(tmp) / "compiled"
        got = compiler.compile_resources(ctx.engine, s.root, out)
        ok(got["ok"], (got.get("stderr") or "")[-300:])
        cross = compiler.cross_check_ledger(got["stdout"], ledger)
        ok(cross["agrees"], "; ".join(cross["problems"]))


# ============================================================ the service ===

class Serving:
    """A Studio bound to a free loopback port, serving in a thread."""

    def __init__(self, ctx, tmp):
        self.srv, self.studio, self.url = server_mod.build(
            ctx.project(tmp), ctx.engine_path,
            draft_root=pathlib.Path(tmp) / "drafts")
        self.thread = threading.Thread(target=self.srv.serve_forever,
                                       daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.srv.shutdown()
        self.srv.server_close()

    # -- raw requests, so the boundary is tested and not just the client --
    def request(self, method, path, body=None, headers=None, host=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.studio.port,
                                          timeout=10)
        h = dict(headers or {})
        if host:
            h["Host"] = host
        payload = json.dumps(body).encode() if body is not None else None
        if payload is not None:
            h.setdefault("Content-Type", "application/json")
        conn.request(method, path, payload, h)
        res = conn.getresponse()
        raw = res.read()
        conn.close()
        try:
            return res.status, json.loads(raw)
        except json.JSONDecodeError:
            return res.status, raw

    def post(self, route, body=None, token=True, **kw):
        h = {"X-Studio-Token": self.studio.token} if token else {}
        h.update(kw.pop("headers", {}))
        return self.request("POST", "/api/" + route, body or {}, h, **kw)


@test
def the_service_binds_loopback_only(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        with Serving(ctx, tmp) as sv:
            host, port = sv.srv.server_address[:2]
            eq(host, "127.0.0.1", "the bind address is loopback")
            ok(sv.url.startswith("http://127.0.0.1:"), sv.url)
            # Nothing is listening on any other local address.
            lan = socket.socket()
            lan.settimeout(1)
            try:
                reachable = lan.connect_ex((socket.gethostname(), port)) == 0
            except OSError:
                reachable = False
            finally:
                lan.close()
            eq(reachable, False,
               "the port must not answer on this host's own LAN name")


@test
def a_rebinding_host_header_is_refused(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        with Serving(ctx, tmp) as sv:
            status, _ = sv.request("GET", "/", host="attacker.test")
            eq(status, 403, "a non-loopback Host is refused")
            status, _ = sv.request("GET", "/",
                                   host=f"127.0.0.1:{sv.studio.port + 1}")
            eq(status, 403, "so is a loopback name on the wrong port")
            status, _ = sv.request("GET", "/",
                                   host=f"127.0.0.1:{sv.studio.port}")
            eq(status, 200, "the real one is served")


@test
def a_foreign_origin_is_refused(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        with Serving(ctx, tmp) as sv:
            status, _ = sv.post("undo", headers={"Origin": "https://evil.test"})
            eq(status, 403, "a cross-origin mutation is refused")
            status, _ = sv.post(
                "undo", headers={"Origin": f"http://127.0.0.1:{sv.studio.port}"})
            eq(status, 200, "the page's own origin is accepted")


@test
def mutations_require_the_session_token(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        with Serving(ctx, tmp) as sv:
            status, body = sv.post("undo", token=False)
            eq(status, 403, "no token, no mutation")
            ok("token" in body["error"], body["error"])
            status, _ = sv.post("undo", headers={"X-Studio-Token": "guess"})
            eq(status, 403, "a wrong token is no better")
            status, _ = sv.post("undo")
            eq(status, 200, "the real token works")
            # Reads do not mutate, so they do not need it.
            status, _ = sv.request("GET", "/api/state")
            eq(status, 200, "state is readable without a token")


@test
def the_token_is_only_ever_in_the_page(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        with Serving(ctx, tmp) as sv:
            _, html = sv.request("GET", "/")
            text = html.decode() if isinstance(html, bytes) else json.dumps(html)
            ok(sv.studio.token in text, "the page carries the token")
            ok("__STUDIO_TOKEN__" not in text, "the placeholder was replaced")
            _, info = sv.request("GET", "/api/info")
            ok(sv.studio.token not in json.dumps(info),
               "and no API response leaks it")
            _, js = sv.request("GET", "/studio.js")
            ok(sv.studio.token not in js.decode(),
               "nor does the static JavaScript")


@test
def no_client_path_reaches_the_filesystem(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        with Serving(ctx, tmp) as sv:
            for path in ("/../../../etc/passwd",
                         "/%2e%2e/%2e%2e/etc/passwd",
                         "/....//etc/passwd",
                         "/studio.js/../../../../etc/passwd",
                         "/..%2f..%2fetc%2fpasswd"):
                status, _ = sv.request("GET", path)
                ok(status == 404,
                   f"{path} must be a 404, got {status}")
            status, _ = sv.request("GET", "/studio.css")
            eq(status, 200, "a real asset is still served")


@test
def resources_are_named_by_validated_identifier(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        with Serving(ctx, tmp) as sv:
            for bad in ("../../etc/passwd", "a/b", "name with spaces",
                        "x" * 65, "", None, 5, {"map": 1}):
                status, _ = sv.post("open_map", {"map": bad})
                ok(status == 400, f"open_map({bad!r}) must be refused, "
                                  f"got {status}")
            status, body = sv.post("open_map", {"map": "no_such_map"})
            eq(status, 400, "a well-formed name that is not in the project")
            ok("this project has" in body["error"], body["error"])
            status, _ = sv.post("open_map", {"map": "watermill_ii"})
            eq(status, 200, "a real one opens")


@test
def there_is_no_route_that_takes_a_path_or_a_command(ctx):
    """The API surface is fixed. Nothing in it names a file or a program."""
    source = (pathlib.Path(server_mod.__file__)).read_text()
    for bad in ("subprocess", "os.system", "eval(", "exec(", "shell=True"):
        ok(bad not in source, f"the service must not contain {bad!r}")
    routes = sorted(set(
        line.split('route == "')[1].split('"')[0]
        for line in source.splitlines() if 'route == "' in line))
    ok(len(routes) > 20, f"only {len(routes)} routes found -- parse failure?")
    for r in routes:
        ok(r.replace("_", "").isalnum(), f"route {r!r} is not a plain name")


@test
def an_unknown_route_is_a_404_not_a_crash(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        with Serving(ctx, tmp) as sv:
            status, _ = sv.post("not_a_route")
            eq(status, 404, "an unknown route")
            status, _ = sv.request(
                "POST", "/api/../../etc", {},
                {"X-Studio-Token": sv.studio.token})
            ok(status == 404, f"a path-shaped route, got {status}")


@test
def a_malformed_or_oversized_body_is_refused(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        with Serving(ctx, tmp) as sv:
            conn = http.client.HTTPConnection("127.0.0.1", sv.studio.port,
                                              timeout=10)
            conn.request("POST", "/api/undo", b"{not json",
                         {"X-Studio-Token": sv.studio.token,
                          "Content-Type": "application/json"})
            eq(conn.getresponse().status, 400, "malformed JSON")
            conn.close()
            status, _ = sv.post("undo", body=[1, 2, 3])
            eq(status, 400, "a body that is not an object")
            conn = http.client.HTTPConnection("127.0.0.1", sv.studio.port,
                                              timeout=10)
            conn.putrequest("POST", "/api/undo")
            conn.putheader("X-Studio-Token", sv.studio.token)
            conn.putheader("Content-Length", str(server_mod.MAX_BODY + 1))
            conn.endheaders()
            try:
                eq(conn.getresponse().status, 413, "an oversized body")
            finally:
                conn.close()


@test
def every_mutation_answers_with_the_new_state(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        with Serving(ctx, tmp) as sv:
            status, body = sv.post("brush", {"char": "#", "rows": False})
            eq(status, 200, "the brush was set")
            ok("state" in body, "the answer carries the new state")
            eq(body["state"]["brush"], "#", "already showing the change")
            eq(body["state"]["map"]["rows"], None,
               "a call that cannot change cells omits them")
            status, body = sv.post("stroke", {"points": [[2, 16], [3, 16]]})
            eq(body["data"]["changed"], 2, "two cells")
            ok(body["state"]["map"]["rows"] is not None,
               "a call that CAN change cells carries them")
            eq(body["state"]["map"]["rows"][16][2:4], "##", "and they changed")


@test
def a_stale_write_over_http_is_a_409(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        with Serving(ctx, tmp) as sv:
            _, body = sv.post("brush", {"char": "#"})
            rev = body["state"]["map"]["revision"]
            sv.post("stroke", {"points": [[2, 16]]})
            status, body = sv.post("stroke",
                                   {"points": [[9, 9]], "revision": rev})
            eq(status, 409, "a superseded revision is a conflict")
            eq(body["stale"], True, "and it is marked as staleness")
            ok(body["revision"], "the current revision is offered back")


@test
def the_responses_carry_the_headers_a_local_tool_should(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        with Serving(ctx, tmp) as sv:
            conn = http.client.HTTPConnection("127.0.0.1", sv.studio.port,
                                              timeout=10)
            conn.request("GET", "/")
            res = conn.getresponse()
            res.read()
            eq(res.getheader("X-Content-Type-Options"), "nosniff", "no sniffing")
            eq(res.getheader("X-Frame-Options"), "DENY", "no framing")
            eq(res.getheader("Cache-Control"), "no-store", "no caching")
            eq(res.getheader("Referrer-Policy"), "no-referrer", "no referrer")
            conn.close()


@test
def the_front_end_fetches_nothing_from_a_network(ctx):
    """Bundled locally: no CDN, no font service, no analytics."""
    static = pathlib.Path(server_mod.STATIC)
    # EVERY TEXT FILE, at any depth. `static/art/` arrived with MAP-5-R1 and
    # holds a PNG and a provenance note; iterating one level and calling
    # read_text on whatever turned up broke the moment a subdirectory existed.
    for f in sorted(static.rglob("*")):
        if not f.is_file() or f.suffix.lower() in (".png", ".jpg", ".gif",
                                                   ".wav", ".mp3", ".ogg"):
            continue
        text = f.read_text()
        for bad in ("http://", "https://", "//cdn", "googleapis",
                    "unpkg", "jsdelivr", "cdnjs"):
            ok(bad not in text,
               f"{f.name} references {bad!r} -- it must be self-contained")
        ok("integrity=" not in text, f"{f.name} expects a remote asset")
    html = (static / "index.html").read_text()
    for src in ("/studio.css", "/studio.js"):
        ok(src in html, f"{src} is served from this origin")


@test
def the_service_states_what_it_does_and_does_not_allow(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        with Serving(ctx, tmp) as sv:
            _, body = sv.request("GET", "/api/info")
            sec = body["data"]["security"]
            ok("loopback" in sec["bind"], sec["bind"])
            ok("token" in sec["mutations"], sec["mutations"])
            ok("disabled" in sec["cross_tree_writes"],
               "cross-tree writes are declared disabled -- D9 is open")
            ok("no outbound request" in body["data"]["offline"],
               body["data"]["offline"])


@test
def cross_tree_writes_are_not_reachable_from_the_session(ctx):
    """D9. `shared_policy` is only ever refuse or localize."""
    source = pathlib.Path(session_mod.__file__).read_text()
    ok('shared_policy="localize" if localize else "refuse"' in source,
       "the only two policies Studio can ask for")
    ok("allow_cross_tree_follow" not in source,
       "Studio must not be able to pass the cross-tree escape hatch")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="~/workplace/jrpg-engine")
    ap.add_argument("--only")
    a = ap.parse_args()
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
