"""Benchmark configuration files.

A configuration is a TOML file (see ``default.toml`` next to this module, which holds the defaults) naming the formats, the
data and the measurement settings, so a run can be repeated or shared with one path instead of a long command. Command-line
options override the file.
"""
import dataclasses
import importlib
import pathlib

try:
    import tomllib
except ModuleNotFoundError:      # Python 3.10
    import tomli as tomllib

from . import data as _data
from .formats import format_by_name
from .runner import DEFAULT_RUNS

#: The configuration lobpack ships with; every key not in a user's file takes its value from here.
DEFAULT_CONFIG = pathlib.Path(__file__).resolve().parent / 'default.toml'
DATA_SOURCES = ('sample', 'itch', 'files')


def _load_toml(path):
    with open(path, 'rb') as f:
        return tomllib.load(f)


def _build_format(spec):
    """A Format from a built-in name or from "module:Class"."""
    if ':' in spec:
        module, _, cls = spec.partition(':')
        return getattr(importlib.import_module(module), cls)()
    return format_by_name(spec)


@dataclasses.dataclass
class BenchmarkConfig:
    """Settings of one benchmark run.

    Attributes
    ----------
    formats : list of str
        Built-in format names or ``"module:Class"`` for your own :class:`~lobpack.benchmarks.Format` subclasses.
    runs : int
        Timed runs per format and table.
    memory : bool
        Measure peak memory (Linux only).
    data : {"sample", "itch", "files"}
        Which data to use.
    itch_file : str, optional
        A local copy of the ITCH day, instead of downloading it.
    stocks : list of str, optional
        ITCH symbols instead of the benchmark's rule.
    files : list of dict
        Your own tables when ``data = "files"``: each with ``path``, ``kind`` and optionally ``name`` and ``rows``.
    json : str, optional
        Write the raw results here.
    profile_dir : str, optional
        Write detailed profiling here.
    """
    formats: list = dataclasses.field(default_factory=lambda: ['lobpack', 'parquet-zstd3', 'arrow-lz4', 'pcodec-l8'])
    runs: int = DEFAULT_RUNS
    memory: bool = True
    data: str = 'sample'
    itch_file: str = None
    stocks: list = None
    files: list = dataclasses.field(default_factory=list)
    json: str = None
    profile_dir: str = None

    @classmethod
    def load(cls, path=None):
        """Read a configuration file on top of the defaults.

        Parameters
        ----------
        path : str or path-like, optional
            A TOML file; without one, the defaults in ``default.toml``.

        Returns
        -------
        BenchmarkConfig

        Raises
        ------
        ValueError
            On an unknown key or data source.
        """
        merged = _load_toml(DEFAULT_CONFIG)
        if path:
            user = _load_toml(path)
            allowed = {f.name for f in dataclasses.fields(cls)} - {'itch_file', 'stocks'} | {'itch'}
            unknown = set(user) - allowed
            if unknown: raise ValueError(f'{path}: unknown settings {", ".join(sorted(unknown))}')
            itch = {**merged.get('itch', {}), **user.pop('itch', {})}
            merged.update(user); merged['itch'] = itch
        itch = merged.pop('itch', {})
        cfg = cls(**merged, itch_file=itch.get('file'), stocks=itch.get('stocks'))
        if cfg.data not in DATA_SOURCES: raise ValueError(f'data must be one of {", ".join(DATA_SOURCES)}, not {cfg.data!r}')
        return cfg

    def build_formats(self):
        """The Format objects named in ``formats``."""
        return [_build_format(spec) for spec in self.formats]

    def build_datasets(self, progress=print):
        """The datasets named in ``data``, as ``{name: (kind, table)}``."""
        if self.data == 'sample': return _data.sample()
        if self.data == 'itch': return _data.itch(self.itch_file, self.stocks, progress)
        if not self.files: raise ValueError('data = "files" needs at least one [[files]] table')
        return _data.from_files(self.files)
