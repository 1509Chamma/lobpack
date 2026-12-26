"""A standard benchmark for order book storage formats.

Any format can take part: subclass :class:`Format` with a name, a writer and a reader, then run the suite.

    import lobpack.benchmarks as lb

    class MyFormat(lb.Format):
        name = "myformat"
        kinds = ("levels", "orders")              # the kinds of table it can store
        def write(self, table, kind):             # dict of numpy columns -> bytes
            ...
        def read(self, data, kind):               # bytes -> dict of numpy columns, exactly as written
            ...

    results = lb.run([MyFormat(), *lb.builtin_formats()], lb.data.sample())
    print(lb.scoreboard(results))

For every format and table the suite measures the file size, write and read time (formats take turns, several runs, median
and worst) and peak extra memory (each in a fresh process, on Linux), and checks that reading gives back every value
exactly. Settings can live in a TOML file (:class:`BenchmarkConfig`, ``default.toml``), and ``python -m lobpack.benchmarks``
runs it from the command line. See docs/BENCHMARKS.md.

Modules
-------
formats
    :class:`Format` and the built-in adapters (lobpack, Parquet, Arrow IPC, Pcodec).
data
    The datasets: the shipped sample, synthetic feeds, your own files and the Nasdaq ITCH day.
runner
    :func:`run` and :func:`scoreboard`.
config
    :class:`BenchmarkConfig`, read from TOML files.
"""
from . import data
from .config import BenchmarkConfig
from .formats import (
    ArrowIPC,
    Format,
    Lobpack,
    Parquet,
    Pcodec,
    PyArrowFormat,
    builtin_formats,
    format_by_name,
)
from .runner import run, scoreboard

__all__ = ['Format', 'Lobpack', 'PyArrowFormat', 'Parquet', 'ArrowIPC', 'Pcodec', 'builtin_formats', 'format_by_name',
           'run', 'scoreboard', 'BenchmarkConfig', 'data']
