---
title: Home
hide:
  - navigation
---

<!-- github-only -->
> This is the home page of the Carnet documentation site, built with MkDocs (`mkdocs serve` from the repository root). Parts of
> it are taken from the [README](../README.md) when the site is built.
<!-- /github-only -->

<div class="lp-hero" markdown>

![Carnet logo](assets/logo.svg)

# Carnet

<p class="lp-tagline">Compact, lossless storage for limit order book data, read straight back into pandas or Polars.</p>

</div>

**Store full-depth limit order book data in about half the space of Parquet, losslessly.** Anyone who records market data for
research soon finds the recordings outgrowing their disks, and the monthly bill for storage growing with them. Carnet is an
open file format built for one kind of data, the limit order book. It uses the structure of that data to keep every update
exactly, in far fewer bytes than general-purpose formats manage.

The name is said "car-nay". A *carnet* is a notebook, and in French the order book is the *carnet d'ordres*.

!!! warning "Experimental until peer review"
    The price-level layout is stable: files written today will keep reading. The per-order layout is experimental and may
    change. It runs on Linux, macOS and Windows, on x86-64 and on ARM. Keep your raw recordings until you trust Carnet with your data.

## Install

```bash
git clone https://github.com/1509Chamma/carnet && cd carnet
pip install .                    # builds the C part for your machine
pip install ".[pandas,itch]"     # with pandas, Polars and Pcodec for the per-order layout
```

Carnet is not on PyPI yet, so it is installed from a copy of the repository.

## In thirty seconds

```python
import pandas as pd
import carnet

book = pd.DataFrame({                        # two messages of a price-level feed
    "ts_recv": [1_700_000_000_000_000_000] * 3 + [1_700_000_000_050_000_000] * 2,
    "ts_exch": [1_699_999_999_998_000_000] * 3 + [1_700_000_000_049_000_000] * 2,
    "msg":     [0, 0, 0, 1, 1],              # rows of one message share a number
    "side":    [1, 1, -1, 1, -1],            # 1 bid, -1 ask
    "price":   [100.25, 100.20, 100.30, 100.25, 100.35],
    "size":    [1.5, 3.0, 2.0, 0.0, 0.75],   # 0 removes the level
})

carnet.write(book, "book.carnet")          # read back and checked before it is written
same = carnet.read_pandas("book.carnet")   # or read_polars, or read for numpy arrays
assert same.equals(book)                     # every value and dtype comes back exactly
```

The table's column names tell Carnet that this is price-level data, so it is stored with the order-book codec. Any other
table of numbers is stored too, column by column. [Getting started](getting-started/index.md) walks through it.

<div class="grid cards" markdown>

-   :material-rocket-launch-outline: **Getting started**

    ---

    Limit order books in brief, and writing your first tables from pandas and Polars.

    [:octicons-arrow-right-24: Getting started](getting-started/index.md)

-   :material-book-open-variant: **User guide**

    ---

    The table layouts, packing raw feed recordings, the options and reading only part of a file.

    [:octicons-arrow-right-24: User guide](user-guide/index.md)

-   :material-code-braces: **API reference**

    ---

    Every public function and class, generated from the docstrings.

    [:octicons-arrow-right-24: API reference](reference/index.md)

-   :material-chart-bar: **Benchmarks**

    ---

    How Carnet is measured against Parquet, Arrow, Pcodec and specialised tools, and where others win.

    [:octicons-arrow-right-24: Benchmarks](benchmark-results.md)

-   :material-file-document-outline: **Format specification**

    ---

    Every byte of the file, so that another implementation can read it.

    [:octicons-arrow-right-24: Specification](SPEC.md)

-   :material-sigma: **Proofs and open problems**

    ---

    Lower bounds checked in Lean 4, and measured patterns nobody has explained yet.

    [:octicons-arrow-right-24: Proofs](proofs.md)

</div>

## Why it exists

<!-- include: ../README.md#why-it-exists -->

## How it compares

<!-- include: ../README.md#how-it-compares -->

## How this was built

<!-- include: ../README.md#how-this-was-built -->
