# Contributing

Thank you for helping. This project stores people's market data, so correctness comes before speed, and speed before size.

How changes are made (commit messages, branches, pull requests, versions, the definition of done) is set out in
[docs/ENGINEERING.md](docs/ENGINEERING.md); the reasons behind the main design choices are in [docs/decisions/](docs/decisions/).
How code is written is set out in [docs/CODE_STYLE.md](docs/CODE_STYLE.md).

## Getting set up

```bash
git clone <this repository> && cd lobpack
LOBPACK_NATIVE=1 python -m pip install -e ".[test]"   # builds the C parts for this machine (-march=native); see setup.py
python -m pytest -q --pyargs lobpack.tests
python tools/fuzz_files.py --rounds 1000    # damaged files must give an error, never a crash
ruff check lobpack tools && ruff format --check lobpack tools    # style, see docs/CODE_STYLE.md
```

## Adding a venue

A venue turns one line of a recorded feed into messages and back. Subclass `lobpack.LevelFeed` (price levels) or `lobpack.OrderFeed` (individual orders), implement `sniff`, `configure`, `parse` and `render`, and decorate the class with `@lobpack.register`. The test `test_a_new_venue_needs_only_the_four_methods` in `lobpack/tests/test_all.py` is a complete example in about fifteen lines. Every line that does not come back byte for byte is kept as text automatically, so a venue can start simple.

Please add a small sample recording (a few hundred lines, from data you are allowed to share) and a round-trip test.

## Adding a table layout

Table layouts live in `lobpack/frames.py`. A new layout needs a writer, a reader, a round-trip test, and a section in `docs/SPEC.md`.

## Stable and experimental

| Part | Status |
|---|---|
| Raw recordings (`lobpack pack`, venues), the price-level layout, the column layout | **stable**: files written now will be read by every later version |
| The per-order ITCH layout (`lobpack.experimental.ordc`) and `scan_polars` | **experimental**: they work and are tested, but their layout or API may still change |

An experimental part becomes stable when its layout is written into `docs/SPEC.md`, a second implementation or independent review has checked the spec, and it has been fuzzed in CI for at least one release.

## Changing the file format

Any change to what is written to disk needs all of these:

- a new version tag in the file (a new section or block tag, or a new `schema` value in META);
- a reader for every older version, kept in `lobpack/legacy/` if necessary;
- an entry in `docs/SPEC.md` and `CHANGELOG.md`.

Old files must keep reading. See `docs/RELEASING.md`.

## Documentation

The documentation site is built with MkDocs Material from the Markdown files in `docs/` and a few root files (`README.md`,
`CONTRIBUTING.md`, `PROOFS.md`, `CHANGELOG.md`), which `tools/docs_hooks.py` includes so that each text lives in one place. The
API reference is generated from the docstrings, written in the numpy style.

```bash
python -m pip install -e ".[docs]"
mkdocs serve                                # preview at http://127.0.0.1:8000
mkdocs build --strict                       # what CI runs: any warning, such as a broken link, fails the build
```

## Benchmarks

Speed and size claims must come from the benchmark harness, with held-out data and the rules in `bench/DESIGN.md` (repeated runs, confidence intervals, cold and hot reads reported separately, every rival format at its own best settings). Please don't add numbers to the README that the harness did not produce.

## Pull requests

Keep them small and focused, with a Conventional Commit title, tests, and a note of what changed on disk, if anything. The
template asks for each of these. To check commit messages locally:

```bash
printf '#!/bin/sh\npython tools/check_commit_msg.py --file "$1"\n' > .git/hooks/commit-msg && chmod +x .git/hooks/commit-msg
```
