"""Snapshot layout, engineering check: sizes of lobpack.write(layout='snapshots') against layout='levels' and Parquet zstd-3 on
the same whole-snapshot tables as bench/proto/r84a (Coinbase ETH 09h, Bybit BTC 09h, first 5 minutes replayed to fill the book,
then sampled every 1 s or 5 s, top 10 / 50 / full depth), and paired write/read timings of the two layouts.
usage: run.py PACKAGE_DIR [sizes|time] [reps]
Timing: one process, one thread (LOBPACK_THREADS=1) unless LOBPACK_THREADS is set; the two layouts alternate within each
repetition and the order flips every repetition; median and interquartile range of each, and the median of the paired ratios."""
import sys, os, io, json, time, pickle
os.environ.setdefault('LOBPACK_THREADS', '1')
sys.path.insert(0, sys.argv[1])
import numpy as np, lobpack
CACHE = '/home/claude/bench/proto/r84a/cache'       # full-depth snapshots every 1 s, made by bench/proto/r84a/snap.py sample_full

def table(d, every, depth):
    snaps = pickle.load(open(f'{CACHE}/{d}.pkl', 'rb'))[::every]; cols = {k: [] for k in ('ts_recv', 'ts_exch', 'msg', 'side', 'price', 'size')}
    for mi, (ts, ex, S) in enumerate(snaps):
        for s, (p, q) in zip((1, -1), S):
            if depth: p, q = p[:depth], q[:depth]
            n = len(p); cols['ts_recv'].append(np.full(n, ts)); cols['ts_exch'].append(np.full(n, ex)); cols['msg'].append(np.full(n, mi))
            cols['side'].append(np.full(n, s, np.int8)); cols['price'].append(p); cols['size'].append(q)
    return {k: np.concatenate(v).astype(np.int8 if k == 'side' else np.int64) for k, v in cols.items()}, len(snaps)

def parquet(c):
    import pyarrow as pa, pyarrow.parquet as pq
    s = io.BytesIO(); pq.write_table(pa.table({k: pa.array(v) for k, v in c.items()}), s, compression='zstd', compression_level=3); return s.tell()

def same(c, r): return all(np.array_equal(c[k], r[k]) and c[k].dtype == r[k].dtype for k in c)

def blocks(buf):
    from lobpack import obf6
    return [fl >> 17 & 1 for _, _, fl in obf6.read(buf, flat=False, changes=True)['blocks']]

CASES = [(d, e, D) for d in ('cb_ETH_09', 'by_BTC_09') for e in (1, 5) for D in (10, 50, 0) if not (d.startswith('by') and D == 0)]
mode = sys.argv[2] if len(sys.argv) > 2 else 'sizes'; reps = int(sys.argv[3]) if len(sys.argv) > 3 else 21
out = {}
for d, e, D in CASES:
    c, ns = table(d, e, D); key = f"{d} every {e} s, {'top %d' % D if D else 'full depth'}"
    if mode == 'sizes':
        bl = lobpack.write(c, layout='levels'); bs = lobpack.write(c, layout='snapshots')
        assert same(c, lobpack.read(bl)) and same(c, lobpack.read(bs))
        r = dict(snapshots=ns, rows=len(c['price']), parquet=parquet(c), levels=len(bl), snapshots_layout=len(bs), changes_blocks=blocks(bs))
    else:
        bl = lobpack.write(c, layout='levels'); bs = lobpack.write(c, layout='snapshots'); W = {'levels': [], 'snapshots': []}; R = {'levels': [], 'snapshots': []}
        for i in range(reps):
            for lay in (('levels', 'snapshots') if i % 2 == 0 else ('snapshots', 'levels')):
                t0 = time.perf_counter(); b = lobpack.write(c, layout=lay); W[lay].append(time.perf_counter() - t0)
                t0 = time.perf_counter(); lobpack.read(b); R[lay].append(time.perf_counter() - t0)
        q = lambda v: [float(np.percentile(v, x)) * 1000 for x in (25, 50, 75)]
        r = dict(rows=len(c['price']), threads=os.environ['LOBPACK_THREADS'], reps=reps,
                 write_ms={k: q(v) for k, v in W.items()}, read_ms={k: q(v) for k, v in R.items()},
                 write_ratio=q(np.array(W['snapshots']) / np.array(W['levels'])), read_ratio=q(np.array(R['snapshots']) / np.array(R['levels'])))
        r['write_ratio'] = [x / 1000 for x in r['write_ratio']]; r['read_ratio'] = [x / 1000 for x in r['read_ratio']]
    out[key] = r; print(key, json.dumps(r), flush=True)
json.dump(out, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), f"{mode}_{os.environ['LOBPACK_THREADS']}t.json" if mode == 'time' else 'sizes.json'), 'w'), indent=1)
