"""Round 60 (ours = level_blocks two-table reader for price levels, the same two tables Aura's grouped book returns;
ours-frames = the flat DataFrame as users write it). Aura (github.com/curvefit/aura, built from source, format 1.0) against carnet, as users write each.
Price levels: aura.write_book_grouped (messages, levels, per-message bid and ask counts: the same two tables carnet stores),
ts = receive time, exchange time as a message column, profiles 'default' and 'small'.
ITCH orders: aura.write_bytes on the event table (Aura has no per-order book), ts = 'ts'.
Hot reads, single thread (CARNET_THREADS=1, aura threads=1), file bytes in memory, paired and interleaved, warm-up discarded.
Every decode is checked exactly against the source once. Run with the Aura venv: /home/claude/venv_aura/bin/python."""
import os, sys, json, time
os.environ.setdefault('CARNET_THREADS', '1')
sys.path.insert(0, '/home/claude'); sys.path.insert(0, '/home/claude/bench')
import numpy as np, harness as h, aura

RUNS = int(os.environ.get('RUNS', 15))
LEVELS = ['by_BTC_09', 'by_BTC_21', 'by_ETH_10', 'by_ETH_21', 'cb_BTC_09', 'cb_BTC_21', 'cb_ETH_09', 'cb_ETH_21']
ITCH = ['6449', '2', '1', '10', '34', '12', '3', '25', '9', '8', '35']
ONLY = os.environ.get('ONLY')

def aura_levels(profile):
    def w(t):
        M, R = t['messages'], t['rows']
        return aura.write_book_grouped(None, {'recv_ns': M['recv_ns'], 'exch_ns': M['exch_ns']}, {'price': R['price'], 'size': R['size']},
                                       M['n_bids'], M['n_asks'], ts='recv_ns', price='price', qty='size', snapshot=False,
                                       message_columns=['exch_ns'], profile=profile)
    def r(b):
        d = aura.read(b, threads=1)
        return {'messages': dict(recv_ns=d['recv_ns'], exch_ns=d['exch_ns'], n_bids=d['_bids_count'], n_asks=d['_asks_count']),
                'rows': dict(price=d['price'], size=d['size'])}
    return w, r

def aura_events(profile):
    def w(t): return aura.write_bytes(t['events'], ts='ts', profile=profile)
    def r(b): return {'events': aura.read(b, threads=1)}
    return w, r

def same(a, b):
    for k in a:
        for c in a[k]:
            x, y = np.asarray(a[k][c]), np.asarray(b[k][c])
            if x.shape != y.shape or not np.array_equal(x, y.astype(x.dtype, copy=False)) or x.dtype != y.dtype and not np.can_cast(y.dtype, x.dtype, 'same_kind'):
                return False, f'{k}.{c} {x.dtype} {y.dtype}'
    return True, ''

def boot(d, B=2000, seed=0):
    r = np.random.default_rng(seed); d = np.asarray(d)
    m = np.median(d[r.integers(0, len(d), (B, len(d)))], axis=1)
    return float(np.percentile(m, 2.5)), float(np.percentile(m, 97.5))

out = {}
for name in (LEVELS + ['itch:' + l for l in ITCH]):
    if ONLY and ONLY not in name: continue
    if name.startswith('itch:'):
        model, t = h.itch_table(name[5:]); rows = len(t['events']['ts'])
        ad = {'ours': h.ours_itch_frames(), 'aura': aura_events('default'), 'aura-small': aura_events('small')}
    else:
        model, t = h.tables(name); rows = len(t['rows']['price'])
        ad = {'ours': h.ours(), 'ours-frames': h.ours_frames(), 'aura': aura_levels('default'), 'aura-small': aura_levels('small')}
    res = {'rows': rows}; files = {}
    for k, (w, r) in ad.items():
        wt = []
        for _ in range(3):
            t0 = time.perf_counter(); b = w(t); wt.append(time.perf_counter() - t0)
        ok, why = same(t, r(b)); files[k] = (b, r)
        res[k] = dict(bytes=len(b), bits_per_row=round(len(b) * 8 / rows, 3), exact=ok, why=why, write_s=round(float(np.median(wt)), 3))
    for k, (b, r) in files.items():
        for _ in range(3): r(b)
    reps = RUNS if rows > 200_000 else RUNS * 4
    T = {k: [] for k in files}
    for i in range(reps):
        order = list(files) if i % 2 == 0 else list(files)[::-1]
        for k in order:
            b, r = files[k]; t0 = time.perf_counter_ns(); r(b); T[k].append((time.perf_counter_ns() - t0) / rows)
    for k in files:
        res[k]['read_ns_per_row'] = round(float(np.median(T[k])), 2)
        if k != 'ours':
            lo, hi = boot(np.array(T[k]) - np.array(T['ours']))
            res[k]['read_minus_ours_ci'] = [round(lo, 2), round(hi, 2)]
    out[name] = res
    print(name, rows, {k: (v['bits_per_row'], v['read_ns_per_row'], v['write_s'], v['exact']) for k, v in res.items() if k != 'rows'}, flush=True)
json.dump(dict(aura_commit='b5756a4386fa239347f26b97b0f05eef6974e9e1', aura_version=aura.__version__, runs=RUNS, results=out),
          open(f'/home/claude/bench/results/r60_aura_{time.strftime("%Y%m%dT%H%M%S")}.json', 'w'), indent=1)
