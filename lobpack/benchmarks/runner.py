"""Running the benchmark: measuring formats on tables and printing the scoreboard.

For every format and table, :func:`run` measures the file size, checks that reading gives back every value exactly, times
writing and reading (the formats take turns within each run, so a slow moment on the machine does not land on one format
only), and measures the peak extra memory of one write and one read, each in a fresh process (Linux only). With a profile
directory it also keeps every single timing and a cProfile of one write and one read per format.
"""
import cProfile
import json
import pathlib
import pstats
import statistics
import sys
import time

import numpy as np

#: Timed runs per format and table when the caller does not choose.
DEFAULT_RUNS = 5
#: Lines of each cProfile summary kept in the text report.
PROFILE_TOP_LINES = 25
_NS_PER_S = 1e9
_KB_PER_MB = 1024.0


# ---------------------------------------------------------------------------------------------------------------- exactness
def _int_columns_equal(x, y):
    """Integer columns of possibly different dtypes, compared without any value passing through a float."""
    x_neg, y_neg = (x < 0) if x.dtype.kind == 'i' else None, (y < 0) if y.dtype.kind == 'i' else None
    if x.dtype.kind == 'u' and y_neg is not None:
        if y_neg.any(): return False
        return np.array_equal(x.astype(np.uint64), y.astype(np.uint64))
    if y.dtype.kind == 'u' and x_neg is not None:
        if x_neg.any(): return False
        return np.array_equal(x.astype(np.uint64), y.astype(np.uint64))
    wide = np.uint64 if x.dtype.kind == 'u' else np.int64
    return np.array_equal(x.astype(wide), y.astype(wide))


def _columns_equal(x, y):
    """True only if every value is the same; a change of dtype is allowed only where no value changes.

    Same dtypes compare directly (NaNs equal in float columns). Mixed integer dtypes compare in a common integer type, never
    through a float, so a 64-bit timestamp that a float would round still counts as changed. An integer column read back as
    floats is exact only if every float is a whole number that converts back to the same integer.
    """
    x, y = np.asarray(x), np.asarray(y)
    if x.shape != y.shape: return False
    if x.dtype == y.dtype:
        return bool(np.array_equal(x, y, equal_nan=x.dtype.kind == 'f'))
    kinds = {x.dtype.kind, y.dtype.kind}
    if kinds <= set('iub'):
        return bool(_int_columns_equal(x.astype(np.int64) if x.dtype.kind == 'b' else x, y.astype(np.int64) if y.dtype.kind == 'b' else y))
    if kinds == {'f'} or kinds <= set('iubf'):
        f, i = (x, y) if x.dtype.kind == 'f' else (y, x)
        if i.dtype.kind == 'f': return bool(np.array_equal(x.astype(np.float64), y.astype(np.float64), equal_nan=True))
        if not np.isfinite(f).all() or (f != np.floor(f)).any(): return False
        back = f.astype(i.dtype)
        return bool(np.array_equal(back, i) and np.array_equal(back.astype(f.dtype), f))
    return bool(np.array_equal(x, y))


def _tables_equal(expected, got):
    """True if ``got`` holds every column of ``expected`` with exactly the same values."""
    return all(k in got and _columns_equal(expected[k], got[k]) for k in expected)


# ------------------------------------------------------------------------------------------------------------- peak memory
def _vm_hwm_kb():
    """This process's peak resident memory in KB (Linux VmHWM), or None where /proc is not available."""
    try:
        with open('/proc/self/status') as f:
            for line in f:
                if line.startswith('VmHWM:'): return int(line.split()[1])
    except OSError:
        return None
    return None


def _reset_vm_hwm():
    """Reset the peak resident memory counter (Linux 4.0 and later); False where that is not possible."""
    try:
        with open('/proc/self/clear_refs', 'w') as f: f.write('5')
        return True
    except OSError:
        return False


def _peak_in_child(fmt, op, payload, kind, queue):
    """Run one write or read in this (forked) process and report its extra peak memory in MB."""
    if not _reset_vm_hwm():
        queue.put(None); return
    before = _vm_hwm_kb()
    result = fmt.write(payload, kind) if op == 'write' else fmt.read(payload, kind)
    queue.put((_vm_hwm_kb() - before) / _KB_PER_MB)
    del result


def _peak_mb(fmt, op, payload, kind):
    """Extra peak memory of one write or read, measured in a fresh process; None off Linux or if it fails."""
    if sys.platform != 'linux': return None
    import multiprocessing as mp
    ctx = mp.get_context('fork')
    queue = ctx.Queue()
    proc = ctx.Process(target=_peak_in_child, args=(fmt, op, payload, kind, queue))
    proc.start(); proc.join()
    return queue.get() if proc.exitcode == 0 and not queue.empty() else None


# ---------------------------------------------------------------------------------------------------------------- profiling
def _profile_one(call, path):
    """Run ``call`` under cProfile, save the raw stats to ``path`` and return the top of the cumulative-time summary."""
    profiler = cProfile.Profile()
    profiler.runcall(call)
    profiler.dump_stats(str(path))
    text = pathlib.Path(str(path) + '.txt')
    with open(text, 'w') as f:
        pstats.Stats(profiler, stream=f).sort_stats('cumulative').print_stats(PROFILE_TOP_LINES)
    return text


def _safe(name):
    return ''.join(c if c.isalnum() or c in '-_.' else '_' for c in name)


# -------------------------------------------------------------------------------------------------------------- public API
def run(formats, datasets, runs=DEFAULT_RUNS, memory=True, profile_dir=None, progress=None):
    """Measure formats on tables.

    Parameters
    ----------
    formats : list of Format
        The formats to measure. A format only runs on the kinds of table listed in its ``kinds``.
    datasets : dict of str to (str, dict)
        ``{name: (kind, table)}``, as returned by the functions of :mod:`lobpack.benchmarks.data`.
    runs : int, default 5
        Timed writes and reads per format and table, after one untimed warm-up that also checks exactness.
    memory : bool, default True
        Also measure the peak extra memory of one write and one read, each in a fresh process (Linux only).
    profile_dir : str or path-like, optional
        If given, write detailed profiling there: ``timings.json`` with every single timing, and for every dataset and format
        a cProfile of one write and one read (``<dataset>.<format>.write.prof`` and ``.prof.txt`` summaries; open the
        ``.prof`` files with ``python -m pstats`` or snakeviz).
    progress : callable, optional
        Called with a short message after each format and table.

    Returns
    -------
    list of dict
        One result per dataset and format, with the keys ``dataset``, ``kind``, ``rows``, ``format``, ``bytes``,
        ``bits_per_row``, ``exact``, ``write_s_median``, ``write_s_worst``, ``read_ns_per_row_median``,
        ``read_ns_per_row_worst``, ``write_peak_mb`` and ``read_peak_mb``.
    """
    results, raw = [], {}
    profile_dir = pathlib.Path(profile_dir) if profile_dir else None
    if profile_dir: profile_dir.mkdir(parents=True, exist_ok=True)
    for dname, (kind, table) in datasets.items():
        rows = len(next(iter(table.values())))
        fmts = [f for f in formats if kind in f.kinds]
        blobs, exact = {}, {}
        times = {f.name: {'write': [], 'read': []} for f in fmts}
        for f in fmts:      # warm-up and exactness check
            blobs[f.name] = f.write(table, kind)
            exact[f.name] = _tables_equal(table, f.read(blobs[f.name], kind))
        for _ in range(runs):
            for f in fmts:
                t0 = time.perf_counter(); f.write(table, kind); times[f.name]['write'].append(time.perf_counter() - t0)
                t0 = time.perf_counter(); f.read(blobs[f.name], kind); times[f.name]['read'].append(time.perf_counter() - t0)
        for f in fmts:
            w, r = times[f.name]['write'], times[f.name]['read']
            res = dict(dataset=dname, kind=kind, rows=rows, format=f.name, bytes=len(blobs[f.name]),
                       bits_per_row=8 * len(blobs[f.name]) / max(rows, 1), exact=exact[f.name],
                       write_s_median=statistics.median(w) if w else None, write_s_worst=max(w) if w else None,
                       read_ns_per_row_median=_NS_PER_S * statistics.median(r) / max(rows, 1) if r else None,
                       read_ns_per_row_worst=_NS_PER_S * max(r) / max(rows, 1) if r else None,
                       write_peak_mb=_peak_mb(f, 'write', table, kind) if memory else None,
                       read_peak_mb=_peak_mb(f, 'read', blobs[f.name], kind) if memory else None)
            results.append(res)
            raw[f'{dname}/{f.name}'] = times[f.name]
            if profile_dir:
                stem = profile_dir / f'{_safe(dname)}.{_safe(f.name)}'
                _profile_one(lambda: f.write(table, kind), f'{stem}.write.prof')
                _profile_one(lambda: f.read(blobs[f.name], kind), f'{stem}.read.prof')
            if progress: progress(f"{dname} {f.name}: {res['bits_per_row']:.1f} bits/row")
    if profile_dir:
        with open(profile_dir / 'timings.json', 'w') as fh: json.dump(dict(results=results, timings_s=raw), fh, indent=1)
    return results


def scoreboard(results):
    """Format results as a text table per dataset, smallest file first.

    Parameters
    ----------
    results : list of dict
        As returned by :func:`run`.

    Returns
    -------
    str
    """
    def mb(x): return '-' if x is None else f'{x:.0f}'
    def num(x, scale=1.0, fmt='.1f'): return '-' if x is None else format(scale * x, fmt)
    out = []
    for dname in dict.fromkeys(r['dataset'] for r in results):
        rs = sorted((r for r in results if r['dataset'] == dname), key=lambda r: r['bytes'])
        smallest = rs[0]['bytes']
        out.append(f"{dname} ({rs[0]['kind']}, {rs[0]['rows']:,} rows)")
        out.append(f"  {'format':16s} {'bits/row':>9s} {'x smallest':>10s} {'write ms':>9s} {'read ns/row':>12s} {'worst':>7s} "
                   f"{'write MB':>8s} {'read MB':>8s}  exact")
        for r in rs:
            out.append(f"  {r['format']:16s} {r['bits_per_row']:9.2f} {r['bytes'] / smallest:10.2f} {num(r['write_s_median'], 1e3):>9s} "
                       f"{num(r['read_ns_per_row_median']):>12s} {num(r['read_ns_per_row_worst']):>7s} {mb(r['write_peak_mb']):>8s} "
                       f"{mb(r['read_peak_mb']):>8s}  {'yes' if r['exact'] else 'NO'}")
        out.append('')
    return '\n'.join(out)
