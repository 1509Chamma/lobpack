"""Snapshot layout prototype: whole snapshots handed back exactly, stored as changes from the previous snapshot.
Designs (all keyed every 600 s: the first snapshot of each block is stored whole, so blocks stay independent):
  whole     every level of every snapshot (what r82 stored)
  plain     levels whose size changed, size 0 = left the window (r82 'changes', but every snapshot kept, even empty ones)
  shift     decoder state R = previous window. Per side: drop the top k levels of R (they are better than the new best price),
            apply the stored changes (only inside the new window's price range), keep the top n. Levels that slid out of the
            bottom of the window cost nothing; levels sliding in from below are stored.
  shiftmem  as shift, but R remembers every level ever seen (never cut to the window), so a level that slides back in with the
            size it had when it left costs nothing; a remembered level that is gone must be removed explicitly when in range.
The change rows go to the existing level codec (obf6.write) as one message per snapshot (empty messages allowed); k and n per side
go to a side stream (zigzag varint + the codec's Huffman coder)."""
import sys, os, io, json, pickle, struct; os.environ['OBF_THREADS'] = '1'
sys.path.insert(0, '/home/claude'); sys.path.insert(0, '/home/claude/bench')
import numpy as np
from obf import obf6
WARM = 300 * 10**9
CACHE = '/home/claude/bench/proto/r84a/cache'

def sample_full(d, step=10**9):
    """same sampler as bench/proto/r82/agg.py, full depth; top-D windows and 5 s samples are cut from it"""
    fn = f'{CACHE}/{d}.pkl'
    if os.path.exists(fn): return pickle.load(open(fn, 'rb'))
    import harness as h
    _, t = h.tables(d); m, r = t['messages'], t['rows']
    T = m['recv_ns']; EX = m['exch_ns']; nb = m['n_bids'].astype(np.int64); na = m['n_asks'].astype(np.int64)
    P = r['price'].astype(np.int64); Q = r['size'].astype(np.int64); J = np.r_[0, np.cumsum(nb + na)]
    book = ({}, {}); t0 = T[0] + WARM; nxt = t0; snaps = []
    for i in range(len(T)):
        while T[i] >= nxt:
            S = []
            for s in (0, 1):
                ks = sorted(book[s], reverse=(s == 0))
                S.append((np.array(ks, np.int64), np.array([book[s][k] for k in ks], np.int64)))
            snaps.append((int(nxt), int(EX[i - 1] if i else EX[0]), S)); nxt += step
        a = J[i]
        for j in range(a, a + nb[i] + na[i]):
            bk = book[0] if j < a + nb[i] else book[1]
            if Q[j]: bk[P[j]] = Q[j]
            else: bk.pop(P[j], None)
    os.makedirs(CACHE, exist_ok=True); pickle.dump(snaps, open(fn, 'wb'))
    return snaps

def view(snaps, every, depth):
    out = []
    for ts, ex, S in snaps[::every]:
        out.append((ts, ex, [(p[:depth], q[:depth]) if depth else (p, q) for p, q in S]))
    return out

def block_id(ts, chunk_s=600):
    ts = np.asarray(ts, np.int64); return (ts - ts[0]) // (chunk_s * 10**9)

def better(s, a, b): return a > b if s == 0 else a < b

def encode(snaps, mode):
    """-> per-message rows (bids best-first then asks best-first) and side info k, n per side"""
    bid = block_id([x[0] for x in snaps]); R = [dict(), dict()]; msgs = []; side = []
    for i, (ts, ex, S) in enumerate(snaps):
        key = i == 0 or bid[i] != bid[i - 1]
        if key: R = [dict(), dict()]
        rows = []; si = []
        for s in (0, 1):
            p, q = S[s]; pl = p.tolist(); ql = q.tolist(); W = dict(zip(pl, ql))
            if mode == 'whole':
                rows.append((pl, ql)); continue
            r = R[s]
            if mode == 'plain':
                ch = {k: v for k, v in W.items() if r.get(k) != v}; ch.update({k: 0 for k in r if k not in W})
                R[s] = W; k_ = n_ = 0
            else:
                if pl:
                    best, worst = pl[0], pl[-1]
                    drop = [x for x in r if better(s, x, best)]
                    for x in drop: del r[x]
                    k_ = len(drop); n_ = len(pl)
                    inr = (lambda x: worst <= x <= best) if s == 0 else (lambda x: best <= x <= worst)
                    ch = {k: v for k, v in W.items() if r.get(k) != v}
                    ch.update({k: 0 for k in r if inr(k) and k not in W})
                else:
                    k_ = 0; n_ = 0; ch = {}
                for k, v in ch.items():
                    if v: r[k] = v
                    else: r.pop(k, None)
                R[s] = dict(W) if mode == 'shift' else r
            ks = sorted(ch, reverse=(s == 0)); rows.append((ks, [ch[k] for k in ks])); si += [k_, n_]
        msgs.append(rows); side.append(si)
    return msgs, (np.array(side, np.int64) if mode in ('shift', 'shiftmem') else None)

def decode(ts, ex, msgs, side, mode):
    """rebuild whole snapshots from the stored rows and side info"""
    bid = block_id(ts); R = [dict(), dict()]; out = []
    for i in range(len(ts)):
        if i == 0 or bid[i] != bid[i - 1]: R = [dict(), dict()]
        S = []
        for s in (0, 1):
            ks, vs = msgs[i][s]
            if mode == 'whole':
                S.append((np.array(ks, np.int64), np.array(vs, np.int64))); continue
            r = R[s]
            if mode != 'plain':
                k_, n_ = side[i][2 * s], side[i][2 * s + 1]
                if k_:
                    srt = sorted(r, reverse=(s == 0))
                    for x in srt[:k_]: del r[x]
            for k, v in zip(ks, vs):
                if v: r[k] = v
                else: r.pop(k, None)
            srt = sorted(r, reverse=(s == 0))
            if mode != 'plain': srt = srt[:n_]
            S.append((np.array(srt, np.int64), np.array([r[x] for x in srt], np.int64)))
            if mode == 'shift': R[s] = {x: r[x] for x in srt}
            elif mode == 'plain': R[s] = r
        out.append(S)
    return out

def units(snaps):
    """as obf.write does: prices and sizes divided by their greatest common divisor (stored once in the file description)"""
    P = np.concatenate([p for _, _, S in snaps for p, _ in S]); Q = np.concatenate([q for _, _, S in snaps for _, q in S])
    return int(np.gcd.reduce(P)), int(np.gcd.reduce(Q[Q > 0]))

def flat_msgs(snaps, msgs, gp=1, gq=1):
    T = np.array([x[0] for x in snaps], np.int64); ex = np.array([x[1] for x in snaps], np.int64)
    assert not (ex % 1000).any(); ex //= 1000
    nb = np.array([len(m[0][0]) for m in msgs], np.int64); na = np.array([len(m[1][0]) for m in msgs], np.int64)
    P = np.array([p for m in msgs for s in (0, 1) for p in m[s][0]], np.int64)
    q = np.array([v for m in msgs for s in (0, 1) for v in m[s][1]], np.int64)
    assert not (P % gp).any() and not (q % gq).any()
    return T, ex, nb, na, P // gp, q // gq

def huff(raw):
    L = obf6.L; p_ = obf6.p_; l_ = obf6.l_
    if not raw: return 0
    src = np.frombuffer(raw, np.uint8); dst = np.zeros(len(raw) * 2 + 700, np.uint8); c = L.huf_enc(p_(src), l_(len(raw)), p_(dst))
    return 1 if c == -1 else min(c, len(raw)) if c > 0 else len(raw)

def varint(z):
    bs = bytearray()
    for x in z.tolist():
        while x >= 128: bs.append((x & 127) | 128); x >>= 7
        bs.append(x)
    return bytes(bs)

def side_bytes(side, bid):
    """per block: k as zigzag value, n as zigzag change from the previous snapshot's n, each column Huffman-coded; 9 bytes framing per column"""
    out = {}
    for b in np.unique(bid):
        sd = side[bid == b]; tot = 0
        for c in range(sd.shape[1]):
            v = sd[:, c].copy()
            if c % 2: v = np.diff(v, prepend=0)
            z = ((v << 1) ^ (v >> 63)).astype(np.uint64); tot += 9 + huff(varint(z))
        out[int(b)] = tot
    return out

def block_sizes(buf):
    nbk = struct.unpack_from('<I', buf, 4)[0]
    return [struct.unpack_from('<qqqQ', buf, 8 + 32 * i)[1] for i in range(nbk)]

def check_codec(buf, T, ex, nb, na, P, q):
    r = obf6.read(buf, flat=False)
    for a, b in ((r['recv_ns'], T), (r['exch_us'], ex), (r['n_bids'], nb), (r['n_asks'], na), (r['price'], P), (r['size'], q)):
        assert np.array_equal(np.asarray(a, np.int64), b)
    return r

def regroup(r, gp=1, gq=1):
    """codec output back to per-message rows"""
    nb = r['n_bids'].astype(np.int64); na = r['n_asks'].astype(np.int64); J = np.r_[0, np.cumsum(nb + na)]
    P = (r['price'].astype(np.int64) * gp).tolist(); q = (r['size'] * gq).tolist(); out = []
    for i in range(len(nb)):
        a = J[i]; m = a + nb[i]; e = J[i + 1]; out.append(((P[a:m], q[a:m]), (P[m:e], q[m:e])))
    return out

def same(S1, S2):
    return all(np.array_equal(a[0], b[0]) and np.array_equal(a[1], b[1]) for x, y in zip(S1, S2) for a, b in zip(x, y))
