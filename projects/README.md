# Projects

Studio creates projects here — one directory each, independent and writable.

Nothing automated writes to this directory. `tools/run_all.py` builds its
samples under `build/qualify/`, and the review samples in `review/` are the
Executive's; this is where **new** work goes.

Every project here is self-contained: no file in one is a symlink, so a save it
performs cannot reach the engine checkout, the source fixtures, or any other
project.
