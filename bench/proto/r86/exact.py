"""Round 86: per-block exact-cost choice vs today's sampled writer. Sizes and correctness only (no timing)."""
import os, sys, json, struct, itertools
os.environ['OBF_THREADS'] = '1'
sys.path.insert(0, '/home/claude'); sys.path.insert(0, '/home/claude/bench')
import numpy as np
import harness as h
from obf import obf6

KINDS = (False, True, 'undo'); STEPS = (False, True); REFS = (False, True)
COMBOS = list(itertools.product(KINDS, STEPS, REFS))
def kname(k): return {False: 'plain', True: 'slot', 'undo': 'undo'}[k]
def cname(c): return f"{kname(c[0])}/{'step' if c[1] else 'delay'}/{'refs' if c[2] else 'norefs'}"

def args(t):
    m, r = t['messages'], t['rows']; ex = m['exch_ns']
    assert not (ex % 1000).any()
    return (np.asarray(m['recv_ns'], np.int64), np.asarray(ex // 1000, np.int64), np.asarray(m['n_bids'], np.int64),
            np.asarray(m['n_asks'], np.int64), np.asarray(r['price'], np.int64), np.asarray(r['size'], np.int64))

def cuts(T, chunk_s):
    c = (T - T[0]) // (chunk_s * 10**9); return np.r_[0, np.flatnonzero(np.diff(c)) + 1, len(T)]

def assemble(T, J, cut, blobs):
    out = [(int(T[cut[i]]), x, int(J[cut[i+1]] - J[cut[i]])) for i, x in enumerate(blobs)]
    head = b'OBF6' + struct.pack('<I', len(out)) + b''.join(struct.pack('<qqqQ', t, len(x), r, obf6._xxh(x)) for t, x, r in out)
    return head + struct.pack('<Q', obf6._xxh(head)) + b''.join(x for _, x, _ in out)

def check(buf, t):
    d = obf6.read(buf, flat=False)
    got = {'messages': dict(recv_ns=d['recv_ns'], exch_ns=np.asarray(d['exch_us'], np.int64) * 1000, n_bids=d['n_bids'].astype(np.int64), n_asks=d['n_asks'].astype(np.int64)),
           'rows': dict(price=d['price'], size=d['size'])}
    return all(not h.same(t[k], got[k]) for k in t)

def run(name, lengths=(300, 600, 1200, 1800, 3600)):
    _, t = h.tables(name); T, ex, nb, na, P, q = args(t); J = np.r_[0, np.cumsum(nb + na)]
    res = dict(name=name, msgs=len(T), rows=len(P))
    today = obf6.write(T, ex, nb.astype(np.uint32), na.astype(np.uint32), P, q); res['today'] = len(today)
    res['today_ok'] = check(today, t)
    for L in lengths:
        cut = cuts(T, L); nbk = len(cut) - 1; hdr = 4 + 4 + 32 * nbk + 8
        def enc(i, sl, step, refs):
            m = slice(cut[i], cut[i+1]); j = slice(J[cut[i]], J[cut[i+1]])
            return obf6.encode_block(T[m], ex[m], nb[m], na[m], P[j], q[j], 19, None, refs, sl, step)
        size = np.zeros((nbk, len(COMBOS)), np.int64); streams = {}; blobs = {}
        est = np.zeros((nbk, 2), np.int64)      # step=None (the writer's estimate) for plain and undo, refs off
        for i in range(nbk):
            for ci, c in enumerate(COMBOS):
                b, st = enc(i, *c); size[i, ci] = len(b); streams[(i, ci)] = st; blobs[(i, ci)] = b
            for kk, k in enumerate((False, 'undo')): est[i, kk] = len(enc(i, k, None, False)[0])
        idx = {c: ci for ci, c in enumerate(COMBOS)}
        r = dict(blocks=nbk, msgs_per_block=[int(cut[i+1] - cut[i]) for i in range(nbk)], hdr=hdr)
        # (B) full-info version of today's rule: plain and undo by the step estimate, undo kept if < 0.97 plain
        fi = [int(est[i, 1]) if est[i, 1] < 0.97 * est[i, 0] else int(est[i, 0]) for i in range(nbk)]
        fi_kind = ['undo' if est[i, 1] < 0.97 * est[i, 0] else 'plain' for i in range(nbk)]
        r['fullinfo_rule'] = hdr + sum(fi); r['fullinfo_kind'] = fi_kind
        # step estimate vs exact step (plain and undo, refs off)
        se = 0
        for i in range(nbk):
            for kk, k in enumerate((False, 'undo')):
                se += est[i, kk] - min(size[i, idx[(k, False, False)]], size[i, idx[(k, True, False)]])
        r['step_est_loss_bytes'] = int(se)
        r['step_est_wrong'] = int(sum(est[i, kk] != min(size[i, idx[(k, False, False)]], size[i, idx[(k, True, False)]]) for i in range(nbk) for kk, k in enumerate((False, 'undo'))))
        # (C) exact over plain/undo x step, 3% threshold, refs off
        def best(i, combos, thr):
            pl = [c for c in combos if c[0] is False]; sk = [c for c in combos if c[0] is not False]
            bp = min(pl, key=lambda c: size[i, idx[c]]); bs = min(sk, key=lambda c: size[i, idx[c]]) if sk else None
            if bs is not None and size[i, idx[bs]] < thr * size[i, idx[bp]]: return bs
            return bp
        sets = {'exact_pu_step_thr3': ([c for c in COMBOS if c[0] in (False, 'undo') and not c[2]], 0.97),
                'exact_pu_step_nothr': ([c for c in COMBOS if c[0] in (False, 'undo') and not c[2]], 1.0),
                'exact_all_norefs_nothr': ([c for c in COMBOS if not c[2]], 1.0),
                'exact_all_thr3': (COMBOS, 0.97),
                'exact_all_nothr': (COMBOS, 1.0)}
        for k, (cs, thr) in sets.items():
            ch = [best(i, cs, thr) for i in range(nbk)]
            r[k] = hdr + int(sum(size[i, idx[c]] for i, c in enumerate(ch))); r[k + '_choice'] = [cname(c) for c in ch]
            if k == 'exact_all_nothr' or k == 'exact_pu_step_thr3':
                buf = assemble(T, J, cut, [blobs[(i, idx[c])] for i, c in enumerate(ch)]); assert len(buf) == r[k]
                r[k + '_ok'] = check(buf, t)
        # (F) best fixed combo for the hour
        tot = {cname(c): hdr + int(size[:, idx[c]].sum()) for c in COMBOS}; r['fixed'] = tot
        # (H6) per-stream optimistic bound: each stream min(plain, undo), same step choice (exact best per kind), refs off
        ps = 0
        for i in range(nbk):
            cp = min([(False, s, False) for s in STEPS], key=lambda c: size[i, idx[c]]); cu = min([('undo', s, False) for s in STEPS], key=lambda c: size[i, idx[c]])
            a, b = streams[(i, idx[cp])], streams[(i, idx[cu])]; full = size[i, idx[cp]] - sum(a.values())
            ps += full + sum(min(a[k], b[k]) for k in a)
        r['perstream_bound'] = hdr + int(ps)
        if L == 600:
            # sampled rule reconstruction: prefix ratio of each group head (blocks >= 2000 msgs), which kinds were encoded
            heads = [i for i in range(0, nbk, 6) if cut[i+1] - cut[i] >= 2000]; pr = {}
            for i in heads:
                e = cut[i] + (cut[i+1] - cut[i]) // 10; m = slice(cut[i], e); j = slice(J[cut[i]], J[e])
                a0 = len(obf6.encode_block(T[m], ex[m], nb[m], na[m], P[j], q[j], 19, None, False, False, None)[0])
                a1 = len(obf6.encode_block(T[m], ex[m], nb[m], na[m], P[j], q[j], 19, None, False, 'undo', None)[0])
                pr[i] = a1 / a0
            r['prefix_ratio'] = {int(k): round(v, 4) for k, v in pr.items()}
            r['block_ratio_undo_plain'] = [round(float(est[i, 1] / est[i, 0]), 4) for i in range(nbk)]
            r['size_matrix'] = {cname(c): size[:, idx[c]].tolist() for c in COMBOS}
        res[f'L{L}'] = r
        del blobs, streams
    return res

if __name__ == '__main__':
    name = sys.argv[1]; out = f'/home/claude/bench/proto/r86/out_{name}.json'
    res = run(name); json.dump(res, open(out, 'w'), indent=1)
    print(name, res['today'], res['today_ok'], res['L600']['fullinfo_rule'], res['L600']['exact_all_nothr'], res['L600']['exact_all_nothr_ok'])
