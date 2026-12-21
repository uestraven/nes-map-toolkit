# Watermill Village -- review copy

**This folder is yours.** Edit it freely: it is an independent copy with no link to anything else, so nothing you do here can change the engine checkout, the production game, or the toolkit's own test fixtures.

* made from: `fixtures/watermill-art`
* engine used to check it: `m2f5-complete-27-g431c76d-dirty` (`431c76d373c1`)
* four maps: Watermill Village in three periods, plus the mill interior

## Opening it

Run `./studio` in the repository root. It serves a local browser
editor on loopback and prints the URL; Ctrl+C stops it. See
`review/START-HERE.md`.

`review/edit-watermill.sh` opens the RETAINED Tkinter prototype
against the same copy, kept for comparison.

## If a save is refused

Nothing is written and your edits stay open. The editor offers to put a DRAFT outside this project; a draft is labelled `DRAFT-NOT-A-RESOURCE-TREE.md` and must not be compiled or shipped.

## Re-making it

`python3 tools/make_review_copy.py --engine <engine>` refuses to overwrite this folder once you have edited it. Pass `--force` if you really mean to throw your edits away.
