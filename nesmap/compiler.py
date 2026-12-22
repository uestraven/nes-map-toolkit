"""The bridge to the engine's own asset compiler.

THE COMPILER IS THE AUTHORITY AND THIS MODULE DOES NOT SECOND-GUESS IT. The
toolkit's own validator exists to give an author every problem at once while
painting; the engine's `tools/gen_world_assets.py` decides what the ROM gets.
Everything here either runs it or compares two of its outputs.

`cross_check_ledger` is the guard on `nesmap.capacity`: it parses the
compiler's own per-map byte report and fails if the toolkit's mirrored
arithmetic has drifted. A size function that silently disagrees with the
engine is worse than no size function, because an author would trust it.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import pathlib
import re
import shutil
import subprocess
import tempfile

#: Files `gen_world_assets.py` writes. Compared by hash to prove a round trip.
GENERATED = (
    "world_chr.bin", "world_tileset.inc", "world_sprites.inc",
    "world_maps.inc", "world_defs.inc", "world_text.inc",
    "world_battle.inc", "world_battle_data.inc",
    "world_party.inc", "world_party_data.inc",
)

#: The three the assignment's step 2 names explicitly.
ROUND_TRIP_CRITICAL = ("world_maps.inc", "world_tileset.inc", "world_chr.bin")

_MAP_LINE = re.compile(
    r"^\s*map (\d+) (\S+): (\d+)x(\d+) metatiles, \S+ px, (\d+) bytes")
_BANK_LINE = re.compile(
    r"^\s*map bank: (\d+) of (\d+) bytes \([\d.]+%\), (\d+) free")


class CompilerError(Exception):
    pass


@dataclasses.dataclass
class EngineRef:
    """Where the engine is and which revision it is at.

    RECORDED, NOT ASSUMED. The assignment requires the engine and game
    revisions and any local difference be on the record, so every compile this
    toolkit performs can name the compiler it used.
    """
    root: pathlib.Path
    config: pathlib.Path
    revision: str = ""
    describe: str = ""
    branch: str = ""
    dirty: bool = False
    ahead_of_origin_main: int = 0

    @classmethod
    def discover(cls, root, config="config/engine-demo.json") -> "EngineRef":
        root = pathlib.Path(root).resolve()
        cfg = root / config
        if not (root / "tools" / "gen_world_assets.py").is_file():
            raise CompilerError(f"{root}: no tools/gen_world_assets.py")
        if not cfg.is_file():
            raise CompilerError(f"{cfg}: ROM config not found")
        ref = cls(root=root, config=cfg)

        def git(*args) -> str:
            try:
                return subprocess.run(("git", "-C", str(root)) + args,
                                      capture_output=True, text=True,
                                      timeout=60).stdout.strip()
            except (OSError, subprocess.SubprocessError):
                return ""
        # THE REVISION MUST BE THIS TREE'S OWN. `git -C <dir>` walks UPWARDS to
        # find a repository, so an engine tree that is not itself a checkout --
        # an export, an extracted tag, a copy under the toolkit's own build/ --
        # would otherwise be recorded with whatever repository encloses it. The
        # whole project's provenance rests on this field, so it is left empty
        # rather than filled in with somebody else's commit.
        top = git("rev-parse", "--show-toplevel")
        if top and pathlib.Path(top).resolve() == root:
            ref.revision = git("rev-parse", "HEAD")
            ref.describe = git("describe", "--always", "--dirty")
            ref.branch = git("branch", "--show-current")
            ref.dirty = bool(git("status", "--porcelain"))
            counts = git("rev-list", "--left-right", "--count",
                         "origin/main...HEAD")
            if counts and "\t" in counts:
                ref.ahead_of_origin_main = int(counts.split("\t")[1] or 0)
        else:
            ref.describe = "(not a git checkout)"
        return ref

    def has_compiler(self) -> bool:
        """Whether this reference can actually compile.

        `discover` already refuses a path with no `gen_world_assets.py`, so a
        constructed EngineRef is usable -- but Studio may be started with no
        engine at all, and that has to be a REPORTED state rather than a
        traceback on the first save. See `Session.save`.
        """
        return (self.root / "tools" / "gen_world_assets.py").is_file() \
            and pathlib.Path(self.config).is_file()

    def limits(self) -> dict:
        return json.loads(self.config.read_text())["world"]

    def bank_bytes(self) -> int:
        return json.loads(self.config.read_text())["prg_bank_size"]

    #: Record widths and population caps the engine's own compiler declares as
    #: module constants rather than in its configuration file. The name on the
    #: left is the engine's; the name on the right is what the toolkit calls it.
    RECORD_CONSTANTS = {
        "map_header_bytes": "MAP_HEADER_BYTES",
        "transition_bytes": "TRANSITION_BYTES",
        "max_transitions_per_map": "MAX_TRANSITIONS_PER_MAP",
        "npc_bytes": "NPC_BYTES",
        "max_npcs_active": "NPC_MAX_ACTIVE",
        "max_npcs_per_map": "MAX_NPCS_PER_MAP",
        "max_npcs_per_scanline": "NPC_SCANLINE_NPCS",
    }

    def record_limits(self) -> dict:
        """The record widths and caps, READ FROM THE ENGINE'S OWN COMPILER.

        THESE ARE NOT IN THE CONFIGURATION FILE. `max_map_encoded_bytes` and
        the viewport are; a transition's six bytes, its sixteen-per-map cap
        and the NPC record's seven are module constants in
        `tools/gen_world_assets.py`. The toolkit used to carry its own copies
        -- `validate.MAX_TRANSITIONS_PER_MAP = 16`, and NPC caps read from
        configuration keys that do not exist and therefore fell back to
        literals. Both were right, and both were a second place to be wrong.

        Parsed rather than imported: the compiler is run with `python3 -I` as
        data, and importing it would execute a tool from the engine tree.
        A constant that cannot be found is REPORTED, not defaulted -- a silent
        default is how the wrong number survives an engine change.
        """
        src = (self.root / "tools" / "gen_world_assets.py")
        if not src.is_file():
            raise CompilerError(
                f"{src}: the engine's asset compiler is not there, so its "
                f"record limits cannot be read")
        text = src.read_text()
        out, missing = {}, []
        for key, name in self.RECORD_CONSTANTS.items():
            m = re.search(rf"^{name}\s*=\s*(\d+)", text, re.M)
            if m is None:
                missing.append(name)
            else:
                out[key] = int(m.group(1))
        out["_source"] = str(src)
        out["_missing"] = missing
        return out

    def all_limits(self) -> dict:
        """The configuration's limits AND the compiler's record constants."""
        merged = dict(self.limits())
        rec = self.record_limits()
        merged.update({k: v for k, v in rec.items()
                       if not k.startswith("_")})
        merged["$record_limits_source"] = rec["_source"]
        if rec["_missing"]:
            merged["$record_limits_missing"] = rec["_missing"]
        return merged

    def as_dict(self) -> dict:
        return {"root": str(self.root), "config": str(self.config),
                "revision": self.revision, "describe": self.describe,
                "branch": self.branch, "dirty": self.dirty,
                "ahead_of_origin_main": self.ahead_of_origin_main}


def compile_resources(engine: EngineRef, resource_root, out_dir,
                      timeout: int = 900) -> dict:
    """Run the engine's asset compiler. Returns its report; never raises on a
    compiler refusal -- a refusal is a RESULT the caller reports to the author.

    Run with `python3 -I`, which is how the engine's own Makefile runs it: the
    resource tree is data, and an isolated interpreter cannot import a module
    that happens to sit beside it.
    """
    out_dir = pathlib.Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        ["python3", "-I", "tools/gen_world_assets.py",
         "--config", str(self_rel(engine.config, engine.root)),
         "--resource-root", str(pathlib.Path(resource_root).resolve()),
         "--out", str(out_dir.resolve())],
        cwd=str(engine.root), capture_output=True, text=True, timeout=timeout)
    return {"ok": proc.returncode == 0, "returncode": proc.returncode,
            "stdout": proc.stdout, "stderr": proc.stderr,
            "out_dir": str(out_dir),
            "command": (f"cd {engine.root} && python3 -I "
                        f"tools/gen_world_assets.py --config "
                        f"{self_rel(engine.config, engine.root)} "
                        f"--resource-root {pathlib.Path(resource_root).resolve()} "
                        f"--out {out_dir.resolve()}")}


def self_rel(path: pathlib.Path, root: pathlib.Path) -> pathlib.Path:
    try:
        return pathlib.Path(path).resolve().relative_to(pathlib.Path(root).resolve())
    except ValueError:
        return pathlib.Path(path).resolve()


def hash_generated(out_dir) -> dict:
    """SHA-256 of every generated artifact that exists."""
    out_dir = pathlib.Path(out_dir)
    result = {}
    for name in GENERATED:
        p = out_dir / name
        if p.is_file():
            result[name] = hashlib.sha256(p.read_bytes()).hexdigest()
    return result


def compare_generated(a: dict, b: dict) -> dict:
    """Which generated artifacts changed between two compiles."""
    names = sorted(set(a) | set(b))
    changed = [n for n in names if a.get(n) != b.get(n)]
    return {
        "identical": not changed,
        "changed": changed,
        "critical_changed": [n for n in changed if n in ROUND_TRIP_CRITICAL],
        "before": a, "after": b,
    }


def parse_report(stdout: str) -> dict:
    """The compiler's own per-map and bank figures, out of its console report.

    Parsed rather than recomputed, so `cross_check_ledger` compares the
    toolkit's arithmetic against what the engine SAID, not against a second
    copy of the engine's arithmetic.
    """
    maps, bank = {}, None
    for line in stdout.splitlines():
        m = _MAP_LINE.match(line)
        if m:
            maps[m.group(2)] = {"id": int(m.group(1)),
                                "width": int(m.group(3)),
                                "height": int(m.group(4)),
                                "bytes": int(m.group(5))}
            continue
        b = _BANK_LINE.match(line)
        if b:
            bank = {"used": int(b.group(1)), "bank_bytes": int(b.group(2)),
                    "free": int(b.group(3))}
    return {"maps": maps, "bank": bank}


def cross_check_ledger(stdout: str, ledger: dict) -> dict:
    """Prove the toolkit's mirrored size arithmetic still matches the engine's.

    Any mismatch is a TOOLKIT defect: the engine changed its encoding and
    `nesmap.capacity` was not updated. Reported as a hard disagreement rather
    than a warning, because an author shown a wrong budget will author to it.
    """
    report = parse_report(stdout)
    problems = []
    if not report["maps"]:
        problems.append("the compiler printed no per-map figures to compare "
                        "against; the report format may have changed")
    for row in ledger["maps"]:
        got = report["maps"].get(row["name"])
        if got is None:
            problems.append(f"map {row['name']!r} is in the toolkit ledger but "
                            f"not in the compiler's report")
        elif got["bytes"] != row["bytes"]:
            problems.append(
                f"map {row['name']!r}: the toolkit says {row['bytes']} bytes, "
                f"the compiler says {got['bytes']}. nesmap/capacity.py has "
                f"drifted from gen_world_assets.py")
    if report["bank"] and report["bank"]["used"] != ledger["used"]:
        problems.append(
            f"bank total: the toolkit says {ledger['used']}, the compiler says "
            f"{report['bank']['used']}")
    return {"agrees": not problems, "problems": problems,
            "compiler_report": report}


# ------------------------------------------------------- the safe export --

def _tileset_or_none(root):
    """The tree's tileset, or None. A tree that cannot be read is the next
    gate's problem, not this one's."""
    from . import engineio
    try:
        return engineio.load_tileset(engineio.resource_root_tileset(root))
    except Exception:
        return None


def destructive_gate(live_root, allow_destructive: bool = False):
    """`("destructive", fn)` -- would promoting throw authored work away?

    The only gate that needs BOTH states: a map can be valid and still have
    lost two hundred painted cells, because the compiler never saw the old one.
    """
    def check(staged_root):
        from . import engineio, safety
        if allow_destructive:
            return True, ""
        try:
            live = {m.get("name"): engineio.strip_private(m)
                    for m in engineio.resource_root_maps(live_root)}
            staged = {m.get("name"): engineio.strip_private(m)
                      for m in engineio.resource_root_maps(staged_root)}
        except Exception as exc:
            # A tree the reader cannot open is a validation problem, not a
            # destructive one. Let the next gate produce the real diagnosis.
            return True, f"(destructive check skipped: {exc})"
        live_ts = _tileset_or_none(live_root)
        staged_ts = _tileset_or_none(staged_root)
        findings = []
        for name, before in live.items():
            after = staged.get(name)
            if after is not None:
                findings += safety.check_map_edit(before, after,
                                                  live_ts, staged_ts)
        findings += safety.check_set_edit(list(live.values()),
                                          list(staged.values()))
        findings += safety.check_tileset_edit(live_root, staged_root)
        return safety.refuse(findings)
    return "destructive", check


def validation_gate(engine: "EngineRef"):
    """`("validation", fn)` -- the toolkit's own rules, over the STAGED tree.

    THE TILESET COMES FROM THE STAGED TREE, NOT THE LIVE ONE, and that is a
    MAP-1 defect this fixes. `toolkit_precheck` closed over the live tileset,
    so a staged map was validated against art it was not going to be compiled
    with. Harmless while only maps were editable; wrong the moment MAP-2 let
    the tileset be edited, because a metatile added in the same save would have
    read as an unknown metatile.
    """
    limits, bank = engine.limits(), engine.bank_bytes()

    def check(staged_root):
        from . import art, engineio, validate
        try:
            ts = engineio.load_tileset(
                engineio.resource_root_tileset(staged_root))
            maps = [engineio.strip_private(m)
                    for m in engineio.resource_root_maps(staged_root)]
            tiles = art.parse_tile_sheet(
                pathlib.Path(staged_root) / ts["tile_sheet"])
        except Exception as exc:
            return False, f"the staged tree cannot be read: {exc}"
        result = validate.validate_set(maps, ts, limits, bank, tiles=tiles)
        if result["ok"]:
            return True, ""
        # WARNINGS AND INFO NEVER REFUSE. An open gate or a drifted landmark is
        # a design question the author should see, not a blocked save.
        return False, "\n".join(str(f) for f in result["errors"])
    return "validation", check


def compiler_gate(engine: "EngineRef", out_dir=None):
    """`("compiler", fn)` -- the engine's own asset compiler, the authority."""
    def check(staged_root):
        import tempfile as _tf
        out = out_dir or pathlib.Path(_tf.mkdtemp(prefix="nesmap-gen-"))
        res = compile_resources(engine, staged_root, out)
        if res["ok"]:
            return True, ""
        return False, res["stderr"].strip() or "the compiler refused the tree"
    return "compiler", check


def default_gates(engine: "EngineRef", live_root,
                  allow_destructive: bool = False) -> list:
    """The three gates, in the order a refusal should be attributed in.

    RETURNED AS A LIST RATHER THAN WIRED PER CALL SITE, because MAP-1's version
    took the validation gate as an optional `precheck=` argument and both
    editor call sites omitted it. The compiler accepts terrain that strands a
    required exit, so omitting that gate let a broken route reach live
    resources. A caller can no longer forget it: it is in the default set and
    `allow_destructive` relaxes only the first gate.
    """
    return [destructive_gate(live_root, allow_destructive),
            validation_gate(engine),
            compiler_gate(engine)]


def first_error_line(stderr: str) -> str:
    """The compiler's `error:` line, not whatever it printed first.

    `gen_world_assets.py` emits advisory `note:` blocks on stderr before it
    refuses, so taking line one reports a note as though it were the failure.
    A gate that is not the compiler has no `error:` prefix, and its whole
    message is the diagnosis -- so the first line is returned unchanged.
    """
    lines = stderr.strip().splitlines()
    for line in lines:
        if line.startswith("error:"):
            return line
    return lines[0] if lines else "(no message)"


def staged_export(write_fn, resource_root, engine: EngineRef, scratch=None,
                  allow_destructive: bool = False,
                  shared_policy: str = "refuse", label: str = "",
                  fail_at=None, allow_source_drift: bool = False,
                  allow_cross_tree_follow: bool = False, gates=None) -> dict:
    """Stage, gate and promote. THE one write path into a resource tree.

    Delegates the mechanics to `nesmap.export` -- materialized staging, atomic
    replacement, a journal and recovery -- and supplies the three gates. The
    gate list is built HERE by default rather than passed in, because MAP-1 let
    callers pass `precheck=` and two of them did not.

    `allow_destructive` relaxes the FIRST gate only. There is no argument that
    relaxes the validation gate: an invalid draft belongs outside live
    resources, and `save_draft` is how the editor offers one.
    """
    from . import export
    return export.stage_and_promote(
        write_fn, resource_root,
        gates if gates is not None
        else default_gates(engine, resource_root, allow_destructive),
        label=label, scratch=scratch, shared_policy=shared_policy,
        fail_at=fail_at, allow_source_drift=allow_source_drift,
        allow_cross_tree_follow=allow_cross_tree_follow)
