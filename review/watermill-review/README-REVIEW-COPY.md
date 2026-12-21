# Watermill Village -- review copy

**This folder is yours.** Edit it freely: it is an independent copy with no link to anything else, so nothing you do here can change the engine checkout, the production game, or the toolkit's own test fixtures.

* made from: `fixtures/watermill-art`
* engine used to check it: `m2f5-complete-21-g2e746a1` (`2e746a18a674`)
* four maps: Watermill Village in three periods, plus the mill interior

## Opening it

Windows: double-click `review\Edit-Watermill.cmd`.
Linux or macOS: run `review/edit-watermill.sh`.

## If a save is refused

Nothing is written and your edits stay open. The editor offers to put a DRAFT in `review/drafts/`; a draft is labelled `DRAFT-NOT-A-RESOURCE-TREE.md` and must not be compiled or shipped.

## Re-making it

`python3 tools/make_review_copy.py --engine <engine>` refuses to overwrite this folder once you have edited it. Pass `--force` if you really mean to throw your edits away.
