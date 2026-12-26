# API reference

Everything below is generated from the docstrings in the code, so it always matches the installed version. Everything but the
benchmark is available straight from `import lobpack`; the benchmark is `import lobpack.benchmarks`.

| Area | What it covers |
|---|---|
| [Tables](tables.md) | `write`, `read`, `read_pandas`, `read_polars`, `scan_polars`, `schema`: DataFrames in and out |
| [Recordings](recordings.md) | `pack`, `unpack`, `load`, `meta`: raw feed recordings, byte for byte |
| [Venues](venues.md) | `register`, `LevelFeed`, `OrderFeed` and the message classes: teaching lobpack a new feed |
| [Build](build.md) | `cpu_features`: which copy of the C core this process runs |
| [Benchmarks](benchmarks.md) | `lobpack.benchmarks`: `Format`, `run`, `scoreboard`, `BenchmarkConfig` and the datasets: measuring any format |
| [Inside the format: times](block-times.md) | `lobpack.block_times`: how a block stores the times of its messages, for people who work on the format |

The command line is described in the [user guide](../user-guide/recordings.md#on-the-command-line) and by `lobpack --help`.

Parts marked experimental (`scan_polars`, the `itch` layout, `lobpack.experimental`) work and are tested, but may change in a
later version without notice.
