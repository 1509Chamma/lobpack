"""Aggregation study: the book sampled every 1 s / 5 s at top 10 / 50 / full depth, as whole snapshots and as changes between
snapshots, stored in every format on the SAME table. Baseline: every raw update."""
import sys, os, io, json, time; os.environ['OBF_THREADS'] = '1'
sys.path.insert(0, '/home/claude'); sys.path.insert(0, '/home/claude/bench')
import numpy as np, harness as h, obf, pyarrow as pa, pyarrow.parquet as pq, pyarrow.ipc as ipc
from pcodec import standalone, ChunkConfig
WARM = 300 * 10**9      # replay the first 5 minutes before sampling, so the book is filled
def sizes(c):
    """bytes of the same flat table (ts_recv, ts_exch, msg, side, price, size) in each format"""
    out = {}
    tab = pa.table({k: pa.array(np.ascontiguousarray(v)) for k, v in c.items()})
    s = io.BytesIO(); pq.write_table(tab, s, compression='zstd', compression_level=3); out['parquet-zstd3'] = s.tell()
    s = io.BytesIO(); w = ipc.new_file(s, tab.schema, options=ipc.IpcWriteOptions(compression='lz4')); w.write_table(tab); w.close(); out['arrow-lz4'] = s.tell()
    out['pcodec-l12'] = sum(len(standalone.simple_compress(np.ascontiguousarray(v).astype(np.int64), ChunkConfig(compression_level=12))) for v in c.values())
    b = obf.write(c, layout='levels'); assert obf.read(b)['price'].shape[0] == len(c['price']); out['lobpack'] = len(b)
    return out
def sample(d, step, depth):
    _, t = h.tables(d); m, r = t['messages'], t['rows']
    T = m['recv_ns']; EX = m['exch_ns']; nb = m['n_bids'].astype(np.int64); na = m['n_asks'].astype(np.int64)
    P = r['price'].astype(np.int64); Q = r['size'].astype(np.int64); J = np.r_[0, np.cumsum(nb + na)]
    book = ({}, {}); t0 = T[0] + WARM; nxt = t0; snaps = []
    for i in range(len(T)):
        while T[i] >= nxt:       # the book just before this message is the book at time nxt
            S = []
            for s in (0, 1):
                ks = sorted(book[s], reverse=(s == 0))
                if depth: ks = ks[:depth]
                S.append((np.array(ks, np.int64), np.array([book[s][k] for k in ks], np.int64)))
            snaps.append((nxt, EX[i - 1] if i else EX[0], S)); nxt += step
        a = J[i]
        for j in range(a, a + nb[i] + na[i]):
            bk = book[0] if j < a + nb[i] else book[1]
            if Q[j]: bk[P[j]] = Q[j]
            else: bk.pop(P[j], None)
    return snaps
def table(snaps, diff):
    """flat columns; diff: only levels whose size changed since the previous snapshot (size 0 = left the view)"""
    cols = {k: [] for k in ('ts_recv', 'ts_exch', 'msg', 'side', 'price', 'size')}; prev = None; mi = 0
    for ts, ex, S in snaps:
        rows = []
        for s in (0, 1):
            p, q = S[s]
            if diff and prev is not None:
                old = dict(zip(prev[s][0].tolist(), prev[s][1].tolist())); new = dict(zip(p.tolist(), q.tolist()))
                ch = {k: v for k, v in new.items() if old.get(k) != v}; ch.update({k: 0 for k in old if k not in new})
                ks = sorted(ch, reverse=(s == 0)); rows.append((s, ks, [ch[k] for k in ks]))
            else: rows.append((s, p.tolist(), q.tolist()))
        prev = S
        n = sum(len(k) for _, k, _ in rows)
        if n == 0: continue
        for s, ks, qs in rows:
            cols['ts_recv'] += [ts] * len(ks); cols['ts_exch'] += [ex] * len(ks); cols['msg'] += [mi] * len(ks)
            cols['side'] += [1 if s == 0 else -1] * len(ks); cols['price'] += ks; cols['size'] += qs
        mi += 1
    return {k: np.array(v, np.int8 if k == 'side' else np.int64) for k, v in cols.items()}
res = {}
for d in sys.argv[1].split(','):
    z = np.load(f'/home/claude/bench/data/wm/{d}.npz'); raw = {k: np.ascontiguousarray(z[k]) for k in z.files}
    # same time span as the samples: drop the warm-up from the raw baseline
    keep = raw['ts_recv'] >= raw['ts_recv'][0] + WARM; raw = {k: v[keep] for k, v in raw.items()}
    res[d] = {'raw updates': dict(rows=int(keep.sum()), **sizes(raw))}
    print(d, 'raw', res[d]['raw updates'], flush=True)
    for step in (10**9, 5 * 10**9):
        for depth in (10, 50, 0):
            if depth == 0 and step == 10**9 and d.startswith('cb'): pass
            snaps = sample(d, step, depth)
            for diff in (False, True):
                c = table(snaps, diff); key = f"every {step // 10**9} s, {'top ' + str(depth) if depth else 'full depth'}, {'changes' if diff else 'whole snapshots'}"
                r = dict(rows=len(c['price']), snapshots=len(snaps), **sizes(c)); res[d][key] = r; print(d, key, r, flush=True)
json.dump(res, open('/home/claude/bench/results/r82_aggregation.json', 'w'), indent=1)
