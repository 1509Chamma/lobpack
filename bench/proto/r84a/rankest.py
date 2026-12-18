"""Estimate of a price code for change rows that names a level by its rank in the decoder's state R (skip of unchanged levels)
instead of its distance in ticks; new levels add their tick offset from the level above. Entropy estimate with the codec's bin
code (Huffman symbol entropy + raw bits), calibrated by estimating the codec's own tick-gap code the same way."""
import sys; sys.path.insert(0, '/home/claude/bench/proto/r84a')
from snap import *
def binc(v):
    u = v + 1; b = int(u).bit_length() - 1
    return (4 * b + (u - (1 << b)), 0) if b < 2 else (4 * b + ((u >> (b - 2)) & 3), b - 2)
def H(sym):
    v, c = np.unique(np.array(sym), return_counts=True); p = c / c.sum(); return float(-(c * np.log2(p)).sum())
def est(snaps, mode, gp):
    bid = block_id([x[0] for x in snaps]); R = [dict(), dict()]
    tick = {'first': [], 'pos': [], 'raw': 0}; rank = {'first': [], 'pos': [], 'raw': 0}; F = [0, 0]
    for i, (ts, ex, S) in enumerate(snaps):
        if i == 0 or bid[i] != bid[i - 1]: R = [dict(), dict()]; F = [0, 0]
        for s in (0, 1):
            p, q = S[s]; pl = (p // gp).tolist(); W = dict(zip(pl, q.tolist())); r = R[s]
            if pl:
                best, worst = pl[0], pl[-1]
                if mode != 'plain':
                    for x in [x for x in r if better(s, x, best)]: del r[x]
                inr = (lambda x: worst <= x <= best) if s == 0 else (lambda x: best <= x <= worst)
                ch = {k: v for k, v in W.items() if r.get(k) != v}
                ch.update({k: 0 for k in r if (mode == 'plain' or inr(k)) and k not in W})
            else: ch = {k: 0 for k in r} if mode == 'plain' else {}
            ks = sorted(ch, reverse=(s == 0)); rs = sorted(r, reverse=(s == 0)); pos = {x: j for j, x in enumerate(rs)}
            import bisect
            key = [(-x if s == 0 else x) for x in rs]
            prev_rank = -1; prev_p = None
            for j, k in enumerate(ks):
                rem = ch[k] == 0
                # tick code (the codec's): first row zigzag from F, others |gap|-1
                if j == 0: z = k - F[s]; v = (z << 1) ^ (z >> 63); F[s] = k; b, w = binc(v); tick['first'].append(b * 2 + rem); tick['raw'] += w
                else: b, w = binc(abs(k - prev_p) - 1); tick['pos'].append(b * 2 + rem); tick['raw'] += w
                # rank code: existing level -> skip of R levels since the last named one; new level -> skip, then tick offset
                kk = -k if s == 0 else k; at = bisect.bisect_left(key, kk); exists = at < len(key) and key[at] == kk
                skip = at - prev_rank - 1; b, w = binc(skip); st = 'first' if j == 0 else 'pos'
                if exists: rank[st].append(b * 4 + rem); rank['raw'] += w; prev_rank = at
                else:
                    rank[st].append(b * 4 + 2); rank['raw'] += w
                    above = rs[at - 1] if at > 0 else (prev_p if prev_p is not None else F[s])
                    off = abs(k - above) - 1 if at > 0 else abs(k - rs[0]) - 1 if rs else 0
                    b2, w2 = binc(off); rank.setdefault('off', []).append(b2); rank['raw'] += w2; prev_rank = at - 1
                prev_p = k
            for k, v in ch.items():
                if v: r[k] = v
                else: r.pop(k, None)
            if mode == 'shift': R[s] = dict(W)
            elif mode == 'plain': R[s] = dict(W)
    t = (H(tick['first']) + H(tick['pos']) + tick['raw']) / 8; rk = (H(rank['first']) + H(rank['pos']) + H(rank.get('off', [0])) + rank['raw']) / 8
    return round(t), round(rk)
for d, cases in (('cb_ETH_09', [(1, 10), (1, 50), (1, 0), (5, 50), (5, 0)]), ('by_BTC_09', [(1, 10), (1, 50), (5, 50)])):
    full = sample_full(d)
    for every, depth in cases:
        sn = view(full, every, depth); gp, gq = units(sn)
        for mode in (('plain',) if depth == 0 else ('shiftmem',)):
            print(d, every, depth, mode, 'tick-gap est, rank est (bytes):', est(sn, mode, gp), flush=True)
