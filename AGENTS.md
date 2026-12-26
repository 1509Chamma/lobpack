# Notes for AI agents working on lobpack

Much of lobpack is written by AI agents under human review. These notes keep that work consistent; humans are welcome to read them.

- **Rules first.** Follow `docs/ENGINEERING.md`: Conventional Commit messages (checked by `tools/check_commit_msg.py`), one change
  per branch named `<type>/<description>`, package changes only through pull requests, and the definition of done.
- **Readable first.** `docs/CODE_STYLE.md` is binding, with `lobpack/block_times.py` as the model. Dense code is not finished code.
- **Two tracks.** Research (ideas, measurements, proofs) lives in `bench/proto/` and `bench/results/` and may land on `main`
  directly as `research:` commits; it never changes the package. Engineering changes the package, on a branch, and needs a pull
  request with evidence.
- **Never break old files.** Every file written by an earlier version must keep reading (golden files in
  `lobpack/tests/golden/`). Changes to what is written need a new flag or tag, a reader for the old form, and `docs/SPEC.md`.
- **Numbers need a source.** Sizes and speeds come from scripts under `bench/` with the method in `bench/DESIGN.md`. Timing needs
  a quiet machine: if other agents share it, measure sizes and correctness only and leave timing to the one agent that owns the
  machine. Record negative results as carefully as positive ones.
- **Gates before a pull request:** `python -m pytest -q --pyargs lobpack.tests` in a clean install with `.[pandas,itch]`,
  `ruff check lobpack tools`, `ruff format --check lobpack tools`, `python tools/fuzz_files.py --rounds 300` (and `--reseal`), and AddressSanitizer runs for C changes.
- **Wording.** Plain English in docs and comments; no internal session or round numbers anywhere in the repository except result
  file names under `bench/`.
- **Never** push to `main` past review once the project leaves scaffolding, publish anything, or make the repository public
  without the maintainer's explicit yes.
