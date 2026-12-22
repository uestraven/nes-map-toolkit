"""The local Studio service: static front end plus a project API, over loopback.

THE SECURITY BOUNDARY, STATED FIRST BECAUSE IT IS THE POINT. This is a local
tool, and a local tool that opens an HTTP port is a local tool that a web page
in another tab can reach. So:

  * it binds to **loopback only** -- `127.0.0.1`, never `0.0.0.0`;
  * every request's **Host header** must be a loopback name on the port we
    actually bound, which is what stops DNS rebinding from turning a public
    name into a pointer at this process;
  * every request's **Origin**, when present, must be this server;
  * every **mutation** carries a per-session token that is minted at startup
    and handed to the page in the HTML, so another origin cannot forge one even
    if it guesses the port;
  * **no path comes from the client.** Resources are named by validated
    identifiers -- a map name that must already be in the project, a tile name
    that must already be in the sheet -- and every file operation is confined
    to the authorized project root. There is no "open this path" route and no
    shell.
  * the compiler is invoked through `nesmap.compiler` with **fixed arguments**;
    nothing the client sends reaches a command line.

NO THIRD-PARTY PACKAGES, and nothing is fetched at runtime. The front end is
served from `static/` on disk, so ordinary editing works with the network cable
out once the repository is in place.
"""

from __future__ import annotations

import http.server
import json
import mimetypes
import os
import pathlib
import re
import secrets
import socket
import socketserver
import threading
import time
import traceback
import urllib.parse

from .. import (compiler, plans as plans_mod, proposal as proposal_mod,
                project as project_mod, session as session_mod,
                validate as validate_mod)

STATIC = pathlib.Path(__file__).resolve().parent / "static"

#: The repository root. Project creation is confined to approved roots under
#: it; see `project.within_approved_root`.
ROOT = pathlib.Path(__file__).resolve().parent.parent.parent

#: WHERE A NEW PROJECT'S STARTER RESOURCES COME FROM, chosen by the service and
#: never by the client. A client that could name this directory could name any
#: directory, and the answer would be a copy of it.
STARTER_RESOURCES = ROOT / "fixtures" / "watermill-art"

#: Host headers we will answer to. A request arriving with anything else is
#: refused: the only legitimate way to reach this process is by loopback, and a
#: public DNS name resolving here is the rebinding attack.
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "[::1]", "::1")

#: An identifier the client may send. Deliberately narrow: map names, tile
#: names and metatile names in this project are all of this shape, and
#: anything that is not cannot be a path, a glob or an argument.
SAFE_ID = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")

MAX_BODY = 4 * 1024 * 1024


class ApiError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def check_id(value, what="identifier") -> str:
    if not isinstance(value, str) or not SAFE_ID.match(value):
        raise ApiError(f"{what} {value!r} is not a valid identifier")
    return value


#: A DISPLAY NAME a designer typed. Not an identifier: the identifier is
#: derived from it by `project.safe_identifier`, which is the only thing that
#: ever reaches a filename. Letters, digits, spaces and a few separators --
#: enough for "Watermill Village" and not enough for a path.
SAFE_DISPLAY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._'-]{0,63}$")


def _display_name(value, what="name") -> str:
    if not isinstance(value, str) or not SAFE_DISPLAY.match(value.strip()):
        raise ApiError(
            f"{what} {value!r} is not a usable name. Use letters, digits, "
            f"spaces, and . _ - or an apostrophe, up to 64 characters.")
    return value.strip()


#: A LOCAL MEDIA PATH, relative, inside the project. Narrow on purpose: the
#: value is stored in a project file and fetched by the browser, so anything
#: that could escape the project or name a remote host is refused here.
SAFE_MEDIA = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./ -]{0,119}$")


def _music_path(value):
    if value in (None, ""):
        return None
    if not isinstance(value, str) or not SAFE_MEDIA.match(value) \
            or ".." in value or value.startswith("/"):
        raise ApiError(
            f"{value!r} is not a usable local path. Use a relative path "
            f"inside the project, such as audio/village.wav -- Studio will "
            f"not reach outside the project or fetch anything remote.")
    return value


def check_cell(value, what="cell") -> list:
    if (not isinstance(value, (list, tuple)) or len(value) != 2
            or not all(isinstance(v, int) for v in value)):
        raise ApiError(f"{what} {value!r} must be [x, y] integers")
    return [int(value[0]), int(value[1])]


def check_rect(value, what="selection") -> list:
    """A rectangle as [x0, y0, x1, y1], whole numbers, bounded.

    The bound is the one the map format can express at all; the session checks
    it against the real map, because that is the thing that knows how big it
    is.
    """
    if (not isinstance(value, (list, tuple)) or len(value) != 4
            or not all(isinstance(v, int) and not isinstance(v, bool)
                       for v in value)):
        raise ApiError(f"{what} {value!r} must be [x0, y0, x1, y1] integers")
    if any(v < 0 or v > 1024 for v in value):
        raise ApiError(f"{what} {value!r} is out of range")
    return [int(v) for v in value]


def _free_text(value, what="text") -> str:
    """The designer's OWN words, carried into a prompt and nowhere else.

    Bounded and stripped of control characters. It is never interpreted, never
    executed, and never used to build a path -- it goes into a text block the
    designer reads before copying it anywhere.
    """
    if value in (None, ""):
        return ""
    if not isinstance(value, str):
        raise ApiError(f"{what} must be text")
    if len(value) > 4000:
        raise ApiError(f"{what} is {len(value)} characters; the limit is 4000")
    return "".join(ch for ch in value if ch == "\n" or ch >= " ")


def _revision(value) -> str:
    """A revision the page read back from Studio: 16 hex characters, or none."""
    if value in (None, ""):
        return None
    if not isinstance(value, str) or not re.match(r"^[0-9a-f]{16}$", value):
        raise ApiError(f"{value!r} is not a revision this build issues")
    return value


def _proposal_text(value) -> str:
    """Pasted JSON. Bounded HERE, before the parser sees it."""
    if not isinstance(value, str) or not value.strip():
        raise ApiError("paste the proposal JSON into the box first")
    if len(value) > proposal_mod.LIMITS["max_bytes"]:
        raise ApiError(
            f"that is {len(value)} characters; the limit is "
            f"{proposal_mod.LIMITS['max_bytes']}")
    return value


def _proposal_path(project, value) -> pathlib.Path:
    """A proposal file, from inside the open project and nowhere else.

    THE SAME CONFINEMENT THE PREVIEW AUDIO ROUTE USES, for the same reason: a
    path from the page is a path from outside, and the project directory is the
    only place Studio may read one from.
    """
    if not isinstance(value, str) or not value:
        raise ApiError("which file?")
    if not re.match(r"^[A-Za-z0-9_][A-Za-z0-9_./ -]{0,119}$", value) \
            or ".." in value:
        raise ApiError(
            f"{value!r} is not a usable local path. Use a relative path inside "
            f"the project, such as proposals/village.json")
    root = pathlib.Path(project).resolve()
    target = (root / value).resolve()
    try:
        target.relative_to(root)
    except ValueError:
        raise ApiError("that path is outside the open project") from None
    if target.suffix.lower() != ".json":
        raise ApiError("a proposal is a .json file")
    return target


class Studio:
    """One project, one session, one token. The service's whole state."""

    def __init__(self, project, engine, draft_root=None):
        self.project = pathlib.Path(project).resolve()
        self.engine = engine
        self.token = secrets.token_urlsafe(24)
        self.started = time.time()
        self.lock = threading.RLock()
        self.session = session_mod.Session(self.project, engine, draft_root)
        #: The project named on the command line. Always openable, whatever
        #: root it lives in -- the launcher is trusted and the page is not.
        self.launch_project = self.project
        #: WHERE NEW PROJECTS GO, as a repository root. Overridable so the
        #: qualification suite can point it at `build/` -- an automated run
        #: must not leave work in `projects/`, where authored work lives.
        self.projects_root = ROOT
        self.draft_root = draft_root
        #: Where `--rules` and `--presets` came from, so a project opened later
        #: in the same session gets the same automation the launcher chose.
        #: THE PAGE NEVER NAMES A RULE FILE; a client that could would be
        #: choosing which file the service reads.
        self.rules_path = None
        self.presets_path = None
        self.port = None
        #: Ordering number for answered calls. See `handle_with_state`.
        self.seq = 0

    # ------------------------------------------------- whole projects --

    def _bind(self, root):
        """Point this service at `root`. The rules the LAUNCHER chose follow.

        A new Session is built rather than the old one mutated: a session owns
        its documents, its history and its undo closures, and carrying any of
        those across a project boundary is how one project's undo ends up
        editing another's map.
        """
        session = session_mod.Session(pathlib.Path(root).resolve(),
                                      self.engine, self.draft_root)
        if self.rules_path and pathlib.Path(self.rules_path).is_file():
            session.load_rules(self.rules_path)
        if self.presets_path and pathlib.Path(self.presets_path).is_file():
            session.load_presets(self.presets_path)
        self.session = session
        self.project = pathlib.Path(root).resolve()
        return session

    def open_project(self, root, force=False) -> dict:
        """Switch to another project. REFUSES over unsaved work by default.

        `force` means the designer answered the question Studio asked -- it is
        never assumed, and it is never the default, because the thing on the
        other side of it is somebody's afternoon.
        """
        # THE CLIENT SENDS AN IDENTIFIER, NOT A PATH, and this is where it
        # becomes one: the approved roots first, then the project the launcher
        # named. A name that matches nothing is refused rather than joined onto
        # the repository root and tried.
        wanted = str(root)
        found = None
        for base in project_mod.project_roots(self.projects_root):
            candidate = base / wanted
            if (candidate / "maps").is_dir():
                found = candidate
                break
        if found is None and wanted in (self.launch_project.name,
                                        str(self.launch_project)):
            found = self.launch_project
        if found is None:
            raise ApiError(
                f"no project called {wanted!r} in "
                f"{', '.join(project_mod.PROJECT_ROOTS)}, and it is not the "
                f"project Studio was launched with")
        root = found
        if (root.resolve() != self.launch_project
                and not project_mod.within_approved_root(self.projects_root,
                                                         root)):
            raise ApiError(
                f"{root} is outside the approved project roots "
                f"({', '.join(project_mod.PROJECT_ROOTS)}) and the project "
                f"Studio was launched with. Studio opens projects from there "
                f"and nowhere else.")
        if not (root / "maps").is_dir():
            raise ApiError(f"{root} is not a Studio project: it has no maps/")
        s = self.session
        if s.dirty and not force:
            unsaved = sorted(d.name for d in s.edited_documents())
            raise ApiError(
                f"there is unsaved work in {self.project.name}: "
                f"{', '.join(unsaved) or 'artwork or legend changes'}. Save "
                f"the project first (Ctrl+S), or say so explicitly and Studio "
                f"will leave it on disk as it was and open the other project "
                f"anyway -- the edits in memory are what would be lost.")
        was = str(self.project)
        self._bind(root)
        self.session.last_message = (
            f"opened {self.session.doc.name} in {root.name}")
        return {"ok": True, "root": str(root), "was": was,
                "open_map": self.session.doc.name,
                "message": self.session.last_message}

    def new_project(self, name, first_map, force=False) -> dict:
        """Create an independent project and open it.

        THE ACTIVE WORKSPACE IS NOT TOUCHED UNTIL THE NEW ONE EXISTS. Creation
        happens in a staging directory and is renamed into place; only then is
        the session re-bound. A refusal -- a name collision, a size that will
        not fit, a link in the way -- leaves the designer exactly where they
        were, which is what Cancel has to mean too.
        """
        s = self.session
        if s.dirty and not force:
            unsaved = sorted(d.name for d in s.edited_documents())
            raise ApiError(
                f"there is unsaved work in {self.project.name}: "
                f"{', '.join(unsaved) or 'artwork or legend changes'}. Save "
                f"it first (Ctrl+S) -- creating a project does not touch this "
                f"one, but Studio will not switch away from unsaved edits "
                f"without being told to.")
        try:
            made = project_mod.create_project(
                self.projects_root, name, STARTER_RESOURCES,
                engine_limits=self.engine.limits(),
                first_map=dict(first_map or {},
                               bank_bytes=self.engine.bank_bytes()))
        except project_mod.ProjectExists as exc:
            raise ApiError(str(exc), 409) from exc
        except project_mod.ProjectError as exc:
            raise ApiError(str(exc)) from exc
        self._bind(made["root"])
        self.session.last_message = (
            f"created {made['display_name']} with its first map "
            f"{made['maps'][0]['display_name'] if made['maps'] else '(none)'}"
            f" -- no characters, no starting position, nothing inherited. "
            f"Press Ctrl+S to keep it.")
        made["open_map"] = self.session.doc.name
        made["message"] = self.session.last_message
        return made

    def handle_with_state(self, route, body) -> tuple:
        """Handle a call and snapshot the result UNDER ONE LOCK, numbered.

        TWO THINGS THAT WERE WRONG TOGETHER. The snapshot used to be taken
        after the lock was released, so two calls in flight at once could each
        answer with the other's state. And because every answer replaces the
        page's whole state, the reply that arrived last won even when it was
        the older one -- two checkboxes toggled in the same tick was enough:
        the second change reached the service and was then overwritten in the
        page by the first one's reply. The number lets the page ignore an
        answer older than one it has already applied.
        """
        with self.lock:
            data = self.handle(route, body)
            self.seq += 1
            return data, self.session.snapshot(
                include_rows=bool(body.get("rows", True))), self.seq

    # ---------------------------------------------------------- routes --
    def handle(self, route, body) -> dict:
        """Dispatch one API call. Every route is a method on the session."""
        s = self.session
        with self.lock:
            if route == "state":
                return s.snapshot(include_rows=bool(body.get("rows", True)))
            if route == "tileset":
                return s.tileset_snapshot()
            if route == "routes":
                return {"routes": s.route_paths(),
                        "note": ("TERRAIN-ONLY reachability: the walk follows "
                                 "metatile collision and nothing else, so a "
                                 "solid NPC in a one-tile gap can still block "
                                 "a route in play.")}
            if route == "issues":
                return {"issues": s.issues()}
            if route == "project_status":
                return s.project_status()
            # ---- MAP-5: connections, doors, characters, planning ---------
            # ---- MAP-5-R1: the live simulator. READERS ONLY. ------------
            if route == "playtest":
                return s.playtest_snapshot()
            if route == "playtest_starts":
                return s.playtest_starts(
                    check_cell(body["at"]) if body.get("at") else None)
            if route == "connections":
                return s.connections(
                    check_id(body["map"], "map") if body.get("map") else None)
            if route == "map_directory":
                return {"maps": s.map_directory()}
            if route == "door_preview":
                return s.door_preview(
                    check_cell(body.get("at")),
                    check_id(body.get("to"), "destination map"),
                    check_cell(body.get("enter")),
                    facing=self._enum(body.get("facing"), "facing",
                                      tuple(validate_mod.FACINGS)),
                    back_at=(check_cell(body["back_at"])
                             if body.get("back_at") else None),
                    back_enter=(check_cell(body["back_enter"])
                                if body.get("back_enter") else None),
                    back_facing=self._enum(body.get("back_facing"), "facing",
                                           tuple(validate_mod.FACINGS)),
                    two_way=body.get("two_way", True) is not False)
            if route == "npc_field_options":
                return s.npc_field_options()
            if route == "planning":
                return s.planning()
            if route == "unresolved_intent":
                return s.unresolved_intent()
            if route == "available_terrain":
                return {"terrain": s.available_terrain()}
            if route == "creation_options":
                return s.creation_options()
            if route == "identifier_preview":
                return s.preview_identifier(body.get("name"))
            if route == "projects":
                return {"projects": project_mod.list_projects(
                            self.projects_root),
                        "roots": list(project_mod.PROJECT_ROOTS),
                        "open": str(self.project),
                        "launched_with": str(self.launch_project)}
            if route == "readiness":
                return s.readiness()
            if route == "spawn_preview":
                return s.spawn_preview(
                    check_cell(body.get("at")) if body.get("at") else None)
            if route == "map_guidance":
                return s.map_guidance(
                    self._span(body.get("width"), allow_zero=True) or 0,
                    self._span(body.get("height"), allow_zero=True) or 0)
            if route == "info":
                return self.info()
            # ---- MAP-6: proposals. READERS -- these write NOTHING -------
            if route == "proposal_brief":
                return s.proposal_brief(
                    selection=(check_rect(body["selection"])
                               if body.get("selection") else None),
                    ask=_free_text(body.get("ask"), "your instructions"))
            if route == "proposal_schema":
                return proposal_mod.schema()
            if route == "proposal_plan":
                return {"plan": s.proposal_plan()}

            # ---- mutations, all of which need the token ----------------
            rev = body.get("revision")

            # ---- MAP-6: importing, choosing and applying a proposal -----
            # IMPORT IS A MUTATION OF THE SESSION, NOT OF THE DOCUMENT. It
            # needs the token because it changes what Apply would do; it
            # writes nothing to the map, the history or any file.
            if route == "proposal_import":
                if body.get("path") is not None:
                    return s.import_proposal(
                        path=_proposal_path(self.project, body.get("path")),
                        selection=(check_rect(body["selection"])
                                   if body.get("selection") else None))
                return s.import_proposal(
                    text=_proposal_text(body.get("text")),
                    selection=(check_rect(body["selection"])
                               if body.get("selection") else None))
            if route == "proposal_choose":
                return s.proposal_choose(
                    enabled=(self._ids(body["enabled"])
                             if body.get("enabled") is not None else None),
                    excluded=(self._cells(body["excluded"])
                              if body.get("excluded") is not None else None))
            if route == "proposal_discard":
                return s.proposal_discard()
            if route == "proposal_apply":
                return s.apply_proposal_plan(
                    enabled=(self._ids(body["enabled"])
                             if body.get("enabled") is not None else None),
                    excluded=(self._cells(body["excluded"])
                              if body.get("excluded") is not None else None),
                    expect_revision=_revision(body.get("expect_revision")),
                    revision=rev)

            # ---- MAP-4-R2: modes, the project save, characters -----------
            if route == "mode":
                return s.set_mode(self._mode(body.get("mode")))
            if route == "save_project":
                return s.save_project(revision=rev)
            if route == "new_project":
                # THE NAME IS A FREE-TEXT DISPLAY NAME and the identifier is
                # derived from it by the toolkit, so no client ever names a
                # directory. The first map's fields go through the same
                # validators as `new_map`.
                fm = body.get("first_map") or {}
                return self.new_project(
                    _display_name(body.get("name")),
                    {"name": _display_name(fm.get("name")),
                     "width": self._span(fm.get("width")),
                     "height": self._span(fm.get("height")),
                     "terrain": (check_id(fm["terrain"], "terrain")
                                 if fm.get("terrain") else None),
                     "kind": self._enum(fm.get("kind"), "kind",
                                        project_mod.MAP_KINDS)
                     if fm.get("kind") else None,
                     "period": self._period(fm.get("period"))},
                    force=bool(body.get("force")))
            if route == "open_project":
                return self.open_project(
                    check_id(body.get("project"), "project"),
                    force=bool(body.get("force")))
            if route == "link_doors":
                return s.link_doors(
                    check_cell(body.get("at")),
                    check_id(body.get("to"), "destination map"),
                    check_cell(body.get("enter")),
                    facing=self._enum(body.get("facing"), "facing",
                                      tuple(validate_mod.FACINGS)),
                    back_at=(check_cell(body["back_at"])
                             if body.get("back_at") else None),
                    back_enter=(check_cell(body["back_enter"])
                                if body.get("back_enter") else None),
                    back_facing=self._enum(body.get("back_facing"), "facing",
                                           tuple(validate_mod.FACINGS)),
                    two_way=body.get("two_way", True) is not False,
                    note=(_display_name(body["note"], "note")
                          if body.get("note") else None),
                    revision=rev)
            if route == "unlink_door":
                return s.unlink_door(
                    self._span(body.get("index"), allow_zero=True),
                    both=body.get("both", True) is not False, revision=rev)
            if route == "set_music":
                # A LOCAL PATH THE DESIGNER TYPED, kept as metadata and never
                # opened by the service. The browser fetches it itself, from
                # the project directory, which is the only place it can reach.
                return s.set_music(
                    _music_path(body.get("path")), revision=rev)
            if route == "add_marker":
                return s.add_marker(
                    self._enum(body.get("kind"), "marker kind",
                               tuple(sorted(plans_mod.MARKER_KINDS))),
                    check_cell(body.get("at")),
                    label=(_display_name(body["label"], "label")
                           if body.get("label") else None),
                    properties=self._properties(body.get("properties")),
                    revision=rev)
            if route == "remove_marker":
                return s.remove_marker(
                    check_cell(body.get("at")),
                    kind=(self._enum(body["kind"], "marker kind",
                                     tuple(sorted(plans_mod.MARKER_KINDS)))
                          if body.get("kind") else None),
                    revision=rev)
            if route == "dialogue_draft":
                return s.set_dialogue_draft(
                    self._span(body.get("interact")),
                    self._dialogue_line(body.get("line")),
                    speaker=(check_id(body["speaker"], "speaker")
                             if body.get("speaker") else None),
                    revision=rev)
            if route == "clear_dialogue":
                return s.clear_dialogue_draft(
                    self._span(body.get("interact")), revision=rev)
            if route == "add_legend":
                return s.add_legend_entry(
                    check_id(body.get("metatile"), "metatile"), revision=rev)
            if route == "set_spawn":
                return s.set_spawn(check_cell(body.get("at")), revision=rev)
            if route == "clear_spawn":
                return s.clear_spawn(revision=rev)
            if route == "new_map":
                # The NAME is a validated identifier and the FILENAME is
                # derived from it by the session, so no client ever names a
                # path. The fill terrain must be a metatile this project's
                # tileset already declares.
                return s.create_map(
                    _display_name(body.get("name")),
                    self._span(body.get("width")),
                    self._span(body.get("height")),
                    terrain=(check_id(body["terrain"], "terrain")
                             if body.get("terrain") else None),
                    place=(check_id(body["place"], "place")
                           if body.get("place") else None),
                    period=self._period(body.get("period")),
                    kind=(self._enum(body.get("kind"), "kind",
                                     project_mod.MAP_KINDS)
                          if body.get("kind") else None),
                    revision=rev)
            if route == "export_playable":
                return s.export_playable(
                    allow_destructive=bool(body.get("allow_destructive")),
                    localize=bool(body.get("localize")), revision=rev)
            if route == "project_status":
                return s.project_status()
            if route == "characters":
                return s.set_characters(
                    hidden=(None if body.get("hidden") is None
                            else bool(body["hidden"])),
                    locked=(None if body.get("locked") is None
                            else bool(body["locked"])))
            if route == "npc_preview":
                return s.npc_preview(
                    index=self._span(body.get("index"), allow_zero=True),
                    at=check_cell(body.get("at")) if body.get("at") else None)
            if route == "npc_add":
                return s.add_npc(
                    check_id(body.get("name"), "character"),
                    check_cell(body.get("at")),
                    facing=self._enum(body.get("facing"), "facing",
                                      ("down", "up", "left", "right")),
                    behaviour=self._enum(body.get("behaviour"), "behaviour",
                                         ("still", "anim", "pace_h",
                                          "pace_v")),
                    interact=self._span(body.get("interact")),
                    revision=rev)
            if route == "npc_move":
                return s.move_npc(
                    self._span(body.get("index"), allow_zero=True),
                    check_cell(body.get("at")), revision=rev)
            if route == "npc_field":
                return s.set_npc_field(
                    self._span(body.get("index"), allow_zero=True),
                    self._npc_field(body.get("field")), body.get("value"),
                    revision=rev)
            if route == "npc_references":
                return s.npc_references(
                    self._span(body.get("index"), allow_zero=True))
            if route == "npc_remove":
                return s.remove_npc(
                    self._span(body.get("index"), allow_zero=True),
                    confirm=bool(body.get("confirm")), revision=rev)

            # ---- MAP-4: terrain automation, buildings and stamps --------
            # Every one of these names a FAMILY or a PRESET by validated
            # identifier, never a path and never a rule. The rule set itself
            # is chosen at launch, not by the client: a client that could name
            # a rule file could name any file.
            if route == "terrain_preview":
                return s.terrain_preview(
                    check_id(body.get("family"), "terrain brush"),
                    [check_cell(c) for c in body.get("cells") or []],
                    action=self._action(body.get("action")))
            if route == "terrain_apply":
                return s.terrain_apply(
                    check_id(body.get("family"), "terrain brush"),
                    [check_cell(c) for c in body.get("cells") or []],
                    action=self._action(body.get("action")), revision=rev)
            if route == "terrain_provision":
                return s.terrain_provision(
                    [check_id(k, "terrain brush")
                     for k in body.get("families") or []] or None)
            if route == "apply_provision":
                return s.apply_provision(
                    [check_id(k, "terrain brush")
                     for k in body.get("families") or []] or None,
                    revision=rev)
            if route == "pin":
                return s.set_pin(check_cell(body.get("cell")),
                                 pinned=bool(body.get("pinned", True)),
                                 revision=rev)
            if route == "building_preview":
                return s.building_preview(
                    check_id(body.get("preset"), "building"),
                    *check_cell(body.get("at")),
                    w=self._span(body.get("width")),
                    h=self._span(body.get("height")),
                    door_side=self._side(body.get("door_side")),
                    door_offset=self._span(body.get("door_offset"),
                                           allow_zero=True))
            if route == "building_place":
                return s.building_place(
                    check_id(body.get("preset"), "building"),
                    *check_cell(body.get("at")),
                    w=self._span(body.get("width")),
                    h=self._span(body.get("height")),
                    door_side=self._side(body.get("door_side")),
                    door_offset=self._span(body.get("door_offset"),
                                           allow_zero=True),
                    revision=rev)
            if route == "stamp_save":
                return s.stamp_from_selection(
                    check_id(body.get("name"), "stamp"),
                    transparent=[check_id(t, "metatile")
                                 for t in body.get("transparent") or []],
                    replace=bool(body.get("replace")))
            if route == "stamp_preview":
                return s.stamp_preview(check_id(body.get("name"), "stamp"),
                                       *check_cell(body.get("at")))
            if route == "stamp_place":
                return s.stamp_place(check_id(body.get("name"), "stamp"),
                                     *check_cell(body.get("at")),
                                     revision=rev)
            if route == "stamp_rename":
                return s.stamp_rename(check_id(body.get("name"), "stamp"),
                                      check_id(body.get("to"), "stamp"))
            if route == "stamp_duplicate":
                return s.stamp_duplicate(check_id(body.get("name"), "stamp"),
                                         check_id(body.get("as"), "stamp"))
            if route == "stamp_remove":
                return s.stamp_remove(check_id(body.get("name"), "stamp"))

            if route == "open_map":
                return {"map": s.open_map(check_id(body.get("map"), "map"))}
            if route == "preview":
                # PURE: asks whether a gesture WOULD block something. It
                # paints nothing, so it needs no revision and takes none.
                return s.preview_warnings(
                    [check_cell(c, "cell") for c in body.get("cells") or []],
                    char=body.get("char"))
            if route == "brush":
                return {"brush": s.set_brush(body.get("char"))}
            if route == "stroke":
                pts = [check_cell(p) for p in body.get("points") or []]
                if not pts:
                    raise ApiError("a stroke needs at least one point")
                return s.stroke(pts, rev)
            if route == "rectangle":
                return s.rectangle(check_cell(body.get("a")),
                                   check_cell(body.get("b")),
                                   filled=bool(body.get("filled", True)),
                                   revision=rev)
            if route == "fill":
                return s.fill(check_cell(body.get("at")), rev)
            if route == "select":
                return s.select(check_cell(body.get("a")),
                                check_cell(body.get("b")))
            if route == "copy":
                return s.copy()
            if route == "paste_preview":
                return s.paste_preview(check_cell(body.get("at")))
            if route == "paste":
                return s.paste(check_cell(body.get("at")), rev)
            if route == "cancel":
                return s.cancel()
            if route == "eyedropper":
                return s.eyedropper(check_cell(body.get("at")))
            if route == "undo":
                return s.undo()
            if route == "redo":
                return s.redo()
            if route == "move_viewport":
                return s.move_viewport(check_cell(body.get("to")), rev)
            if route == "move_landmark":
                return s.move_landmark(check_id(body.get("landmark"),
                                                "landmark"),
                                       check_cell(body.get("to")), rev)
            if route == "save":
                return s.save(allow_destructive=bool(
                                  body.get("allow_destructive")),
                              localize=bool(body.get("localize")),
                              revision=rev)
            if route == "save_draft":
                return s.save_draft()
            if route == "reopen":
                return s.reopen()

            # ---- artwork ------------------------------------------------
            if route == "set_tile":
                return s.set_tile(check_id(body.get("tile"), "tile"),
                                  self._rows(body.get("rows")))
            if route == "fill_tile":
                return s.fill_tile(check_id(body.get("tile"), "tile"),
                                   check_cell(body.get("at")),
                                   self._colour(body.get("colour")))
            if route == "add_tile":
                return s.add_tile(check_id(body.get("tile"), "tile"),
                                  self._rows(body.get("rows"), optional=True),
                                  after=(check_id(body["after"], "tile")
                                         if body.get("after") else None))
            if route == "duplicate_tile":
                src = check_id(body.get("tile"), "tile")
                return s.add_tile(check_id(body.get("as"), "tile"),
                                  list(s.tile(src)), after=src)
            if route == "rename_tile":
                return s.rename_tile(check_id(body.get("tile"), "tile"),
                                     check_id(body.get("to"), "tile"))
            if route == "remove_tile":
                return s.remove_tile(check_id(body.get("tile"), "tile"))
            if route == "metatile_field":
                return s.set_metatile_field(
                    check_id(body.get("metatile"), "metatile"),
                    self._field(body.get("field")), body.get("value"))
            if route == "add_metatile":
                return s.add_metatile(check_id(body.get("metatile"),
                                               "metatile"))
            if route == "duplicate_metatile":
                src = check_id(body.get("metatile"), "metatile")
                import copy as _copy
                record = _copy.deepcopy(s.metatile(src))
                return s.add_metatile(check_id(body.get("as"), "metatile"),
                                      record)
            if route == "remove_metatile":
                return s.remove_metatile(check_id(body.get("metatile"),
                                                  "metatile"))
            if route == "palette":
                return s.set_palette_colour(int(body.get("palette", 0)),
                                            int(body.get("entry", 0)),
                                            body.get("value"))
            if route == "plan_variant":
                return s.plan_variant(check_id(body.get("tile"), "tile"),
                                      [check_id(x, "map")
                                       for x in body.get("scope") or []],
                                      self._suffix(body.get("suffix")))
            if route == "apply_variant":
                return s.apply_variant(check_id(body.get("tile"), "tile"),
                                       [check_id(x, "map")
                                        for x in body.get("scope") or []],
                                       self._suffix(body.get("suffix")))
            raise ApiError(f"no such route {route!r}", 404)

    #: The terrain actions a client may ask for. A fixed set, like every
    #: other verb here -- nothing the client sends reaches a rule or a path.
    ACTIONS = ("paint", "erase", "reroll")

    @classmethod
    def _action(cls, value):
        if value is None:
            return "paint"
        if value not in cls.ACTIONS:
            raise ApiError(f"action must be one of "
                           f"{', '.join(cls.ACTIONS)}, not {value!r}")
        return value

    @staticmethod
    def _properties(value):
        """A planning marker's own notes. STRINGS AND NUMBERS ONLY.

        A marker is editor metadata and goes nowhere near the engine, but it
        does go into a project file, so the shape is bounded: no nesting, no
        lists, short keys, short values. A free-form object here would be a
        place for anything at all to be stored in somebody's map.
        """
        if value in (None, {}):
            return {}
        if not isinstance(value, dict) or len(value) > 12:
            raise ApiError("properties must be an object of at most 12 "
                           "entries")
        out = {}
        for k, v in value.items():
            if not isinstance(k, str) or not SAFE_ID.match(k):
                raise ApiError(f"property name {k!r} is not a valid "
                               f"identifier")
            if isinstance(v, bool) or isinstance(v, (int, float)):
                out[k] = v
            elif isinstance(v, str) and len(v) <= 120:
                out[k] = v
            else:
                raise ApiError(
                    f"property {k!r} must be a number, a true/false, or text "
                    f"of at most 120 characters")
        return out

    @staticmethod
    def _dialogue_line(value):
        """A draft line. Checked HERE for shape and in `plans` for content."""
        if not isinstance(value, str):
            raise ApiError("a dialogue draft must be text")
        if len(value) > 4 * plans_mod.DIALOGUE_MAX_CHARS:
            raise ApiError("that is far longer than any draft Studio keeps")
        return value

    @staticmethod
    def _period(value):
        """Independent, or 1, 2, 3. NOTHING ELSE, and no sibling maps."""
        if value in (None, "", project_mod.PERIOD_INDEPENDENT, "Independent"):
            return project_mod.PERIOD_INDEPENDENT
        if isinstance(value, bool) or value not in (1, 2, 3):
            raise ApiError(f"period must be "
                           f"{project_mod.PERIOD_INDEPENDENT!r}, 1, 2 or 3, "
                           f"not {value!r}")
        return int(value)

    @staticmethod
    def _mode(value):
        if value not in session_mod.MODES:
            raise ApiError(f"mode must be one of "
                           f"{', '.join(session_mod.MODES)}, not {value!r}")
        return value

    @staticmethod
    def _enum(value, what, allowed):
        if value is None:
            return allowed[0]
        if value not in allowed:
            raise ApiError(f"{what} must be one of {', '.join(allowed)}, "
                           f"not {value!r}")
        return value

    @staticmethod
    def _npc_field(value):
        #: STILL FIXED, and now the fixed list is the one the RUNTIME READS --
        #: traced field by field in docs/MAP5_CAPABILITY_TRACE.md. A client
        #: that could name any field could write one, and dialogue text has no
        #: runtime consumer at all: it goes to the planning routes instead.
        if value not in session_mod.Session.NPC_EDITABLE:
            raise ApiError(
                f"this engine reads "
                f"{', '.join(session_mod.Session.NPC_EDITABLE)}; {value!r} is "
                f"not one of them. Dialogue text has no runtime consumer -- "
                f"use a dialogue draft instead.")
        return value

    @staticmethod
    def _side(value):
        if value is None:
            return "south"
        if value not in ("north", "south", "east", "west"):
            raise ApiError(f"door_side must be north, south, east or west, "
                           f"not {value!r}")
        return value

    @staticmethod
    def _ids(value):
        """A list of operation ids, bounded and shaped."""
        if not isinstance(value, list):
            raise ApiError("enabled must be a list of operation ids")
        if len(value) > proposal_mod.LIMITS["max_operations"]:
            raise ApiError("too many operation ids")
        out = []
        for v in value:
            if not isinstance(v, str) or not proposal_mod._ID_OK.match(v):
                raise ApiError(f"{v!r} is not an operation id")
            out.append(v)
        return out

    @staticmethod
    def _cells(value):
        """A list of [x, y], bounded. Used for excluded squares."""
        if not isinstance(value, list):
            raise ApiError("excluded must be a list of [x, y] squares")
        if len(value) > proposal_mod.LIMITS["max_planned_cells"]:
            raise ApiError("too many excluded squares")
        return [check_cell(v) for v in value]

    @staticmethod
    def _span(value, allow_zero=False):
        """A width, a height or a door offset: a small non-negative integer."""
        if value is None:
            return None
        if not isinstance(value, int) or isinstance(value, bool):
            raise ApiError(f"{value!r} must be a whole number")
        if value < (0 if allow_zero else 1) or value > 255:
            raise ApiError(f"{value!r} is out of range")
        return value

    @staticmethod
    def _rows(rows, optional=False):
        if rows is None and optional:
            return None
        if (not isinstance(rows, list) or len(rows) != 8
                or not all(isinstance(r, str) and len(r) == 8 for r in rows)):
            raise ApiError("rows must be 8 strings of 8 characters")
        for r in rows:
            for c in r:
                if c not in ".0123":
                    raise ApiError(f"{c!r} is not a colour index; use . 1 2 3")
        return list(rows)

    @staticmethod
    def _colour(value):
        if not isinstance(value, int) or not 0 <= value <= 3:
            raise ApiError("colour must be an index 0-3")
        return value

    @staticmethod
    def _field(value):
        if value not in ("tiles", "palette", "collision", "terrain"):
            raise ApiError(f"{value!r} is not an editable metatile field")
        return value

    @staticmethod
    def _suffix(value):
        value = value or "_var"
        if not re.match(r"^[A-Za-z0-9_]{1,24}$", value):
            raise ApiError(f"suffix {value!r} is not a valid name fragment")
        return value

    def info(self) -> dict:
        s = self.session
        return {
            "project": str(self.project),
            "draft_root": str(s.draft_root),
            "engine": s.engine.as_dict(),
            "compiler_available": s.engine.has_compiler(),
            "port": self.port,
            "started": self.started,
            "uptime_seconds": round(time.time() - self.started, 1),
            "python": os.sys.version.split()[0],
            "platform": os.sys.platform,
            "offline": ("Studio serves its own front end from disk and makes "
                        "no outbound request. Ordinary editing works with the "
                        "network disconnected."),
            "security": {
                "bind": "127.0.0.1 (loopback only)",
                "host_allowlist": list(LOOPBACK_HOSTS),
                "mutations": "require the per-session token",
                "paths": ("confined to the project root; resources are named "
                          "by validated identifier, never by path"),
                "cross_tree_writes": ("disabled -- D9 is open, and a write "
                                      "through a link into another project "
                                      "could not be recovered"),
            },
        }


# ------------------------------------------------------------- handler ---

class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "NESMapStudio"
    studio: Studio = None               # set on the server

    def log_message(self, fmt, *args):      # quieter, and to stdout
        if self.server.verbose:
            print(f"  [studio] {self.address_string()} {fmt % args}")

    # ----------------------------------------------------- the boundary --
    def _origin_ok(self) -> bool:
        host = (self.headers.get("Host") or "").strip()
        name = host.rsplit(":", 1)[0] if ":" in host else host
        port = host.rsplit(":", 1)[1] if ":" in host else None
        if name not in LOOPBACK_HOSTS:
            return False
        if port is not None and str(self.studio.port) != port:
            return False
        origin = self.headers.get("Origin")
        if origin:
            parsed = urllib.parse.urlparse(origin)
            if parsed.hostname not in LOOPBACK_HOSTS:
                return False
            if parsed.port and parsed.port != self.studio.port:
                return False
        return True

    def _send(self, status, body: bytes, ctype="application/json",
              extra=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        # A local tool should not be framed, sniffed or cached into
        # inconsistency; and nothing here is for another origin to read.
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status, obj):
        self._send(status, json.dumps(obj).encode())

    def _error(self, status, message, **extra):
        self._json(status, {"ok": False, "error": message, **extra})

    # ------------------------------------------------------------- GET --
    def do_GET(self):
        if not self._origin_ok():
            return self._error(403, "Studio answers loopback requests only")
        path = urllib.parse.urlparse(self.path).path
        if path == "/":
            return self._index()
        if path == "/api/state":
            return self._api_get("state")
        if path == "/api/tileset":
            return self._api_get("tileset")
        if path == "/api/routes":
            return self._api_get("routes")
        if path == "/api/issues":
            return self._api_get("issues")
        if path == "/api/project":
            return self._api_get("project_status")
        if path == "/api/info":
            return self._api_get("info")
        if path.startswith("/media/"):
            return self._media(path[len("/media/"):])
        return self._static(path)

    def do_HEAD(self):
        self.do_GET()

    def _api_get(self, route):
        try:
            return self._json(200, {"ok": True,
                                    "data": self.studio.handle(route, {})})
        except ApiError as exc:
            return self._error(exc.status, str(exc))
        except Exception as exc:                       # pragma: no cover
            traceback.print_exc()
            return self._error(500, f"{type(exc).__name__}: {exc}")

    def _index(self):
        html = (STATIC / "index.html").read_text()
        # THE TOKEN IS HANDED TO THE PAGE HERE and nowhere else. Another origin
        # cannot read this document, so it cannot learn the token, so it cannot
        # forge a mutation even if it knows the port.
        html = html.replace("__STUDIO_TOKEN__", self.studio.token)
        html = html.replace("__STUDIO_PROJECT__",
                            pathlib.Path(self.studio.project).name)
        self._send(200, html.encode(), "text/html; charset=utf-8")

    #: The only file types `/media/` will ever serve. Preview audio, and
    #: nothing else -- not JSON, not a map, not a key.
    MEDIA_TYPES = {".wav": "audio/wav", ".mp3": "audio/mpeg",
                   ".ogg": "audio/ogg"}

    def _media(self, rel):
        """Serve PREVIEW AUDIO from inside the open project, and nothing else.

        THE NARROWEST READER IN THE SERVICE. The project directory holds the
        Executive's work, so this refuses anything that is not an audio file
        by extension, refuses any path that does not resolve inside the
        project, and refuses a symlink that points out of it -- a project is
        materialized precisely so nothing in it reaches elsewhere, and this
        does not undo that.
        """
        rel = urllib.parse.unquote(rel)
        if not re.match(r"^[A-Za-z0-9_][A-Za-z0-9_./ -]{0,119}$", rel) \
                or ".." in rel:
            return self._error(404, "not found")
        root = pathlib.Path(self.studio.project).resolve()
        target = (root / rel).resolve()
        try:
            target.relative_to(root)
        except ValueError:
            return self._error(404, "not found")
        if target.suffix.lower() not in self.MEDIA_TYPES:
            return self._error(
                404, "this serves preview audio only (.wav, .mp3, .ogg)")
        if not target.is_file():
            return self._error(
                404, f"no such preview track in this project: {rel}")
        self._send(200, target.read_bytes(),
                   self.MEDIA_TYPES[target.suffix.lower()])

    def _static(self, path):
        rel = path.lstrip("/")
        # NO CLIENT PATH REACHES THE FILESYSTEM UNCHECKED. The name is matched
        # against a narrow pattern and then resolved INSIDE the static
        # directory; anything that escapes is a 404, not a traversal.
        if not re.match(r"^[A-Za-z0-9_./-]{1,80}$", rel) or ".." in rel:
            return self._error(404, "not found")
        target = (STATIC / rel).resolve()
        try:
            target.relative_to(STATIC.resolve())
        except ValueError:
            return self._error(404, "not found")
        if not target.is_file():
            return self._error(404, "not found")
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        self._send(200, target.read_bytes(), ctype)

    # ------------------------------------------------------------ POST --
    def do_POST(self):
        if not self._origin_ok():
            return self._error(403, "Studio answers loopback requests only")
        path = urllib.parse.urlparse(self.path).path
        if not path.startswith("/api/"):
            return self._error(404, "not found")
        route = path[len("/api/"):]
        if not re.match(r"^[a-z_]{1,32}$", route):
            return self._error(404, "not found")

        if self.headers.get("X-Studio-Token") != self.studio.token:
            return self._error(
                403, "this request has no valid session token. Reload Studio "
                     "in the tab it was opened in; a page from another origin "
                     "cannot obtain one.")

        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            return self._error(413, "request too large")
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw or b"{}")
        except json.JSONDecodeError as exc:
            return self._error(400, f"malformed JSON: {exc}")
        if not isinstance(body, dict):
            return self._error(400, "the body must be an object")

        try:
            # EVERY MUTATION ANSWERS WITH THE NEW STATE, so the page can never
            # be a step behind what it just did -- and with the order it was
            # answered in, so it can never be put a step BACK by a slower
            # answer to an earlier call.
            data, snapshot, seq = self.studio.handle_with_state(route, body)
            return self._json(200, {"ok": True, "data": data,
                                    "state": snapshot, "seq": seq})
        except session_mod.StaleWrite as exc:
            return self._error(409, str(exc), stale=True,
                               revision=self.studio.session.revision)
        except (session_mod.SessionError, ApiError) as exc:
            status = getattr(exc, "status", 400)
            return self._error(status, str(exc))
        except Exception as exc:                       # pragma: no cover
            traceback.print_exc()
            return self._error(500, f"{type(exc).__name__}: {exc}")


class Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True
    verbose = False


def free_port(preferred=0) -> int:
    """A port nobody else is on. `0` lets the OS choose, which is the default
    because a fixed port is a port another tool may already hold."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", preferred))
        return s.getsockname()[1]


def build(project, engine_path, config="config/engine-demo.json",
          draft_root=None, port=0, verbose=False):
    """`(server, studio, url)` -- bound but not yet serving."""
    engine = compiler.EngineRef.discover(pathlib.Path(engine_path).expanduser(),
                                        config)
    studio = Studio(project, engine, draft_root)
    handler = type("BoundHandler", (Handler,), {"studio": studio})
    server = Server(("127.0.0.1", port), handler)
    server.verbose = verbose
    studio.port = server.server_address[1]
    return server, studio, f"http://127.0.0.1:{studio.port}/"
