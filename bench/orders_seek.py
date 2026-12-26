"""Random access for the per-order layout (write(index=True)): size, whole-file read and write time against a baseline build, and
range-read latency against a whole read. Hot runs (file bytes in memory), paired: every round runs every variant once, in a
rotating order, so drift in the machine falls on all of them alike. Every range read is checked against a slice of the input.

usage: python3 bench/orders_seek.py BASELINE_DIR OUT.txt [stock ...]
  BASELINE_DIR holds the baseline package renamed carnet_main (e.g. main's carnet/ copied to BASELINE_DIR/carnet_main, built).
  A stock is a locate code of bench/data/itch/ev/<code>.ev, or a path to such a file.
"""
import os, sys, time, json, platform
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE); sys.path.insert(0, os.path.dirname(HERE))
import harness as h      # noqa: E402

WRITE_ROUNDS = {True: 5, False: 9}      # big files (over a million events) / small
READ_ROUNDS = 15
RANGE_SAMPLES = 200
WINDOWS = (('1 s', 10**9), ('1 min', 60 * 10**9))


def load(stock):
    if os.path.exists(stock):
        e = np.fromfile(stock, h.EV); return os.path.basename(stock), {c: np.ascontiguousarray(e[c]) for c in h.EV.names}
    return stock, h.itch_table(stock)[1]['events']


def loadavg():
    return open('/proc/loadavg').read().split()[:3]


def paired(fns, rounds):
    """{name: [seconds]}: every round runs every function once, starting one later each round"""
    names = list(fns); out = {k: [] for k in names}
    for r in range(rounds):
        for k in names[r % len(names):] + names[:r % len(names)]:
            t = time.perf_counter(); fns[k](); out[k].append(time.perf_counter() - t)
    return out


def ci(x, B=2000):
    r = np.random.default_rng(0); x = np.asarray(x); m = np.median(x[r.integers(0, len(x), (B, len(x)))], axis=1)
    return np.percentile(m, 2.5), np.percentile(m, 97.5)


def paired_diff(a, b):
    """median of the per-round differences b - a (seconds) and its 95% bootstrap interval"""
    d = np.asarray(b) - np.asarray(a); lo, hi = ci(d)
    return np.median(d), lo, hi


def same(got, ref):
    return all(np.array_equal(got[k], ref[k]) and got[k].dtype == ref[k].dtype for k in ref)


def stock_report(name, t, main, new, log):
    n = len(t['ts']); big = n > 1_000_000; secs = new.level_blocks.sections
    bm = main.write(t); bn = new.write(t); bi = new.write(t, index=True)
    s = secs(bi); live = None
    from carnet.experimental import ordc_seek as S
    ck = S.Checkpoints(s[b'ORSK'], S.Paged(s[b'ORDC'])) if b'ORSK' in s else None
    if ck is not None: live = float(np.mean(ck.live))
    log(f'\n== {name}: {n:,} events, checkpoints {len(ck) if ck else 0} every {ck.spacing if ck else "-"} events, '
        f'mean live orders at checkpoints {live if live is None else round(live)}')
    log(f'size  main {len(bm):,} B ({len(bm) * 8 / n:.3f} bits/event); this branch default {len(bn):,} B (byte-identical to main: {bn == bm})')
    log(f'      index=True {len(bi):,} B ({len(bi) * 8 / n:.3f} bits/event, {100 * (len(bi) / len(bm) - 1):+.2f}% vs main): '
        f'ORDC {len(s[b"ORDC"]):,} (main ORDC {len(secs(bm)[b"ORDC"]):,}, main ORCK {len(secs(bm).get(b"ORCK", b"")):,}), ORSK {len(s.get(b"ORSK", b"")):,}')
    log(f'      paged streams + seek table vs main streams: {(len(s[b"ORDC"]) - len(secs(bm)[b"ORDC"])) * 8 / n:+.4f} bits/event; '
        f'checkpoints {len(s.get(b"ORSK", b"")) * 8 / n:.4f} bits/event')
    res = dict(n=n, size_main=len(bm), size_default=len(bn), size_index=len(bi), orsk=len(s.get(b'ORSK', b'')))
    for th in ('1', '2'):
        os.environ['CARNET_THREADS'] = th; la = loadavg()
        assert same(main.read(bm), t) and same(new.read(bm), t) and same(new.read(bi), t)
        rd = paired({'main reads main file': lambda: main.read(bm), 'branch reads main file': lambda: new.read(bm),
                     'branch reads index file': lambda: new.read(bi)}, READ_ROUNDS)
        log(f'whole read, {th} thread(s), {READ_ROUNDS} paired rounds (load before {la}, after {loadavg()}):')
        base = rd['main reads main file']
        for k, v in rd.items():
            lo, hi = ci(v); line = f'  {k:26s} median {1e3 * np.median(v):8.2f} ms [95% CI {1e3 * lo:.2f}-{1e3 * hi:.2f}], p95 {1e3 * np.percentile(v, 95):.2f}'
            if v is not base: d, dl, dh = paired_diff(base, v); line += f'; vs main {1e3 * d:+.2f} ms [{1e3 * dl:+.2f}, {1e3 * dh:+.2f}]'
            log(line)
        res[f'read_{th}'] = {k: v for k, v in rd.items()}
    for th in ('1', '2'):
        os.environ['CARNET_THREADS'] = th; la = loadavg()
        wr = paired({'main write': lambda: main.write(t), 'branch write': lambda: new.write(t),
                     'branch write index=True': lambda: new.write(t, index=True)}, WRITE_ROUNDS[big])
        log(f'write (includes the read-back check), {th} thread(s), {WRITE_ROUNDS[big]} paired rounds (load before {la}, after {loadavg()}):')
        base = wr['main write']
        for k, v in wr.items():
            line = f'  {k:26s} median {1e3 * np.median(v):8.1f} ms, min {1e3 * min(v):.1f}, max {1e3 * max(v):.1f}'
            if v is not base: d, dl, dh = paired_diff(base, v); line += f'; vs main {1e3 * d:+.1f} ms [{1e3 * dl:+.1f}, {1e3 * dh:+.1f}]'
            log(line)
        res[f'write_{th}'] = wr
    os.environ['CARNET_THREADS'] = '1'
    full = [(lambda t0: (new.read(bi), time.perf_counter() - t0)[1])(time.perf_counter()) for _ in range(READ_ROUNDS)]
    rng = np.random.default_rng(90); ts = t['ts']; la = loadavg()
    chk = [(lambda t0: (new.level_blocks.sections(bi), time.perf_counter() - t0)[1])(time.perf_counter()) for _ in range(READ_ROUNDS)]
    log(f'range reads from the index file, 1 thread, {RANGE_SAMPLES} random targets each (load before {la}); a whole read takes '
        f'{1e3 * np.median(full):.2f} ms (median of {READ_ROUNDS}); every read first checks the checksums of the whole file '
        f'(level_blocks.sections, which also copies each section): {1e3 * np.median(chk):.2f} ms of every range read below:')
    kinds = [(w, d) for w, d in WINDOWS] + [('single event', None)]
    for label, width in kinds:
        lat, rows = [], []
        for _ in range(RANGE_SAMPLES):
            i = int(rng.integers(0, n))
            if width is None:
                f = lambda: new.read(bi, rows=(i, i + 1)); ref = {k: v[i:i + 1] for k, v in t.items()}
            else:
                s0 = int(ts[i]); f = lambda: new.read(bi, start=s0, end=s0 + width)
                m = (ts >= s0) & (ts < s0 + width); ref = {k: v[m] for k, v in t.items()}
            t0 = time.perf_counter(); got = f(); lat.append(time.perf_counter() - t0)
            assert same(got, ref), (label, i); rows.append(len(got['ts']))
        lat = np.asarray(lat)
        log(f'  {label:13s} median {1e3 * np.median(lat):7.3f} ms, p95 {1e3 * np.percentile(lat, 95):7.3f} ms '
            f'(whole read / median {np.median(full) / np.median(lat):6.1f}x); events returned median {int(np.median(rows)):,}, p95 {int(np.percentile(rows, 95)):,}; all equal to slices')
        res[f'range_{label}'] = dict(lat=lat.tolist(), rows=rows)
    res['full_1'] = full; res['sections'] = chk
    return res


def main():
    base_dir, out = sys.argv[1], sys.argv[2]; stocks = sys.argv[3:] or ['6449', '2']
    sys.path.insert(0, base_dir); import carnet_main as main_pkg; import carnet as new
    lines = []
    def log(x): print(x, flush=True); lines.append(x)
    cpu = next((ln.split(':', 1)[1].strip() for ln in open('/proc/cpuinfo') if ln.startswith('model name')), '?')
    log(f'machine: {cpu}, {os.cpu_count()} cores, Python {platform.python_version()}, load {loadavg()}, {time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}')
    log(f'baseline {main_pkg.__file__} ({main_pkg.__version__}); branch {new.__file__}')
    allres = {}
    for st in stocks:
        name, t = load(st); allres[name] = stock_report(name, t, main_pkg, new, log)
    open(out, 'w').write('\n'.join(lines) + '\n'); json.dump(allres, open(os.path.splitext(out)[0] + '.json', 'w'))


if __name__ == '__main__':
    main()
