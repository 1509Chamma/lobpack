"""Round 80: checkpoints every K events: size added, random-access latency, 2-thread full decode; QQQ and AA."""
import sys, os, time, struct, json; os.environ.setdefault('OBF_THREADS', '1'); sys.path.insert(0, '/home/claude'); sys.path.insert(0, '/home/claude/bench')
import numpy as np, ctypes as ct, harness as h
from concurrent.futures import ThreadPoolExecutor
from obf.experimental import ordc as oc
from obf.columns import enc
from pcodec import standalone, ChunkConfig
L = oc.L; zz = lambda v: ((v.astype(np.int64) << 1) ^ (v.astype(np.int64) >> 63)).astype(np.uint64)
def ck_bytes(ck):
    Lv = ck.L; ref = np.ctypeslib.as_array(ct.cast(ck.ref, ct.POINTER(ct.c_uint64)), (Lv,)).copy() if Lv else np.zeros(0, np.uint64)
    sh = np.ctypeslib.as_array(ct.cast(ck.shares, ct.POINTER(ct.c_int32)), (Lv,)).copy() if Lv else np.zeros(0, np.int32)
    px = np.ctypeslib.as_array(ct.cast(ck.price, ct.POINTER(ct.c_uint32)), (Lv,)).copy() if Lv else np.zeros(0, np.uint32)
    lp = [(i, ck.last_px[i]) for i in range(256) if ck.last_px[i]]
    fixed = struct.pack('<BqQQQ', 1, 0, ck.ts, ck.prev_ref, ck.prev_match) + struct.pack('<16q', *ck.pos) + struct.pack('<H', len(lp)) + b''.join(struct.pack('<BQ', i, v) for i, v in lp) + struct.pack('<q', Lv)
    body = enc(zz(np.diff(ref.astype(np.int64), prepend=np.int64(0)))) + enc(sh.astype(np.uint64)) + enc(zz(np.diff(px.astype(np.int64), prepend=np.int64(0))))
    return len(fixed), len(body)
out = {}
for loc in sys.argv[1].split(','):
    _, t = h.itch_table(loc); ev = t['events']; e = np.zeros(len(ev['ts']), oc.EV)
    for k in ev: e[k] = ev[k]
    hd, s = oc.transform(e); n = hd['n']; bufs = [np.ascontiguousarray(s[k], np.uint64) for k in oc.STREAMS]
    cnt = np.array([len(b) for b in bufs], np.int64); arr = np.array([b.ctypes.data for b in bufs], np.uint64)
    cols = lambda m: {k: np.empty(m, oc.EV.fields[k][0]) for k in oc.EV.names}
    full = cols(n); fp = [full[k].ctypes.data for k in oc._COLS]
    ts1 = []
    for _ in range(5): t0 = time.perf_counter(); assert L.ordc_inverse_cols(n, hd['g'], hd['first'], arr.ctypes.data, cnt.ctypes.data, *fp) == 0; ts1.append(time.perf_counter() - t0)
    t_r = np.median(ts1) / n * 1e9
    whole = sum(len(standalone.simple_compress(b.astype(np.int64), ChunkConfig(compression_level=8))) for b in bufs if len(b))
    res = dict(n=n, replay_ns_per_event=round(t_r, 2), pcodec_whole_bytes=whole, K={})
    print(f'{loc}: n={n}, full replay {t_r:.1f} ns/event, streams {whole} B', flush=True)
    for lk in range(14, 21):
        K = 1 << lk
        if K >= n: break
        cps = list(range(K, n, K)); cks = []; fx = bd = 0; Ls = []
        tmp = cols(n)
        for i0 in cps:
            ck = oc._CK()
            assert L.ordc_ck_make(n, hd['g'], hd['first'], arr.ctypes.data, cnt.ctypes.data, i0, ct.addressof(ck), *[tmp[k].ctypes.data for k in oc._COLS]) >= 0
            a, b = ck_bytes(ck); fx += a; bd += b; Ls.append(ck.L); cks.append(ck)
        # streams cut at checkpoints: event index -> each stream's position at the cut
        pos = [[0] * 16] + [list(c.pos) for c in cks] + [list(cnt)]
        seg_bytes = 0; seg_dec = []
        for si, b in enumerate(bufs):
            for a_, z_ in zip(pos[:-1], pos[1:]):
                part = b[a_[si]:z_[si]].astype(np.int64)
                if len(part): seg_bytes += len(standalone.simple_compress(part, ChunkConfig(compression_level=8)))
        # decode time of one segment of every stream (the one around the middle)
        mid = len(pos) // 2; segs = [bufs[si][pos[mid - 1][si]:pos[mid][si]].astype(np.int64) for si in range(16)]
        comp = [standalone.simple_compress(x, ChunkConfig(compression_level=8)) if len(x) else None for x in segs]
        td = []
        for _ in range(21):
            t0 = time.perf_counter_ns(); [standalone.simple_decompress(c) for c in comp if c is not None]; td.append(time.perf_counter_ns() - t0)
        seg_decode_us = np.median(td) / 1000
        # random access: replay from the nearest checkpoint before j up to j (streams already decoded)
        rng = np.random.default_rng(80); js = rng.integers(K, n, 200); acc = []; small = cols(K + 1)
        sp = [small[k].ctypes.data for k in oc._COLS]
        for j in js:
            c = int(j // K) - 1; i0 = cps[c]
            t0 = time.perf_counter_ns(); r = L.ordc_seg(n, hd['g'], hd['first'], arr.ctypes.data, cnt.ctypes.data, i0, int(j) + 1, ct.addressof(cks[c]), 1,
                                                        *[p - 0 for p in [full[k].ctypes.data for k in oc._COLS]]); acc.append(time.perf_counter_ns() - t0)
            assert r >= 0
        # full decode on 2 threads from the checkpoints (segments split between the threads)
        bounds = [0] + cps + [n]
        def run(lo, hi):
            for si in range(lo, hi):
                a_, z_ = bounds[si], bounds[si + 1]
                r = L.ordc_inverse_cols(n, hd['g'], hd['first'], arr.ctypes.data, cnt.ctypes.data, *fp) if False else \
                    (L.ordc_seg(n, hd['g'], hd['first'], arr.ctypes.data, cnt.ctypes.data, a_, z_, ct.addressof(cks[si - 1]), 1, *fp) if si else
                     L.ordc_seg(n, hd['g'], hd['first'], arr.ctypes.data, cnt.ctypes.data, 0, z_, ct.addressof(cks[0]), 0, *fp))
                assert r >= 0
        nseg = len(bounds) - 1; t2 = []
        for _ in range(3):
            t0 = time.perf_counter()
            with ThreadPoolExecutor(2) as ex: list(ex.map(lambda ab: run(*ab), [(0, nseg // 2), (nseg // 2, nseg)]))
            t2.append(time.perf_counter() - t0)
        ok = all(np.array_equal(full[k], ev[k]) for k in ev)
        r_ = dict(checkpoints=len(cps), live_mean=float(np.mean(Ls)), live_max=int(max(Ls)), ck_fixed_bits_per_event=fx * 8 / n, ck_body_bits_per_event=bd * 8 / n,
                  bits_per_live_order=bd * 8 / max(1, sum(Ls)), seg_overhead_bits_per_event=(seg_bytes - whole) * 8 / n, seg_decode_us=seg_decode_us,
                  access_us_median=np.median(acc) / 1000, access_us_p95=float(np.percentile(acc, 95)) / 1000, two_thread_ns_per_event=np.median(t2) / n * 1e9, exact=ok)
        res['K'][K] = r_
        print(f"  K=2^{lk}: {len(cps)} ck, live mean {r_['live_mean']:.0f} max {r_['live_max']}, ck {r_['ck_fixed_bits_per_event']+r_['ck_body_bits_per_event']:.4f} b/ev "
              f"({r_['bits_per_live_order']:.1f} b/live order), stream cuts +{r_['seg_overhead_bits_per_event']:.4f} b/ev, segment decode {seg_decode_us:.0f} us, "
              f"access median {r_['access_us_median']:.0f} us p95 {r_['access_us_p95']:.0f} us, 2 threads {r_['two_thread_ns_per_event']:.1f} ns/ev, exact {ok}", flush=True)
        for c in cks: L.ordc_ck_free(ct.addressof(c))
    out[loc] = res
json.dump(out, open('/home/claude/bench/results/r80_ck_sweep.json', 'w'), indent=1, default=float)
