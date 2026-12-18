# Engineering rules

How work gets into this repository. The aim is a history that anyone can read later: what changed, why, and what evidence
backed it. These rules apply to everyone, human or AI.

## The two tracks

**Research** asks whether an idea could help: a lower bound, a new way to code a column, a measurement of how order books
behave. Research lives in `bench/` (scripts in `bench/proto/`, write-ups in `bench/results/`, open questions in
`bench/LITERATURE_GAPS.md`) and never changes the package on its own. Negative results are recorded as carefully as positive ones.

**Engineering** puts an idea into the package. It happens on a branch, comes in through a pull request and only lands when the
benchmark shows the gain and every check passes. A research result becomes an engineering change only if it matters in practice.

## Branches

`main` always builds, passes CI and reads every file any earlier version wrote. Work happens on short-lived branches named
`<type>/<short-description>`, with the same types as commit messages: `feat/snapshot-layout`, `perf/blockwise-readback`,
`fix/windows-build`, `docs/benchmark-guide`, `research/full-market-replay`.

## Commit messages

We follow [Conventional Commits](https://www.conventionalcommits.org/):

```
<type>(<scope>): <what the commit does, imperative, lower case, no full stop, at most 72 characters>

<why: the problem, the reasoning and the evidence, wrapped at 72 characters. Mention numbers with the
benchmark file they came from. Say if the file format changed.>

<footers, e.g. "Refs: #12" or "BREAKING CHANGE: files written by this version need ...">
```

Types:

| Type | Use it for |
|---|---|
| `feat` | a new capability for users (a layout, an API, a venue) |
| `fix` | a bug fix |
| `perf` | faster, smaller or leaner, with the numbers in the body |
| `refactor` | a code change that changes no behaviour and no bytes |
| `test` | tests only |
| `docs` | documentation only |
| `bench` | the benchmark harness, its data scripts or a recorded result |
| `research` | a study under `bench/proto` or `bench/results` that does not touch the package |
| `build` / `ci` | packaging, compiler flags, workflows |
| `chore` | anything else that users never see |

Scopes name the part touched: `levels` (the price-level codec), `orders` (the per-order codec), `frames` (the DataFrame
layer), `cli`, `spec`, `proofs`, `bench`. Examples:

```
perf(levels): read the written file back one block at a time

The read-back check held the whole decoded table, which was a third of
the peak write memory. Peak memory on one thread falls from 89 to 43 MB
(Coinbase ETH) and from 148 to 82 MB (Bybit BTC); writes are 11-31 ms
faster in paired runs (bench/results/r81_write_memory.txt). Files are
unchanged.
```

```
feat(frames): add the snapshot layout for sampled books
```

A change to what is written on disk is always called out in the body, and a change that makes new files unreadable by older
versions carries a `BREAKING CHANGE:` footer. Never mention internal work-session numbers in messages, code or docs.

## Pull requests

Every change to the package comes in as a pull request, and every pull request:

- does one thing, with a title in the commit format above (it becomes the squash-merge commit);
- fills in the template: what changed, why, evidence, and what changed on disk;
- passes CI (tests on Linux, the fuzzer under AddressSanitizer, the Lean proofs);
- for `perf` changes, links a paired benchmark run showing the gain is larger than the noise;
- is reviewed before it is merged. Merges are squash merges, so `main` reads as one commit per change.

## Versions and the changelog

Versions follow [Semantic Versioning](https://semver.org/). Until 1.0, the minor version (0.**x**.0) goes up when the file
format or the public API changes and the patch version (0.x.**y**) for everything else. 1.0 comes with peer review.

`CHANGELOG.md` follows [Keep a Changelog](https://keepachangelog.com/): every pull request that users would notice adds a line
under **Unreleased**, in one of Added, Changed, Performance, Fixed, Removed or Format. `docs/RELEASING.md` describes cutting a
release.

## Decisions

Decisions that shape the format or the project are written down in `docs/decisions/` as short records (context, decision,
consequences), numbered in order. A decision is never edited after it is accepted; a later record supersedes it.

## Definition of done

A change is done when:

1. the tests pass, and new behaviour has a test;
2. files written by every earlier version still read (the golden files in `lobpack/tests/golden/` check this);
3. damaged files still give an error, never a crash (`tools/fuzz_files.py`);
4. speed or size claims come from `bench/` with the method in `bench/DESIGN.md`;
5. `docs/SPEC.md`, `docs/USAGE.md` and `CHANGELOG.md` say what changed.

## Style

- **Docstrings.** Every public module, class and function has a docstring in the NumPy style (summary line, then Parameters,
  Returns, Raises and, where it helps, Examples), because the documentation site is built from them. Private helpers get at
  least one line saying what they are for.
- **Order within a module.** Docstring, imports, constants, private helpers (`_name`), then the public API. Readers meet the
  building blocks before the functions that use them.
- **No magic numbers.** Tunable or meaningful values are named constants at the top of the module, with a comment saying what
  they are and, where measured, where the measurement is.
- **Small functions.** A function that does several things is split into named steps; a public function should read as a short
  list of those steps.
- **Lint.** `ruff check` must pass (configured in `pyproject.toml`). Older modules still use a denser style; they are brought in
  line when they are next changed.
- **C.** C is C11 and builds with GCC, Clang and MSVC: builtins, 128-bit arithmetic, attributes and exported symbols go through
  `lobpack/portable.h`, and anything that needs AVX2 or BMI2 has a plain C fallback chosen at compile time (`-DNOSIMD` forces
  it) that gives the same bytes. On x86-64 both are built, as a baseline and an x86-64-v3 copy of each library, and the
  processor picks one at import (`docs/decisions/0007-runtime-cpu-dispatch.md`).
- **Comments** say why, not what, and carry measurements with their source where a choice was measured.
