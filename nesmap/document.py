"""The editable map document: edits, undo, redo and a content revision.

ONE EDIT MODEL FOR BOTH HANDS. A cell the Executive paints and a cell an AI
proposal paints go through `paint` and land on the same undo stack, so the
history is a single sequence and `undo` does not have to know which hand made
the change. That is what makes step 5's "edit one cell by hand, undo, redo"
work across an AI-applied proposal rather than beside it.

THE REVISION IS A CONTENT HASH, NOT A COUNTER. A counter can be reset, shared
or guessed; a hash of the authored object cannot. It is what makes a stale AI
proposal DETECTABLE rather than merely unlikely: a proposal records the
revision it was computed against, and `nesmap.proposal` refuses to apply it to
any other.
"""

from __future__ import annotations

import copy
import hashlib

from . import engineio, periods


class EditError(Exception):
    pass


def revision(authored: dict) -> str:
    """The content revision of an authored map: 16 hex characters.

    Computed over the EMITTED text, so it changes if and only if the saved
    file would change. Toolkit-private `_` keys are excluded because they are
    not part of the file.
    """
    text = engineio.dump_json(engineio.strip_private(authored))
    return hashlib.sha256(text.encode()).hexdigest()[:16]


class Edit:
    """One reversible change, with enough recorded to undo it exactly."""

    __slots__ = ("kind", "label", "apply_fn", "revert_fn", "cells", "source")

    def __init__(self, kind, label, apply_fn, revert_fn, cells=(),
                 source="hand"):
        self.kind = kind
        self.label = label
        self.apply_fn = apply_fn
        self.revert_fn = revert_fn
        self.cells = tuple(cells)
        self.source = source            # "hand" | "proposal" | "import"

    def __str__(self):
        return f"{self.label} ({self.source})"


class MapDocument:
    """An authored map plus its edit history.

    `dirty` is derived from the revision rather than tracked: a document edited
    and then undone back to where it started is NOT dirty, and a flag would
    have said it was.
    """

    def __init__(self, authored: dict, tileset: dict, path=None):
        self.map = authored
        self.tileset = tileset
        self.path = path or authored.get("_source_path")
        self._undo = []
        self._redo = []
        self._saved_revision = revision(authored)
        self._mt_index = {mt["name"]: i
                          for i, mt in enumerate(tileset["metatiles"])}

    # ---------------------------------------------------------- identity --
    @property
    def name(self) -> str:
        return self.map.get("name", "<unnamed>")

    @property
    def revision(self) -> str:
        return revision(self.map)

    @property
    def dirty(self) -> bool:
        return self.revision != self._saved_revision

    @property
    def saved_revision(self) -> str:
        return self._saved_revision

    # ------------------------------------------------------------- cells --
    @property
    def width(self) -> int:
        return self.map["width"]

    @property
    def height(self) -> int:
        return self.map["height"]

    def char_at(self, x: int, y: int) -> str:
        return self.map["rows"][y][x]

    def metatile_at(self, x: int, y: int) -> dict:
        """The metatile the cell resolves to, or None if the legend lacks it."""
        mtname = (self.map.get("legend") or {}).get(self.char_at(x, y))
        i = self._mt_index.get(mtname)
        return self.tileset["metatiles"][i] if i is not None else None

    def legend_char_for(self, metatile_name: str):
        """The legend character that paints a metatile, or None.

        The editor paints CHARACTERS, not indices, because `rows` is the
        authored representation and an index would have to be translated back
        -- losing the author's own legend aliases in the process. Two
        characters may map to the same metatile and both must survive a save.
        """
        for ch, name in (self.map.get("legend") or {}).items():
            if name == metatile_name:
                return ch
        return None

    # ------------------------------------------------------------- edits --
    def _commit(self, edit: Edit) -> None:
        edit.apply_fn()
        self._undo.append(edit)
        self._redo.clear()

    def paint(self, x: int, y: int, ch: str, source="hand") -> bool:
        """Set one cell's legend character. Returns False if it was already it.

        Refuses a character the legend does not define: a map whose rows
        contain an undefined character is one the compiler rejects, and letting
        the editor produce it would move the failure from the brush to the
        build.
        """
        if not (0 <= x < self.width and 0 <= y < self.height):
            raise EditError(f"({x},{y}) is outside the {self.width}x"
                            f"{self.height} map")
        if len(ch) != 1:
            raise EditError(f"{ch!r} is not one character")
        if ch not in (self.map.get("legend") or {}):
            raise EditError(
                f"{ch!r} is not in this map's legend. Add it to the legend "
                f"first -- a row character the legend does not define is a "
                f"build failure, not a blank cell")
        before = self.map["rows"][y]
        if before[x] == ch:
            return False
        after = before[:x] + ch + before[x + 1:]

        def do(): self.map["rows"][y] = after

        def undo(): self.map["rows"][y] = before

        self._commit(Edit("paint", f"paint ({x},{y}) {before[x]!r}->{ch!r}",
                          do, undo, [(x, y)], source))
        return True

    def paint_many(self, cells, source="hand") -> int:
        """One undo step for a whole brush stroke or an applied proposal.

        A stroke that undid one cell at a time would make the Executive press
        undo two hundred times to take back a painted river, which is not an
        undo anybody would use.
        """
        rows_before = list(self.map["rows"])
        legend = self.map.get("legend") or {}
        changes = []
        for x, y, ch in cells:
            if not (0 <= x < self.width and 0 <= y < self.height):
                raise EditError(f"({x},{y}) is outside the map")
            if ch not in legend:
                raise EditError(f"{ch!r} is not in this map's legend")
            if self.map["rows"][y][x] != ch:
                changes.append((x, y, ch))
        if not changes:
            return 0
        rows_after = list(rows_before)
        for x, y, ch in changes:
            rows_after[y] = rows_after[y][:x] + ch + rows_after[y][x + 1:]

        def do(): self.map["rows"] = list(rows_after)

        def undo(): self.map["rows"] = list(rows_before)

        self._commit(Edit("paint_many", f"paint {len(changes)} cells", do,
                          undo, [(x, y) for x, y, _ in changes], source))
        return len(changes)

    def set_field(self, key: str, value, source="hand") -> None:
        """Replace one top-level authored field, reversibly.

        Used for spawn, init_view, transitions, npcs and `$editor`. A deep copy
        is kept on both sides so an undo restores the structure rather than a
        reference into the one that was replaced.
        """
        had = key in self.map
        before = copy.deepcopy(self.map.get(key))
        after = copy.deepcopy(value)

        def do(): self.map[key] = copy.deepcopy(after)

        def undo():
            if had:
                self.map[key] = copy.deepcopy(before)
            else:
                self.map.pop(key, None)

        self._commit(Edit("field", f"set {key}", do, undo, (), source))

    def set_landmark(self, lid: str, at, source="hand") -> None:
        meta = copy.deepcopy(periods.editor_meta(self.map))
        meta.setdefault("landmarks", {})[lid] = [int(at[0]), int(at[1])]
        self.set_field(periods.EDITOR_KEY, meta, source)

    # ----------------------------------------------------- undo and redo --
    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo(self):
        if not self._undo:
            return None
        edit = self._undo.pop()
        edit.revert_fn()
        self._redo.append(edit)
        return edit

    def redo(self):
        if not self._redo:
            return None
        edit = self._redo.pop()
        edit.apply_fn()
        self._undo.append(edit)
        return edit

    def history(self) -> list:
        return [str(e) for e in self._undo]

    # ------------------------------------------------------------- save ---
    def save(self, path=None) -> dict:
        report = engineio.save_map(self.map, path or self.path)
        self._saved_revision = self.revision
        return report

    def reload(self) -> None:
        """Re-read from disk, discarding history.

        Step 5 requires save-and-REOPEN, and a reopen that kept the old undo
        stack would let an undo re-apply an edit to a file that no longer has
        the state it was recorded against.
        """
        self.map = engineio.load_map(self.path)
        self._undo.clear()
        self._redo.clear()
        self._saved_revision = revision(self.map)
