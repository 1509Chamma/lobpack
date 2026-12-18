"""Whole reads and writes of per-order files with an index (write(index=True)) against files without one, on this branch and on a
baseline build, plus range-read latency and size. Hot runs (file bytes in memory), paired: every round runs every variant once in
a rotating order. Every read is checked equal to the input (a slice of it for range reads).

Besides the load average, every timed call records the CPU time that other processes used while it ran (from /proc/stat, less
this process's own), so rounds disturbed by other jobs on the machine can be told apart: the report gives the median of all
rounds and of the quiet ones (other processes under OTHER_CPU_QUIET of CPU time during the call).

usage: python3 bench/indexed_reads.py BASELINE_DIR OUT.txt [stock ...]
  BASELINE_DIR holds the baseline package renamed lobpack_base, built.
  A stock is a locate code of bench/data/itch/ev/<code>.ev, or a path to such a file.
"""
import os, sys, time, json, platform, resource
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE); sys.path.insert(0, os.path.dirname(HERE))
from orders_seek import load, loadavg, ci, paired_diff, same      # noqa: E402

READ_ROUNDS = int(os.environ.get('READ_ROUNDS', 21))
WRITE_ROUNDS = {True: int(os.environ.get('WRITE_ROUNDS_BIG', 7)), False: 9}      # tables over a million events / smaller
RANGE_SAMPLES = int(os.environ.get('RANGE_SAMPLES', 100))
WINDOWS = (('1 s', 10**9), ('1 min', 60 * 10**9), ('single event', None))
OTHER_CPU_QUIET = 0.02            # a call is quiet if other processes used under 2% of one core-second per second of it
TCK = os.sysconf('SC_CLK_TCK')


def _busy():
    a = list(map(int, open('/proc/stat').readline().split()[1:]))
    return (sum(a) - a[3] - a[4]) / TCK      # every CPU's busy time (all but idle and iowait), seconds


def _mine():
    r = resource.getrusage(resource.RUSAGE_SELF); return r.ru_utime + r.ru_stime


def timed(f):
    """(wall seconds, other processes' CPU seconds during the call)"""
    b0, m0 = _busy(), _mine(); t = time.perf_counter(); f(); d = time.perf_counter() - t
    return d, max(0.0, (_busy() - b0) - (_mine() - m0))


def paired(fns, rounds):
    """{name: [(seconds, other CPU seconds)]}: every round runs every function once, starting one later each round"""
    names = list(fns); out = {k: [] for k in names}
    for r in range(rounds):
        for k in names[r % len(names):] + names[:r % len(names)]:
            out[k].append(timed(fns[k]))
    return out


def report(title, res, rounds, la, log, refs=(), unit=1e3, digits=2):
    """log medians, the quiet-round medians and paired differences of each variant against refs"""
    log(f'{title}, {rounds} paired rounds (load before {la}, after {loadavg()}):')
    wall = {k: np.array([w for w, _ in v]) for k, v in res.items()}
    quiet = np.all([[o < OTHER_CPU_QUIET * w for w, o in v] for v in res.values()], axis=0)      # rounds quiet for every variant
    for k, v in wall.items():
        lo, hi = ci(v)
        line = (f'  {k:16s} median {unit * np.median(v):8.{digits}f} ms [95% CI {unit * lo:.{digits}f}-{unit * hi:.{digits}f}]'
                f'; quiet rounds ({quiet.sum()}) median {unit * np.median(v[quiet]) if quiet.any() else float("nan"):8.{digits}f}')
        for ref in refs:
            if ref != k and ref in wall:
                d, dl, dh = paired_diff(wall[ref], v); line += f'; vs {ref} {unit * d:+.{digits}f} [{unit * dl:+.{digits}f}, {unit * dh:+.{digits}f}]'
                if quiet.sum() >= 5:
                    dq = np.median(v[quiet] - wall[ref][quiet]); line += f' (quiet {unit * dq:+.{digits}f})'
        log(line)
    return {k: [list(x) for x in v] for k, v in res.items()}


def stock_report(name, t, base, new, log):
    from lobpack.experimental import ordc_seek as S
    os.environ['LOBPACK_THREADS'] = '1'; n = len(t['ts']); big = n > 1_000_000
    files = {'plain': new.write(t), 'index': new.write(t, index=True), 'index (base)': base.write(t, index=True)}
    secs = new.obf6.sections(files['index']); ck = S.Checkpoints(secs[b'ORSK'], S.Paged(secs[b'ORDC'])) if b'ORSK' in secs else None
    log(f'\n== {name}: {n:,} events, {len(ck) if ck else 0} checkpoints every {ck.spacing if ck else "-"} events')
    for k, b in files.items():
        log(f'size  {k:14s} {len(b):>12,} B  {len(b) * 8 / n:7.3f} bits/event  {100 * (len(b) / len(files["plain"]) - 1):+6.2f}% vs plain')
    log(f'      index files byte-identical to the baseline: {files["index"] == files["index (base)"]}; '
        f'plain files byte-identical to the baseline: {files["plain"] == base.write(t)}')
    for k, b in files.items():
        for th in ('1', '2', '3'):
            os.environ['LOBPACK_THREADS'] = th; assert same((base if 'base' in k else new).read(b), t), (k, th)
    out = {'size': {k: len(v) for k, v in files.items()}, 'read': {}, 'write': {}}
    readers = {'plain': lambda: new.read(files['plain']), 'index': lambda: new.read(files['index']),
               'index (base)': lambda: base.read(files['index (base)'])}
    for th in ('1', '2'):
        os.environ['LOBPACK_THREADS'] = th; la = loadavg()
        out['read'][th] = report(f'whole read, {th} thread(s)', paired(readers, READ_ROUNDS), READ_ROUNDS, la, log, ('plain', 'index (base)'))
    writers = {'plain': lambda: new.write(t), 'index': lambda: new.write(t, index=True), 'index (base)': lambda: base.write(t, index=True)}
    for th in ('1', '2'):
        os.environ['LOBPACK_THREADS'] = th; la = loadavg()
        out['write'][th] = report(f'write (includes the read-back check), {th} thread(s)', paired(writers, WRITE_ROUNDS[big]),
                                  WRITE_ROUNDS[big], la, log, ('plain', 'index (base)'), digits=1)
    os.environ['LOBPACK_THREADS'] = '1'
    out['range'] = range_reads(t, files, base, new, log)
    return out


def range_reads(t, files, base, new, log):
    """both builds read the same random targets, in alternating order"""
    n = len(t['ts']); ts = t['ts']; rng = np.random.default_rng(96); res = {}
    readers = {'index': (new, files['index']), 'index (base)': (base, files['index (base)'])}; names = list(readers)
    log(f'range reads, 1 thread, {RANGE_SAMPLES} random targets each (load before {loadavg()}):')
    for label, width in WINDOWS:
        lat = {k: [] for k in names}
        for r in range(RANGE_SAMPLES):
            i = int(rng.integers(0, n))
            if width is None: kw = dict(rows=(i, i + 1)); ref = {k: v[i:i + 1] for k, v in t.items()}
            else:
                s0 = int(ts[i]); kw = dict(start=s0, end=s0 + width); m = (ts >= s0) & (ts < s0 + width); ref = {k: v[m] for k, v in t.items()}
            for k in names[r % 2:] + names[:r % 2]:
                pkg, b = readers[k]; t0 = time.perf_counter(); got = pkg.read(b, **kw); lat[k].append(time.perf_counter() - t0)
                assert same(got, ref), (k, label, i)
        d, dl, dh = paired_diff(lat['index (base)'], lat['index'])
        log(f'  {label:12s} index median {1e3 * np.median(lat["index"]):7.3f} ms (p95 {1e3 * np.percentile(lat["index"], 95):.3f}), '
            f'base {1e3 * np.median(lat["index (base)"]):7.3f} (p95 {1e3 * np.percentile(lat["index (base)"], 95):.3f}); '
            f'paired difference {1e3 * d:+.3f} ms [{1e3 * dl:+.3f}, {1e3 * dh:+.3f}]; all equal to slices')
        res[label] = lat
    return res


def main():
    base_dir, out = sys.argv[1], sys.argv[2]; stocks = sys.argv[3:] or ['6449', '2']
    sys.path.insert(0, base_dir); import lobpack_base as base; import lobpack as new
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
