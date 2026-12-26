# Benchmarks

`carnet.benchmarks` measures any storage format against Carnet, Parquet, Arrow and Pcodec on the same tables, with the same
method. The [guide](../BENCHMARKS.md) shows how to run it from the command line, with a config file and with a format of your
own; this page documents the Python API.

```python
import carnet.benchmarks as lb

results = lb.run(lb.builtin_formats(), lb.data.sample())
print(lb.scoreboard(results))
```

## Formats

::: carnet.benchmarks.Format
    options:
      heading_level: 3

::: carnet.benchmarks.Carnet
    options:
      heading_level: 3

::: carnet.benchmarks.PyArrowFormat
    options:
      heading_level: 3

::: carnet.benchmarks.Parquet
    options:
      heading_level: 3

::: carnet.benchmarks.ArrowIPC
    options:
      heading_level: 3

::: carnet.benchmarks.Pcodec
    options:
      heading_level: 3

::: carnet.benchmarks.builtin_formats
    options:
      heading_level: 3

::: carnet.benchmarks.format_by_name
    options:
      heading_level: 3

## Running

::: carnet.benchmarks.run
    options:
      heading_level: 3

::: carnet.benchmarks.scoreboard
    options:
      heading_level: 3

::: carnet.benchmarks.BenchmarkConfig
    options:
      heading_level: 3

## Datasets

::: carnet.benchmarks.data
    options:
      show_root_heading: false
      heading_level: 3
