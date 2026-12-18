# Getting started

lobpack stores limit order book data in files about half the size of Parquet, and gives every value back exactly. These pages
take you from nothing to your first file:

1. [Limit order books in brief](order-books.md): what an order book is, the two forms exchanges publish it in, and why the data
   compresses so well.
2. [Tables in pandas and Polars](tables.md): writing a DataFrame, reading it back, and what lobpack checks on the way.

When you are done, the [user guide](../user-guide/index.md) covers the rest: packing raw feed recordings, the options and
reading part of a file.

## Install

lobpack needs Python 3.10 or later and a C compiler (GCC or Clang on Linux and macOS, MSVC on Windows), on x86-64 or ARM.
It is not on PyPI yet, so install it from a
copy of the repository:

```bash
git clone https://github.com/1509Chamma/lobpack && cd lobpack
pip install ".[pandas]"          # lobpack with pandas and Polars
pip install ".[pandas,itch]"     # also Pcodec, which makes the experimental per-order layout smaller
```

Installing builds a portable copy of the C part, for any 64-bit processor. To build one for this processor only, which uses
AVX2 and BMI2 where it has them (on x86-64 the portable copy reads about a third slower):

```bash
LOBPACK_NATIVE=1 pip install .
```

Both builds write byte-identical files.

Check that it works:

```bash
python -c "import lobpack; print(lobpack.__version__)"
lobpack venues                   # the feed formats this installation knows
```
