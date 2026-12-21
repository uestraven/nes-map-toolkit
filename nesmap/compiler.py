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
        ref.revision = git("rev-parse", "HEAD")
        ref.describe = git("describe", "--always", "--dirty")
        ref.branch = git("branch", "--show-current")
        ref.dirty = bool(git("status", "--porcelain"))
        counts = git("rev-list", "--left-right", "--count", "origin/main...HEAD")
        if counts and "\t" in counts:
            ref.ahead_of_origin_main = int(counts.split("\t")[1] or 0)
        return ref

    def limits(self) -> dict:
        return json.loads(self.config.read_text())["world"]

    def bank_bytes(self) -> int:
        return json.loads(self.config.read_text())["prg_bank_size"]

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

def staged_export(write_fn, resource_root, engine: EngineRef,
                  scratch=None, precheck=None) -> dict:
    """Write, check, compile and PROMOTE ONLY ON SUCCESS.

    `write_fn(root)` writes the whole resource tree into a throwaway copy. If
    either gate refuses it, the copy is discarded and the live tree is
    untouched -- which is what assignment step 6 means by keeping the previous
    valid export intact. A toolkit that wrote first and validated afterwards
    would destroy a good export on a bad edit.

    TWO GATES, AND BOTH ARE NEEDED. The compiler is the authority on what the
    ROM can hold, but it does not check everything an author cares about: it
    accepts a map whose required exit cannot be reached on foot, which is the
    exact hazard of editing one period of a place. So `precheck(staged_root)`
    runs the toolkit's own validation on the staged tree FIRST and may refuse
    on its own. Callers that genuinely want only the engine's opinion pass no
    precheck and get the old behaviour.

    `precheck` returns `(ok, message)`.

    The resource tree is copied with symlinks PRESERVED, because the engine's
    own fixture trees symlink their shared art and copying through the links
    would create a second copy of every tile sheet.
    """
    resource_root = pathlib.Path(resource_root)
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="nesmap-export-",
                                        dir=scratch))
    try:
        staged = tmp / resource_root.name
        shutil.copytree(resource_root, staged, symlinks=True)
        write_fn(staged)

        if precheck is not None:
            ok, message = precheck(staged)
            if not ok:
                return {"ok": False, "promoted": False, "stage": "precheck",
                        "returncode": None, "stdout": "", "stderr": message,
                        "staged_root": str(staged),
                        "note": ("the toolkit's own validation refused the "
                                 "staged tree; the live resource tree was NOT "
                                 "modified")}

        result = compile_resources(engine, staged, tmp / "generated")
        result["staged_root"] = str(staged)
        result["stage"] = "compile"
        if not result["ok"]:
            result["promoted"] = False
            result["note"] = ("the compiler refused the staged tree; the live "
                              "resource tree was NOT modified")
            return result
        write_fn(resource_root)          # promote: the same writes, for real
        result["promoted"] = True
        result["hashes"] = hash_generated(tmp / "generated")
        return result
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def first_error_line(stderr: str) -> str:
    """The compiler's `error:` line, not whatever it printed first.

    `gen_world_assets.py` emits advisory `note:` blocks on stderr before it
    refuses, so taking line one reports a note as though it were the failure.
    """
    lines = stderr.strip().splitlines()
    for line in lines:
        if line.startswith("error:"):
            return line
    return lines[-1] if lines else "(no message)"


def toolkit_precheck(tileset, limits, bank_bytes):
    """A `precheck` that runs `nesmap.validate` over the staged tree.

    Built here rather than in `validate` so that module stays free of any
    knowledge of export mechanics.
    """
    def check(staged_root):
        from . import engineio, periods, validate
        maps = [engineio.strip_private(m)
                for m in engineio.resource_root_maps(staged_root)]
        result = validate.validate_set(maps, tileset, limits, bank_bytes)
        for _place, group in sorted(periods.period_sets(maps).items()):
            result["findings"] += periods.check_landmarks(
                group, result["grids"], tileset)
        errors = [f for f in result["findings"] if f.is_error]
        if not errors:
            return True, ""
        return False, "\n".join(str(f) for f in errors)
    return check
