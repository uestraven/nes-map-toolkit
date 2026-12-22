# MAP-4-HQ-001 / 002 — corrective work package

**Both corrections, one package. Baseline `f2962da`.**

---

## 0. The short version

Headquarters found two defects and both are confirmed, reproduced and fixed.

**HQ-001 — the maximum legal map was computed from two constraints out of
five.** `biggest_that_fits()` checked the configured width maximum and the
aggregate bank, and nothing else: the height maximum was the literal `128`
rather than the configured value, and **the per-map encoded budget was not
checked at all**. So the tool proposed 61×128 — a map that fits the
8,192-byte bank and is refused by the compiler for exceeding the 8,000-byte
per-map limit. HQ's three figures now reproduce to the byte.

**HQ-002 — the qualification suite replaced the Executive's review projects
every time it ran.** `run_all.py` invoked both sample generators with `--force`
on their default paths, which are `review/watermill-review` and
`review/watermill-map4`. Qualification now writes to `build/qualify/` and never
names a path under `review/` at all; the suite snapshots every review project
before its first step and verifies byte-identity after its last one, on a
failing run as well as a passing one.

**And two further defects the corrections exposed**, both of which had been
quietly making the system worse:

* **`export.tree_hashes` never skipped files, only directories** — so both
  generators, which pass their own metadata filename in `skip`, were not
  skipping it. The stamp was absent from the file list it recorded and present
  in every later comparison, so **every generated sample reported itself as
  "edited" from the moment it was made**. The guard that was supposed to
  protect authored work had therefore never once run on a sample that really
  was untouched — `--force` was the only way anyone ever regenerated anything,
  which is precisely how the `--force` in `run_all.py` came to look harmless.
* **Every map Studio created was unexportable.** `project.new_map` omitted
  `palette`, which the validator requires. A project save has no gates, so a
  new map saved perfectly well and was then refused — `palette is None,
  expected 0-3` — the first time anybody pressed Export. Found by HQ-001's
  requirement that the measured fixtures pass *actual compiler validation*.

```
headless    61 + 40 + 51 + 25 + 32 + 23 + 35 + 37 + 17 = 321 tests, 0 failed
            tests/test_preserve.py is new: 17 of 17
browser     checks A-Q: 459 of 459
hardware    MAP-4 check F 17/17, MAP-4-R2 check F 25/25, in Mesen 2.1.1
measured    check G: nothing over budget on any legal map size
preserved   review projects byte-identical on a passing run AND an aborted one
everything  python3 tools/run_all.py --engine build/engine-m2f6
            -> 37 of 37 steps passed
```

---

## 1. Revisions

| | |
|---|---|
| baseline | **`f2962da`** — MAP-4-R1 closure, as HQ specified |
| this package | one commit on top of it; nothing pushed |
| engine | **`m2f6-complete`, commit `81436ee2cc40b6db1b9d70fc5ed6158e678d35a4`**, the revision HQ measured against — a read-only `git archive` in `build/engine-m2f6/` |
| host | Amazon Linux 2, Linux 5.10.276 x86-64, Python 3.15.2, Firefox 153.8.0esr |

---

## 2. HQ-001 — the maximum legal map

### What was wrong

```python
w_max = int(limits.get("max_map_width_metatiles", 255))
h_max = 128                                  # not the configured value
...
if capacity.hypothetical(w, h)["total"] + 2 <= bank:   # the only budget test
```

Two constraints. There are five, and the engine's configuration states all of
them.

### What it is now

`biggest_that_fits()` no longer does arithmetic of its own. It asks
`project.size_guidance()` — the same function the capacity panel and **New
Map** use — with `existing_bytes=0`, which is what "a map that would be alone
in the project" means. One implementation, so the tool and the product cannot
disagree. `size_guidance()` itself now enforces all five:

| | from | checked before |
|---|---|---|
| at least one screen | `viewport_metatiles_x/y` | yes |
| width maximum | `max_map_width_metatiles` | yes |
| height maximum | `max_map_height_metatiles` | **no — was the literal 128** |
| **per-map encoded budget** | `max_map_encoded_bytes` | **no — not at all** |
| aggregate bank + map table | engine bank size, `+2` per map | yes |

No dimension and no budget is written into either function.

### HQ's figures, reproduced

Measured against engine `81436ee`, excluding map-table entries, zero NPCs and
zero transitions — exactly HQ's basis:

| | encoded | verdict | why |
|---|---:|---|---|
| 255 × 31 | **7,990** | **valid** | — |
| 61 × 128 | **8,087** | **invalid** | exceeds the 8,000-byte per-map budget |
| 60 × 128 | **7,959** | **valid** | — |

`tests/test_preserve.py::headquarters_figures_reproduce_exactly` asserts all
three as the specification, and
`a_map_that_fits_the_bank_but_not_the_per_map_limit_is_refused` states the
8,087-byte case on its own, because it is the defect: it checks that the
refusal **names the per-map limit** and **does not blame the bank**, which is
not the problem.

**The largest legal maps are therefore 255 × 31 (widest) and 60 × 128
(tallest).**

### The product had the same hole

`size_guidance` is what **New Map** shows while a designer types a size. Before
this correction Studio would have accepted a 61 × 128 map and let them draw it,
and the compiler would have refused it afterwards.
`studio_will_not_create_a_map_the_compiler_would_refuse` asserts the refusal
through `Session.create_map`, not just through the arithmetic.

### Re-measured, and compiler-validated first

Every fixture the responsiveness tool measures is now put through the **actual
three export gates** before a stopwatch starts; a figure measured on a map the
engine would refuse is a figure about nothing. All three legal fixtures pass.

| p95 ms | 32×24 fixture | 255×31 widest | 60×128 tallest |
|---|---:|---:|---:|
| redraw at 1× | 3 | 20 | 21 |
| redraw at 2× | 5 | 43 | 47 |
| pencil, one cell | 61 | 72 | 65 |
| pencil, a 16-cell drag | 69 | 57 | 51 |
| fill, a 12×8 region | 61 | 65 | 54 |
| **terrain preview, one pointer move** | **48** | **93** | **88** |
| terrain apply, 12 cells | 48 | 87 | 47 |
| building preview, 5×4 | 83 | 54 | 48 |
| snapshot with rows | 65 | 11 | 10 |
| project save | 76 | 124 | 109 |

12 repeats each, every clock inside the page. Budgets stated before the
numbers: p95 ≤ 100 ms instant, ≤ 250 ms acceptable, > 1000 ms a defect.
**Nothing exceeds budget on any legal map size.** The worst interactive figure
is a terrain preview at **93 ms p95** on the widest legal map.

### Historical measurements retained as stress evidence

The 61 × 128 figures are **kept and re-measured**, labelled in the report and
the JSON as `legal: false`, excluded from the verdict and from compiler
validation — the compiler would, correctly, refuse that fixture. They are
worth having: they say how much headroom there is past the legal maximum
(terrain preview 96 ms p95, redraw at 2× 47 ms), and they are the sizes the
uncorrected tool proposed, so the record shows what was measured before and
why it was not a legal map.

Full tables: `evidence/map4-responsiveness/RESPONSIVENESS.md`, raw figures in
`responsiveness.json`.

---

## 3. HQ-002 — the Executive's projects

### What was wrong

```python
steps.append(run("make the independent review copy",
                 [py, "tools/make_review_copy.py", "--engine", engine,
                  "--force"]))          # default --out is review/watermill-review
...
steps.append(run("MAP-4: build the review sample",
                 [py, "tools/make_map4_sample.py", "--engine", engine,
                  "--force"]))          # default --out is review/watermill-map4
```

Every qualification run replaced both review projects. And the guard that was
meant to stop that could not have:

```python
if out.exists() and stamp_path.is_file() and not a.force:
    ...compare the fingerprint, refuse if it differs...
shutil.rmtree(out)                      # unconditional
```

Read the condition the other way round: **if the stamp file was missing, the
comparison was skipped and the delete ran anyway.** A project with no generator
metadata — made by hand, restored from a backup, copied without its dotfiles,
stamped under an older name — was the single case that got destroyed without
being looked at. The protection was strongest for projects the generator made
and absent for projects it did not.

### What it is now

**One guard, shared** — `tools/samples.py`:

* **absent, unreadable or incomplete metadata all mean PROTECTED.** A stamp
  that will not parse, or that carries no file list, is treated exactly like
  one that is not there.
* **an edited tree is protected**, and a file *added* beside an unedited one
  counts as an edit.
* **`--force` does not delete authored work either.** When the tree is
  unedited and stamped there is nothing to lose and it is removed. In every
  other case — edited, unstamped, unreadable — `--force` **moves it aside** to
  a timestamped neighbour and prints where it went. An explicit reset is a
  deliberate act; it is not a licence to make somebody's afternoon
  unrecoverable.

**Qualification writes to `build/qualify/`.** Both generators, the MAP-3 GUI
walkthrough and the MAP-3 acceptance ROM are pointed there.
`the_qualification_suite_names_no_review_path` is a **static audit** of
`run_all.py`: any `review/...` string in a command it assembles fails the test,
whatever guard sits downstream.

**The suite safeguards review projects around itself.** Before the first step
it hashes every project under `review/` — **including `.nesmap-studio`, the
editor's own unfinished project save, and the stamps**, which `tree_hashes`
skips by default and which are exactly the things a qualification run must not
disturb. After the last step it verifies byte-identity and **fails the run** if
anything differs. That verification is in the `finally` path: a bogus
`--engine` used to abort the suite inside its own setup, before the check, so
the one run that most needed the evidence produced none.

### The audit HQ asked for

Enforced rather than claimed: `every_tool_that_clears_a_target_goes_through_the_guard`
scans every tool in `tools/`. Any tool that removes or moves a destination and
does not route through `samples.guard` fails the test, unless it is on an
explicit exemption list of tools that compute their own `build/` work directory
and can never be pointed at a project. Findings:

| | |
|---|---|
| `make_review_copy.py`, `make_map4_sample.py` | **were destructive**, now guarded |
| `gui_map3.py` | takes `--root` from a review path by default but **copies it into a temp tree** and edits the copy — read-only on the source |
| `run_map3_acceptance.py` | same: `--source` is copied, never written |
| 16 others that call `rmtree` | all on `build/` paths they compute themselves |

### Evidence

| | |
|---|---|
| `evidence/review-integrity/passing-run.json` | a complete, passing qualification suite |
| `evidence/review-integrity/failed-run.json` | a run that **aborted** — bogus `--engine`, four failed steps and a `FileNotFoundError` — with review projects still `IDENTICAL` |
| `evidence/review-integrity/failed-run.log` | the failing run's output |
| `evidence/review-integrity.json` | whatever the most recent run produced |

Each artifact records `qualification_result`, the failed step labels, the file
count per project before and after, and any differences.

And in the suite itself:
`a_populated_review_project_survives_the_generators` populates a review project
the way a designer would leave one — an authored stroke, a cottage over Carter,
a moved character, a river drawn by the rules, a promoted playable export and
unfinished work saved on top of it — then runs both generators exactly as
`run_all.py` runs them, `--force` included, and asserts the project is
**byte-identical**. `a_review_project_with_no_metadata_at_all_is_left_alone`
does the same for the case that used to be deleted silently.

---

## 4. The two defects the corrections exposed

**4.1 — `export.tree_hashes` skipped directories only.** Its `skip` argument
filtered `dirnames` and the directory parts of each path, never the filename,
so a caller passing a *file* name was silently not skipping it. Both
generators do exactly that, to keep their own metadata stamp out of the
fingerprint they write into it. Consequences, in order: the stamp was absent
from the list it recorded; it was present in every later comparison; every
sample therefore declared itself edited from the moment it was made; `--force`
became the only way to regenerate anything; and the `--force` in `run_all.py`
looked like routine hygiene rather than the destructive act it was. One
missing `if name in skip: continue`.

**4.2 — every map Studio created was unexportable.** `project.new_map` omitted
`palette`, a required field. The only test of a new map checked that it
**saved**, and a project save has no gates by design, so nothing failed until
an export — which no test performed on a newly created map. The map's palette
now comes from its fill terrain's own palette, so a grass map gets grass's,
and `a_map_studio_creates_actually_exports` validates **and exports** it. The
same omission was duplicated in the responsiveness tool's hand-rolled fixture
record; that record is gone and the tool calls `project.new_map` like
everything else.

---

## 5. Regression results

```
tests/test_toolkit.py      61 / 61
tests/test_map1.py         40 / 40
tests/test_map2.py         51 / 51
tests/test_map3.py         25 / 25
tests/test_studio.py       32 / 32
tests/test_diagnostics.py  23 / 23
tests/test_map4.py         35 / 35
tests/test_map4r2.py       37 / 37
tests/test_preserve.py     17 / 17      <- new
tools/studio_checks.py     459 / 459    (browser, groups A-Q)
MAP-4 check F              17 / 17      (Mesen, rule-shaped map)
MAP-4-R2 check F           25 / 25      (Mesen, moved character)
MAP-4 check G              within budget on every legal size
```

All MAP-4, MAP-4-R1 and MAP-4-R2 coverage is retained; nothing was removed to
make room. One existing assertion was tightened rather than left passing:
`new_map_size_guidance_names_the_real_limits` checked `problems[0]` alone and
would have gone on passing while the per-map limit went unchecked.

---

## 6. Remaining limitations

* **The responsiveness figures are from one host**, named in §1. They are a
  measurement, not a guarantee elsewhere; the tool is in `run_all.py` so any
  host can produce its own.
* **A near-bank-limit map has to be alone in its project.** The fixture's four
  maps already occupy 2,930 bytes, so the widest and tallest legal maps are
  measured in projects containing only themselves. That is the cartridge, not
  Studio.
* **`--force` still exists, and still means it.** On an unedited, correctly
  stamped sample it deletes without keeping a copy, because there is nothing
  authored to keep. That is the one deletion path left and it is the one case
  where nothing can be lost.
* **The static audit is a static audit.** It catches a tool that clears a
  user-named target without the guard and a review path named in `run_all.py`.
  It cannot catch a tool that writes into a project without clearing it first;
  the suite's own before/after verification is what covers that, and it covers
  it for every path at once.
* **Review projects are protected, not backed up.** Nothing in this package
  copies them anywhere. Protection means "the suite does not touch them and
  proves it", not "the suite can put them back".
* **Representative edits are asserted in a temporary copy, not in `review/`
  itself.** The suite reports on whatever the real review projects contain; it
  does not add edits to them to make a better demonstration, because that would
  be the thing it exists to prevent.
