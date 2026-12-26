# Code style

Someone who has never seen a file should be able to read it from top to bottom and say what it does. Everything below serves that one
aim. If a rule makes a piece of code harder to read, say so in the pull request.

`lobpack/block_times.py` is the model to copy. [Where the rules come from](#where-the-rules-come-from) says what each rule rests on.

## Before and after

This is how the package used to choose the way a column of numbers is stored:

```python
def _shift(v):
    best=None
    for sh in range(0,21):
        hi=v>>sh;c=np.bincount(np.minimum(hi,255),minlength=256);pr=c[c>0]/len(v);bits=len(v)*(sh-float((pr*np.log2(pr)).sum()))+40*int((hi>=255).sum())
        if best is None or bits<best[0]-1e-9: best=(bits,sh)
    return best
```

The same steps, written for the next reader:

```python
def cheapest_split(values, fewest=0):
    """Find the number of low bits, at least ``fewest``, that makes a column smallest."""
    best = None
    for low_bits in range(fewest, MAX_LOW_BITS + 1):
        high = values >> low_bits
        counts = np.bincount(np.minimum(high, ESCAPE), minlength=ESCAPE + 1)
        share = counts[counts > 0] / len(values)
        entropy = -float((share * np.log2(share)).sum())
        n_escapes = int((high >= ESCAPE).sum())
        cost = len(values) * (low_bits + entropy) + ESCAPE_COST * n_escapes
        # A tie goes to fewer low bits, whatever the rounding.
        if best is None or cost < best.cost - 1e-9:
            best = Split(low_bits, cost)
    return best
```

## Names

A name says what a value is, and its unit if it has one. The same thing has the same name in every file:

| Name | What it is | Used to be |
|---|---|---|
| `recv_ns` | receive time of a message, nanoseconds | `T` |
| `exch_us` | exchange time of a message, microseconds | `ex` |
| `n_bids`, `n_asks` | rows of a message on each side | `nb`, `na` |
| `price` | price of a row in whole ticks | `P` |
| `size` | size of a row in whole units | `q`, `Q` |
| `n_messages`, `n_rows` | how many of them a table or block has | `M`, `n` |
| `row_start` | first row of each message | `J` |
| `block_start` | first message of each block | `cut` |

Use whole words. The short forms in this table are the only ones: `recv` and `exch` are what the public columns `ts_recv` and `ts_exch`
are called, and `n_` for a count is what scikit-learn's users know. One-letter names are fine for the counter of a single loop or inside a
one-line expression, and nowhere else. Say what a thing is, not what it is not (`is_sorted`, not `not_shuffled`).

## A module

From top to bottom: a docstring that explains the idea, imports, constants, private helpers (`_name`), then the public functions. Readers
meet the parts before the functions that use them.

- One module does one job. If its docstring needs the word "and", it may be two.
- Meaningful numbers are named constants at the top, with a comment that says what they are and, if they were measured, where.

## A function

- It does one thing. A public function reads as a short list of named steps.
- One statement a line, at most 88 characters.
- Unusual cases return or raise first, so that the main path is not nested.
- No code that is commented out. Git remembers it.
- Values that travel together become one object (a `NamedTuple` or a dataclass), not five parameters.
- Threads share data through a lock or a run-once, never through `volatile`.

## Docstrings and comments

- Everything public has a docstring in the NumPy style (summary, then Parameters, Returns, Raises and, where it helps, Examples): the
  documentation site is built from them. A private helper gets a line if its name does not say it all.
- A comment says why. If it has to say what, look for a better name first.
- Plain English and short sentences. Explain a term of the format where it first appears.

## Tests

One test checks one thing, and its name says which: `test_a_message_without_an_exchange_time`. Its body shows the case, not the machinery.

## C

The same rules, plus: a file is divided into blocks with a heading comment that says what the block is for, and every function says what
it returns when something goes wrong. What is not written to is `const`, so a variable without it warns the reader. Conditions the code
relies on are checked with `assert`, which says them better than a comment. Lines have at most 120 characters. The rules for portability
are in [Engineering rules](ENGINEERING.md#style).

## What is checked

`ruff check lobpack tools` and `ruff format --check lobpack tools` run on every pull request, with the settings in `ruff.toml`:

| Rule | Checks |
|---|---|
| `E70`, `E731` | one statement a line, no function hidden in an assignment |
| `E501` | at most 88 characters a line |
| `N`, `E741` | names in the usual Python form, no `l`, `O` or `I` |
| `C901` | no function with more than 10 branches |
| `D1` | a docstring on everything public (not in tests) |
| `I` | imports in order |
| `F`, `E9` | unused and undefined names, syntax errors |

Older files do not pass yet. They are listed in `ruff.toml`, and **the list may only get shorter**: a pull request that rewrites a
file takes it off, and a new file never goes on it.

The checker cannot tell a good name from a bad one. That is what the review is for.

## Where the rules come from

We compared the guides and settings of projects whose users are also ours (December 2026) and looked for experiments behind the rules.

| Rule | What it rests on |
|---|---|
| Whole words as names | [Hofmeister and others (2017)](https://www.se.cs.uni-saarland.de/publications/docs/HoSeHo17.pdf): 72 professional developers found defects 19% faster with words than with letters or abbreviations |
| A few fixed short forms | [Lawrie and others (2006)](https://www.cs.kent.edu/~jmaletic/cs63902/Papers/Lawrie07.pdf): words are understood best, but well-known abbreviations often do as well and are easier to remember |
| 88 characters in Python | NumPy, pandas, Polars, scikit-learn and PyArrow all use 88. Zarr uses 100 |
| 120 characters in C | [DuckDB](https://github.com/duckdb/duckdb/blob/main/CONTRIBUTING.md) |
| NumPy docstrings | Polars, xarray and Astropy check for the same style |
| Named constants, early returns, no commented-out code | DuckDB |
| `const`, assertions, positive names, code before comments | [Zstandard](https://github.com/facebook/zstd/blob/dev/CONTRIBUTING.md) |
| At most 10 branches | McCabe's limit from 1976. The weakest rule here: none of the projects above enforces it. Harder control flow does go with [longer reading times](https://arxiv.org/abs/2007.12520), but that was shown for another measure, which `ruff` does not have. We keep the limit as an alarm, because our old functions went far beyond it |
| Parts before the whole, one job a module | Our own choice, from reviews of this project |
