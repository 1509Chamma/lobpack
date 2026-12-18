"""Run the lobpack storage benchmark and print a scoreboard.

    python -m lobpack.benchmarks                          # the offline sample
    python -m lobpack.benchmarks --config my.toml         # settings from a file (see lobpack/benchmarks/default.toml)
    python -m lobpack.benchmarks --data itch --stocks AAPL,MSFT --profile-dir profile/
"""
import argparse
import json
import sys

from .config import DATA_SOURCES, BenchmarkConfig
from .runner import run, scoreboard


def _parser():
    p = argparse.ArgumentParser(prog='python -m lobpack.benchmarks', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--config', help='a TOML configuration file; the options below override it')
    p.add_argument('--data', choices=DATA_SOURCES, help='sample (offline), itch (Nasdaq ITCH day, downloaded once) or files (from --config)')
    p.add_argument('--itch-file', help='a local copy of the ITCH .gz instead of downloading it')
    p.add_argument('--stocks', help='comma-separated ITCH symbols instead of the benchmark rule')
    p.add_argument('--formats', help='comma-separated formats: built-in names or module:Class')
    p.add_argument('--runs', type=int, help='timed runs per format and table')
    p.add_argument('--no-memory', action='store_true', help='skip the peak-memory measurements')
    p.add_argument('--json', help='write the raw results here')
    p.add_argument('--profile-dir', help='write every timing and a cProfile of each write and read here')
    return p


def _apply_overrides(cfg, args):
    if args.data: cfg.data = args.data
    if args.itch_file: cfg.itch_file = args.itch_file
    if args.stocks: cfg.stocks = args.stocks.split(',')
    if args.formats: cfg.formats = args.formats.split(',')
    if args.runs is not None: cfg.runs = args.runs
    if args.no_memory: cfg.memory = False
    if args.json: cfg.json = args.json
    if args.profile_dir: cfg.profile_dir = args.profile_dir
    return cfg


def main(argv=None):
    """Command-line entry point; returns 0 on success."""
    args = _parser().parse_args(argv)
    cfg = _apply_overrides(BenchmarkConfig.load(args.config), args)
    log = lambda message: print(message, file=sys.stderr)
    results = run(cfg.build_formats(), cfg.build_datasets(log), runs=cfg.runs, memory=cfg.memory, profile_dir=cfg.profile_dir, progress=log)
    print(scoreboard(results))
    if cfg.json:
        with open(cfg.json, 'w') as f: json.dump(results, f, indent=1)
    return 0


if __name__ == '__main__':
    sys.exit(main())
