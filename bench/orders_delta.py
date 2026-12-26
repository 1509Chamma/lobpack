"""Checkpoints stored as chained deltas (ORSK version 2) against full checkpoints (ORSK version 1, the baseline build): index size
against no index and against the baseline, range-read latency, whole reads and writes, all in paired hot runs. Also the period
of full checkpoints: files written with a full checkpoint every 8, 16 and 32 checkpoints, read on the same random targets.
Every range read is checked against a slice of the input. Method: bench/DESIGN.md; helpers shared with bench/orders_seek.py.

usage: python3 bench/orders_delta.py BASELINE_DIR OUT.txt [stock ...]
  BASELINE_DIR holds the baseline package (the full-checkpoint build) renamed carnet_base, built.
  A stock is a locate code of bench/data/itch/ev/<code>.ev, or a path to such a file.
"""
import os, sys, time, json, platform
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE); sys.path.insert(0, os.path.dirname(HERE))
from orders_seek import load, loadavg, paired, ci, paired_diff, same      # noqa: E402

PERIODS = (8, 16, 32)                   # a full checkpoint every so many checkpoints (32 is the shipped default)
RANGE_SAMPLES = int(os.environ.get("RANGE_SAMPLES", 200))
READ_ROUNDS = 15
WRITE_ROUNDS = {True: 5, False: 9}      # big files (over a million events) / small
WINDOWS = (('1 s', 10**9), ('1 min', 60 * 10**9), ('single event', None))


def with_period(S, period, fn):
    """run fn with the writer's full-checkpoint period set to period"""
    keep = S.CK_FULL_EVERY; S.CK_FULL_EVERY = period
    try:
        return fn()
    finally:
        S.CK_FULL_EVERY = keep


def fmt(v):
    return f'median {1e3 * np.median(v):8.3f} ms, p95 {1e3 * np.percentile(v, 95):8.3f}'


def sizes(name, t, base, new, S, log):
    """write every variant once, log sizes; returns {variant: bytes}"""
    n = len(t['ts']); files = {'no index': new.write(t), 'full (base)': base.write(t, index=True)}
    for p in PERIODS:
        files[f'delta/{p}'] = with_period(S, p, lambda: new.write(t, index=True))
    secs = new.level_blocks.sections
    ck = S.Checkpoints(secs(files['delta/32'])[b'ORSK'], S.Paged(secs(files['delta/32'])[b'ORDC']))
    log(f'\n== {name}: {n:,} events, {len(ck)} checkpoints every {ck.spacing} events, mean live orders at checkpoints '
        f'{np.mean(ck.live):.0f}, full ones at {np.flatnonzero(ck.kind == S.KIND_FULL).tolist()}')
    plain = len(files['no index'])
    for k, b in files.items():
        orsk = len(secs(b).get(b'ORSK', b''))
        log(f'size  {k:12s} {len(b):>12,} B  {len(b) * 8 / n:7.3f} bits/event  {100 * (len(b) / plain - 1):+7.2f}% vs no index'
            + (f'  {100 * (len(b) / len(files["full (base)"]) - 1):+7.2f}% vs full' if k.startswith('delta') else '')
            + (f'  ORSK {orsk:,} B = {orsk * 8 / n:.4f} bits/event' if orsk else ''))
    assert new.write(t) == base.write(t), 'default writes differ from the baseline'
    log('      default writes (no index) are byte-identical to the baseline: True')
    return files


def checkpoint_rebuild(files, base, new, S, log):
    """time to rebuild each checkpoint from the file (full body, or full body plus deltas), median and max over checkpoints"""
    def per_ck(pkg, b, mod):
        s = pkg.level_blocks.sections(b); ck = mod.Checkpoints(s[b'ORSK'], mod.Paged(s[b'ORDC'])); out = []
        for j in range(len(ck)):
            t0 = time.perf_counter(); ck.state(j); out.append(time.perf_counter() - t0)
        return np.asarray(out)
    from carnet_base.experimental import ordc_seek as B
    for k, pkg, mod in (('full (base)', base, B), ('delta/32', new, S)):
        v = np.median([per_ck(pkg, files[k], mod) for _ in range(5)], axis=0)
        log(f'rebuild one checkpoint, {k:12s} median {1e3 * np.median(v):.3f} ms, max {1e3 * v.max():.3f} ms (median of 5 passes)')


def whole_reads(files, base, new, log):
    res = {}
    for th in ('1', '2'):
        os.environ['CARNET_THREADS'] = th; la = loadavg()
        rd = paired({'no index': lambda: new.read(files['no index']), 'full (base)': lambda: base.read(files['full (base)']),
                     'delta/32': lambda: new.read(files['delta/32'])}, READ_ROUNDS)
        log(f'whole read, {th} thread(s), {READ_ROUNDS} paired rounds (load before {la}, after {loadavg()}):')
        for k, v in rd.items():
            lo, hi = ci(v); line = f'  {k:12s} median {1e3 * np.median(v):8.2f} ms [95% CI {1e3 * lo:.2f}-{1e3 * hi:.2f}]'
            if k == 'delta/32':
                for ref in ('full (base)', 'no index'):
                    d, dl, dh = paired_diff(rd[ref], v); line += f'; vs {ref} {1e3 * d:+.2f} ms [{1e3 * dl:+.2f}, {1e3 * dh:+.2f}]'
            log(line)
        res[th] = rd
    os.environ['CARNET_THREADS'] = '1'
    return res


def writes(t, base, new, log):
    big = len(t['ts']) > 1_000_000; res = {}
    for th in ('1', '2'):
        os.environ['CARNET_THREADS'] = th; la = loadavg()
        wr = paired({'no index': lambda: new.write(t), 'full (base)': lambda: base.write(t, index=True),
                     'delta/32': lambda: new.write(t, index=True)}, WRITE_ROUNDS[big])
        log(f'write (includes the read-back check), {th} thread(s), {WRITE_ROUNDS[big]} paired rounds (load before {la}, after {loadavg()}):')
        for k, v in wr.items():
            line = f'  {k:12s} median {1e3 * np.median(v):8.1f} ms, min {1e3 * min(v):.1f}, max {1e3 * max(v):.1f}'
            if k == 'delta/32':
                for ref in ('full (base)', 'no index'):
                    d, dl, dh = paired_diff(wr[ref], v); line += f'; vs {ref} {1e3 * d:+.1f} ms [{1e3 * dl:+.1f}, {1e3 * dh:+.1f}]'
            log(line)
        res[th] = wr
    os.environ['CARNET_THREADS'] = '1'
    return res


def range_reads(t, files, base, new, S, whole, log):
    """every variant reads the same random targets; the order of variants rotates from target to target"""
    n = len(t['ts']); ts = t['ts']; rng = np.random.default_rng(93); res = {}
    readers = {'full (base)': (base, files['full (base)'])}
    readers.update({f'delta/{p}': (new, files[f'delta/{p}']) for p in PERIODS})
    s = new.level_blocks.sections(files['delta/32']); ck = S.Checkpoints(s[b'ORSK'], S.Paged(s[b'ORDC']))
    log(f'range reads, 1 thread, {RANGE_SAMPLES} random targets each (window start = the time of a uniformly random event); '
        f'a whole read of the file without an index takes {1e3 * np.median(whole):.2f} ms (median of {READ_ROUNDS}); load before {loadavg()}:')
    names = list(readers)
    for label, width in WINDOWS:
        lat = {k: [] for k in names}; chain = []
        for r in range(RANGE_SAMPLES):
            i = int(rng.integers(0, n))
            if width is None:
                kw = dict(rows=(i, i + 1)); ref = {k: v[i:i + 1] for k, v in t.items()}; first = i
            else:
                s0 = int(ts[i]); kw = dict(start=s0, end=s0 + width); m = (ts >= s0) & (ts < s0 + width)
                ref = {k: v[m] for k, v in t.items()}; first = int(np.argmax(m)) if m.any() else n
            c = ck.before(first); chain.append(c - int(ck.full[c]) if c >= 0 else 0)
            for k in names[r % len(names):] + names[:r % len(names)]:
                pkg, b = readers[k]; t0 = time.perf_counter(); got = pkg.read(b, **kw); lat[k].append(time.perf_counter() - t0)
                assert same(got, ref), (k, label, i)
        log(f'  {label}: deltas applied (delta/32) median {np.median(chain):.0f}, max {max(chain)}; all reads equal to slices')
        for k in names:
            v = np.asarray(lat[k]); line = f'    {k:12s} {fmt(v)}  (whole read / median {np.median(whole) / np.median(v):5.1f}x)'
            if k != 'full (base)':
                d, dl, dh = paired_diff(lat['full (base)'], v); line += f'; vs full {1e3 * d:+.3f} ms [{1e3 * dl:+.3f}, {1e3 * dh:+.3f}]'
            log(line)
        res[label] = {k: v for k, v in lat.items()}; res[label]['chain'] = chain
    return res


def stock_report(name, t, base, new, log):
    from carnet.experimental import ordc_seek as S
    os.environ['CARNET_THREADS'] = '1'
    files = sizes(name, t, base, new, S, log)
    out = {k: len(v) for k, v in files.items()}
    for k, b in files.items():
        pkg = base if k == 'full (base)' else new
        assert same(pkg.read(b), t), k
    checkpoint_rebuild(files, base, new, S, log)
    rd = whole_reads(files, base, new, log)
    wr = writes(t, base, new, log)
    out['range'] = range_reads(t, files, base, new, S, rd['1']['no index'], log)
    out['read'], out['write'] = rd, wr
    return out


def main():
    base_dir, out = sys.argv[1], sys.argv[2]; stocks = sys.argv[3:] or ['6449', '2']
    sys.path.insert(0, base_dir); import carnet_base as base; import carnet as new
    lines = []
    def log(x): print(x, flush=True); lines.append(x)
    cpu = next((ln.split(':', 1)[1].strip() for ln in open('/proc/cpuinfo') if ln.startswith('model name')), '?')
    log(f'machine: {cpu}, {os.cpu_count()} cores, Python {platform.python_version()}, load {loadavg()}, {time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}')
    log(f'baseline {base.__file__} ({base.__version__}); branch {new.__file__}')
    res = {}
    for st in stocks:
        name, t = load(st); res[name] = stock_report(name, t, base, new, log)
    log(f'\nload at the end {loadavg()}')
    open(out, 'w').write('\n'.join(lines) + '\n'); json.dump(res, open(os.path.splitext(out)[0] + '.json', 'w'))


if __name__ == '__main__':
    main()
