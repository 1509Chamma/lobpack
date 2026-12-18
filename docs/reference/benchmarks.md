# Benchmarks

`lobpack.benchmarks` measures any storage format against lobpack, Parquet, Arrow and Pcodec on the same tables, with the same
method. The [guide](../BENCHMARKS.md) shows how to run it from the command line, with a config file and with a format of your
own; this page documents the Python API.

```python
import lobpack.benchmarks as lb

results = lb.run(lb.builtin_formats(), lb.data.sample())
print(lb.scoreboard(results))
```

## Formats

::: lobpack.benchmarks.Format
    options:
      heading_level: 3

::: lobpack.benchmarks.Lobpack
    options:
      heading_level: 3

::: lobpack.benchmarks.PyArrowFormat
    options:
      heading_level: 3

::: lobpack.benchmarks.Parquet
    options:
      heading_level: 3

::: lobpack.benchmarks.ArrowIPC
    options:
      heading_level: 3

::: lobpack.benchmarks.Pcodec
    options:
      heading_level: 3

::: lobpack.benchmarks.builtin_formats
    options:
      heading_level: 3

::: lobpack.benchmarks.format_by_name
    options:
      heading_level: 3

## Running

::: lobpack.benchmarks.run
    options:
      heading_level: 3

::: lobpack.benchmarks.scoreboard
    options:
      heading_level: 3

::: lobpack.benchmarks.BenchmarkConfig
    options:
      heading_level: 3

## Datasets

::: lobpack.benchmarks.data
    options:
      show_root_heading: false
      heading_level: 3
