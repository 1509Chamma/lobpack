"""Round 88: cache the eight price-level development hours as arrays (the harness tables, built through the dev copy)."""
import sys, os
os.environ['OBF_THREADS'] = '1'; sys.path.insert(0, '/home/claude'); sys.path.insert(0, '/home/claude/bench')
import numpy as np, harness as h
HOURS = ['cb_ETH_09', 'cb_ETH_21', 'cb_BTC_09', 'cb_BTC_21', 'by_BTC_09', 'by_BTC_21', 'by_ETH_10', 'by_ETH_21']
for n in HOURS:
    _, t = h.tables(n); m, r = t['messages'], t['rows']
    nb = np.asarray(m['n_bids'], np.int64); na = np.asarray(m['n_asks'], np.int64); cnt = nb + na
    T = np.asarray(m['recv_ns'], np.int64); EX = np.asarray(m['exch_ns'], np.int64); P = np.asarray(r['price'], np.int64); q = np.asarray(r['size'], np.int64)
    side = np.concatenate([np.r_[np.ones(b, np.int8), -np.ones(a, np.int8)] for b, a in zip(nb, na)])
    msg = np.repeat(np.arange(len(T)), cnt)
    np.savez(f'/tmp/r88/{n}.npz', T=T, EX=EX, nb=nb, na=na, P=P, q=q,
             ts_recv=np.repeat(T, cnt), ts_exch=np.repeat(EX, cnt), msg=msg, side=side)
    print(n, len(T), len(P), int(P.max()), (EX % 1000 == 0).all(), flush=True)
