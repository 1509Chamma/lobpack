"""Round 87: random-access index for the per-order (ITCH) layout. Sizes, work counts and exactness only (no timings).
usage: python3 ra.py NAME EVPATH   -> out/NAME.json, log on stdout
Designs: (a) full checkpoints every K; (b) two-level: full every K1, deltas every K against the last full; (c) chained deltas
(each against the previous checkpoint, full every K1); stream cuts as Pcodec pages (one chunk per stream, a page starts at every
P-grid boundary); a seek table (ts + 16 stream positions + page byte lengths at every P boundary)."""
import sys, os, json, struct, time; sys.path.insert(0, '/home/claude')
import numpy as np, ctypes as ct
from obf.experimental import ordc as oc
from obf.columns import enc, dec
from pcodec import standalone, wrapped, ChunkConfig, PagingSpec
L = oc.L; NS = oc.NS
G = 1 << 12                                   # finest grid: every checkpoint / page boundary is a multiple of G
zz = lambda v: ((v.astype(np.int64) << 1) ^ (v.astype(np.int64) >> 63)).astype(np.uint64)
uz = lambda u: (u >> np.uint64(1)).astype(np.int64) ^ -(u & np.uint64(1)).astype(np.int64)
name, path = sys.argv[1], sys.argv[2]
EV34 = np.dtype([('ts','<u8'),('ref','<u8'),('new_ref','<u8'),('shares','<u4'),('price','<u4'),('type','u1'),('side','u1')])
raw = np.fromfile(path, EV34); e = np.zeros(len(raw), oc.EV)
for k in oc.EV.names: e[k] = raw[k]
del raw
hd, s = oc.transform(e); n = hd['n']; bufs = [np.ascontiguousarray(s[k], np.uint64) for k in oc.STREAMS]
cnt = np.array([len(b) for b in bufs], np.int64); arr = np.array([b.ctypes.data for b in bufs], np.uint64)
truth = {k: np.ascontiguousarray(e[k]) for k in oc.EV.names}; del e
t0 = time.time()
# ---------------- 1. true states at every multiple of G (ordc_ck_make replays from 0 each time)
tmp = {k: np.empty(n, oc.EV.fields[k][0]) for k in oc.EV.names}
grid = list(range(G, n, G)); ST = {}
sides = set()
for i0 in grid:
    ck = oc._CK(); assert L.ordc_ck_make(n, hd['g'], hd['first'], arr.ctypes.data, cnt.ctypes.data, i0, ct.addressof(ck), *[tmp[k].ctypes.data for k in oc._COLS]) >= 0
    Lv = ck.L
    r = np.ctypeslib.as_array(ct.cast(ck.ref, ct.POINTER(ct.c_uint64)), (Lv,)).copy() if Lv else np.zeros(0, np.uint64)
    sh = np.ctypeslib.as_array(ct.cast(ck.shares, ct.POINTER(ct.c_int32)), (Lv,)).copy() if Lv else np.zeros(0, np.int32)
    px = np.ctypeslib.as_array(ct.cast(ck.price, ct.POINTER(ct.c_uint32)), (Lv,)).copy() if Lv else np.zeros(0, np.uint32)
    lp = {i: ck.last_px[i] for i in range(256) if ck.last_px[i]}; sides |= set(lp)
    ST[i0] = dict(ref=r, sh=sh, px=px, pos=np.array(list(ck.pos), np.int64), ts=ck.ts, prev_ref=ck.prev_ref, prev_match=ck.prev_match, lp=lp)
    L.ordc_ck_free(ct.addressof(ck))
del tmp
sides = sorted(sides)
EMPTY = dict(ref=np.zeros(0, np.uint64), sh=np.zeros(0, np.int32), px=np.zeros(0, np.uint32))
live = np.array([len(ST[i]['ref']) for i in grid]); print(f'{name}: n={n:,}, {len(grid)} states at 2^12 grid, live mean {live.mean():.0f} max {live.max()} ({time.time()-t0:.0f}s)', flush=True)

# ---------------- 2. checkpoint bodies
def full_enc(S):
    return enc(zz(np.diff(S['ref'].astype(np.int64), prepend=np.int64(0)))) + enc(S['sh'].astype(np.uint64)) + enc(zz(np.diff(S['px'].astype(np.int64), prepend=np.int64(0))))
def full_dec(b):
    dr, o = dec(b, 0); ds, o = dec(b, o); dp, o = dec(b, o); assert o == len(b)
    return dict(ref=np.cumsum(uz(dr)).astype(np.uint64), sh=ds.astype(np.int32), px=np.cumsum(uz(dp)).astype(np.uint32))
def delta_enc(B, T):
    """T's live orders = B's survivors in B's order, then the orders added since (arrival order). Body: flag byte; removed set as
    a bitmap over B or as gaps (whichever is smaller); survivors whose size fell: gaps + decreases; new orders as a full body."""
    keep = np.isin(B['ref'], T['ref'], assume_unique=True); nk = int(keep.sum())
    assert np.array_equal(T['ref'][:nk], B['ref'][keep]), 'survivors are not a prefix'      # the property the design rests on
    assert np.array_equal(T['px'][:nk], B['px'][keep])
    rem = np.flatnonzero(~keep)
    bm = np.packbits(~keep).tobytes(); gp = enc(np.diff(rem, prepend=-1).astype(np.uint64) - np.uint64(1)) if len(rem) else b''
    flag = 0; out = b''
    if len(rem):
        if len(bm) + 0 < len(gp): flag |= 1; out += bm
        else: flag |= 2; out += gp
    bsh = B['sh'][keep]; tsh = T['sh'][:nk]; ch = np.flatnonzero(bsh != tsh)
    if len(ch):
        dd = bsh[ch].astype(np.int64) - tsh[ch].astype(np.int64); assert (dd > 0).all()
        flag |= 4; out += enc(np.diff(ch, prepend=-1).astype(np.uint64) - np.uint64(1)) + enc(dd.astype(np.uint64))
    if len(T['ref']) > nk:
        flag |= 8; base = np.int64(B['ref'][-1]) if len(B['ref']) else np.int64(0)
        out += enc(zz(np.diff(T['ref'][nk:].astype(np.int64), prepend=base))) + enc(T['sh'][nk:].astype(np.uint64)) + enc(zz(np.diff(T['px'][nk:].astype(np.int64), prepend=np.int64(0))))
    return bytes([flag]) + out
def delta_dec(B, b):
    flag = b[0]; o = 1; LB = len(B['ref'])
    if flag & 1: nb = (LB + 7) // 8; rmv = np.unpackbits(np.frombuffer(b[o:o + nb], np.uint8))[:LB].astype(bool); o += nb
    elif flag & 2: g, o = dec(b, o); rmv = np.zeros(LB, bool); rmv[np.cumsum(g.astype(np.int64) + 1) - 1] = True
    else: rmv = np.zeros(LB, bool)
    keep = ~rmv; r = B['ref'][keep]; sh = B['sh'][keep].copy(); px = B['px'][keep]
    if flag & 4:
        g, o = dec(b, o); dd, o = dec(b, o); idx = np.cumsum(g.astype(np.int64) + 1) - 1; sh[idx] -= dd.astype(np.int32)
    if flag & 8:
        dr, o = dec(b, o); ds, o = dec(b, o); dp, o = dec(b, o); base = np.int64(B['ref'][-1]) if LB else np.int64(0)
        nr = (base + np.cumsum(uz(dr))).astype(np.uint64); r = np.concatenate([r, nr]); sh = np.concatenate([sh, ds.astype(np.int32)]); px = np.concatenate([px, np.cumsum(uz(dp)).astype(np.uint32)])
    assert o == len(b)
    return dict(ref=r, sh=sh, px=px)
same = lambda A, B: all(np.array_equal(A[k], B[k]) and A[k].dtype == B[k].dtype for k in ('ref', 'sh', 'px'))
state = lambda i: EMPTY if i == 0 else ST[i]
FULL = {}
for i in grid:
    b = full_enc(ST[i]); FULL[i] = len(b); assert same(full_dec(b), ST[i])
DCACHE = {}; nverified = [0]
def dsize(t, base):
    key = (t, base)
    if key not in DCACHE:
        b = delta_enc(state(base), ST[t]); assert same(delta_dec(state(base), b), ST[t]); nverified[0] += 1   # every delta decodes exactly
        DCACHE[key] = len(b)
    return DCACHE[key]
print(f'  full bodies: {sum(FULL.values())*8/sum(len(ST[i]["ref"]) for i in grid):.2f} bits per live order', flush=True)

# ---------------- 3. stream pages at P grid + seek table
base_stream_bytes = sum(len(standalone.simple_compress(b.astype(np.int64), ChunkConfig(compression_level=8))) for b in bufs if len(b))
POS = {0: np.zeros(NS, np.int64)}; POS.update({i: ST[i]['pos'] for i in grid}); TS = {0: hd['first']}; TS.update({i: ST[i]['ts'] for i in grid})
PAGE = {}            # P -> dict(overhead_bytes, table_bytes, cell[s][b] bytes, meta[s] bytes)
Ps = [1 << k for k in range(12, 21) if (1 << k) < n]
CH = 1 << 18          # chunk grid in events (Pcodec bins adapt per chunk, as in simple_compress's 2^18-value chunks); pages at the P grid inside
def pages_for(P, keep_pages=False, C=CH):
    C = max(C, P); bnd = list(range(0, n, P)); cellb = np.zeros((NS, len(bnd)), np.int64); nch = (n + C - 1) // C; chm = np.zeros((NS, nch), np.int64); tot = 0; kept = {}
    for si, b in enumerate(bufs):
        if not len(b): continue
        ps = np.array([POS[x][si] for x in bnd] + [cnt[si]]); fc = wrapped.FileCompressor(); h = fc.write_header(); tot += len(h); allp = []; allsz = []; allne = []; metas = []
        for ch in range(nch):
            lo, hi = ch * (C // P), min((ch + 1) * (C // P), len(bnd))
            ne = lo + np.flatnonzero(ps[lo + 1:hi + 1] > ps[lo:hi])
            if not len(ne): continue
            sizes = (ps[ne + 1] - ps[ne]).tolist(); v = b[ps[lo]:ps[hi]].astype(np.int64)
            cc = fc.chunk_compressor(v, ChunkConfig(compression_level=8, paging_spec=PagingSpec.exact_page_sizes(sizes)))
            m = cc.write_meta(); pgs = [cc.write_page(i) for i in range(len(sizes))]
            chm[si, ch] = len(m); tot += len(m) + sum(len(p) for p in pgs); cellb[si, ne] = [len(p) for p in pgs]
            allp += pgs; allsz += sizes; allne += list(ne); metas += [m] * len(pgs)
        if keep_pages: kept[si] = (h, metas, allp, np.array(allne), allsz)
    tsc = np.array([TS[x] for x in bnd], np.int64); posc = np.array([POS[x] for x in bnd], np.int64)
    tbl = enc(zz(np.diff(tsc, prepend=np.int64(0)))) + b''.join(enc(zz(np.diff(posc[:, k], prepend=np.int64(0)))) for k in range(NS)) + b''.join(enc(cellb[k].astype(np.uint64)) for k in range(NS)) + b''.join(enc(chm[k].astype(np.uint64)) for k in range(NS))
    return dict(over=tot - base_stream_bytes, table=len(tbl), cell=cellb, chm=chm, C=C, kept=kept, tsb=len(enc(zz(np.diff(tsc, prepend=np.int64(0))))))
one_chunk = {}
for P in [1 << 14]:
    one_chunk[P] = pages_for(P, C=1 << 40)['over'] * 8 / n
    print(f'  (one chunk per stream, pages every 2^14: stream bytes {one_chunk[P]:+.4f} bits/event)', flush=True)
for P in Ps:
    PAGE[P] = pages_for(P)
    print(f'  pages every 2^{P.bit_length()-1}: stream bytes {PAGE[P]["over"]*8/n:+.4f} bits/event, seek table {PAGE[P]["table"]*8/n:.4f} bits/event (ts column alone {PAGE[P]["tsb"]*8/n:.4f})', flush=True)

# checkpoint rows (per checkpoint on the K grid): kind, prev_ref, prev_match, last price per side, live count, body length
def ckrows_bytes(K, kinds_len):
    ids = list(range(K, n, K))
    cols = [np.array([ST[i]['prev_ref'] for i in ids], np.int64), np.array([ST[i]['prev_match'] for i in ids], np.int64),
            np.array([len(ST[i]['ref']) for i in ids], np.int64)] + [np.array([ST[i]['lp'].get(sd, 0) for i in ids], np.int64) for sd in sides]
    b = b''.join(enc(zz(np.diff(c, prepend=np.int64(0)))) for c in cols) + enc(np.array(kinds_len, np.uint64)) + bytes((len(ids) + 7) // 8)   # kind bits
    return len(b)

# ---------------- 4. designs: sizes and access work at random targets
rng = np.random.default_rng(87); J = np.sort(rng.integers(0, n, 4000)).astype(np.int64)
Ks = [1 << k for k in range(12, 21) if (1 << k) < n]
res = dict(n=n, live_mean=float(live.mean()), live_max=int(live.max()), base_stream_bytes=base_stream_bytes, file_bits_per_event=base_stream_bytes * 8 / n,
           full_bits_per_live=sum(FULL.values()) * 8 / sum(len(ST[i]['ref']) for i in grid), pages={}, designs=[])
for P in Ps: res['pages'][P] = dict(over_bpe=PAGE[P]['over'] * 8 / n, table_bpe=PAGE[P]['table'] * 8 / n, ts_bpe=PAGE[P]['tsb'] * 8 / n)
CS = {P: np.concatenate([[0], np.cumsum(PAGE[P]['cell'].sum(0))]) for P in Ps}
CM = {P: np.concatenate([[0], np.cumsum(PAGE[P]['chm'].sum(0))]) for P in Ps}
for K in Ks:
    ids = list(range(K, n, K))
    for design in ['full', 'two', 'chain']:
        K1s = [None] if design == 'full' else [K << m for m in range(1, 11) if (K << m) <= (1 << 22) and (K << m) < 2 * n]
        for K1 in K1s:
            body = {}; cost = {}
            for i in ids:
                if design == 'full' or i % K1 == 0 or i == K: body[i] = FULL[i]; cost[i] = (FULL[i], len(ST[i]['ref'])); continue
                fb = (i // K1) * K1 or K                       # the first group's base is the full checkpoint at K, not the empty book
                if design == 'two': body[i] = dsize(i, fb); cost[i] = ((FULL[fb] if fb else 0) + body[i], (len(ST[fb]['ref']) if fb else 0) + len(ST[i]['ref']))
                else:
                    body[i] = dsize(i, i - K); pb, po = cost[i - K] if i - K > 0 else (0, 0); cost[i] = (pb + body[i], po + len(ST[i]['ref']))
            ckb = sum(body.values()) + ckrows_bytes(K, list(body.values()))
            cba = np.array([0] + [cost[i][0] for i in ids]); oda = np.array([0] + [cost[i][1] for i in ids])
            c = (J // K) * K; cb = cba[J // K]; od = oda[J // K]; ev = J - c + 1
            for P in [p for p in Ps if p <= K]:
                add = ckb + PAGE[P]['over'] + PAGE[P]['table']
                b0, b1 = c // P, J // P; Cc = PAGE[P]['C']; sb = CS[P][b1 + 1] - CS[P][b0] + CM[P][J // Cc + 1] - CM[P][c // Cc]; se = (b1 - b0 + 1) * P
                W = ev + 0.5 * se + cb * 8 / 34    # work model (event-equivalents): replayed events + 0.5 per event of stream pages decoded (r80: 8.7 vs 17 ns/event) + one per 34 bits of checkpoint data decoded (about one order)
                q = lambda x: (float(np.median(x)), float(np.percentile(x, 95)))
                res['designs'].append(dict(design=design, K=K, K1=K1, P=P, add_bpe=add * 8 / n, ck_bpe=ckb * 8 / n, page_bpe=(PAGE[P]['over'] + PAGE[P]['table']) * 8 / n,
                    ck_bytes=q(cb), ev=q(ev), sb=q(sb), orders=q(od), W=q(W),
                    delta_share=(sum(v for i, v in body.items() if design != 'full' and i % K1 and i != K) / max(1, sum(FULL[i] for i in ids if design != 'full' and i % K1 and i != K)))))
    print(f'  K=2^{K.bit_length()-1} done ({len(DCACHE)} deltas verified, {time.time()-t0:.0f}s)', flush=True)

# ---------------- 5. replay check: every 2^12 segment replayed from a state rebuilt from the index (chained deltas, full every 2^16)
def mk_ck(i, S):
    ck = oc._CK()
    for k in range(NS): ck.pos[k] = int(POS[i][k])
    ck.ts, ck.prev_ref, ck.prev_match = int(ST[i]['ts']), int(ST[i]['prev_ref']), int(ST[i]['prev_match'])
    for sd, v in ST[i]['lp'].items(): ck.last_px[sd] = v
    ck.L = len(S['ref']); keep = (np.ascontiguousarray(S['ref']), np.ascontiguousarray(S['sh']), np.ascontiguousarray(S['px']))
    ck.ref, ck.shares, ck.price = keep[0].ctypes.data, keep[1].ctypes.data, keep[2].ctypes.data
    return ck, keep
out = {k: np.zeros(n, oc.EV.fields[k][0]) for k in oc.EV.names}; ptr = [out[k].ctypes.data for k in oc._COLS]
prev = EMPTY; nseg = 0
for i in grid:
    b = full_enc(ST[i]) if i % (1 << 16) == 0 else delta_enc(prev, ST[i])
    S = full_dec(b) if i % (1 << 16) == 0 else delta_dec(prev, b); prev = S
    ck, keep = mk_ck(i, S)
    assert L.ordc_seg(n, hd['g'], hd['first'], arr.ctypes.data, cnt.ctypes.data, i, min(i + G, n), ct.addressof(ck), 1, *ptr) >= 0; nseg += 1
assert L.ordc_seg(n, hd['g'], hd['first'], arr.ctypes.data, cnt.ctypes.data, 0, min(G, n), None, 1, *ptr) >= 0
replay_ok = all(np.array_equal(out[k], truth[k]) for k in oc.EV.names)
print(f'  replay from rebuilt checkpoints: {nseg} segments, every event identical: {replay_ok}', flush=True)
# a reader that has ONLY the pages of one segment (P = K = 2^14) and the seek table; 40 random segments
P = 1 << 14; pk = pages_for(P, keep_pages=True)['kept']; okp = 0; segs = rng.choice([i for i in grid if i % P == 0], min(40, n // P - 1), replace=False)
for c in segs:
    c = int(c); hi = min(c + P, n); part = [np.zeros(max(1, cnt[si]), np.uint64) for si in range(NS)]
    for si in range(NS):
        if si not in pk: continue
        h, metas, pgs, ne, sizes = pk[si]; ps0 = POS[c][si]
        starts = np.concatenate([[0], np.cumsum(sizes)[:-1]]); w = np.flatnonzero(starts == ps0); m = metas[w[0]] if len(w) else None
        if not len(w): continue                                  # no values of this stream from c on
        fd, _ = wrapped.FileDecompressor.new(h); cd, _ = fd.chunk_decompressor(m, 'i64'); dst = np.empty(sizes[w[0]], np.int64)
        cd.read_page_into(pgs[w[0]], sizes[w[0]], dst); part[si][ps0:ps0 + sizes[w[0]]] = dst.view(np.uint64)
    pa = np.array([x.ctypes.data for x in part], np.uint64)
    ck, keep = mk_ck(c, ST[c]); o2 = {k: np.zeros(n, oc.EV.fields[k][0]) for k in oc.EV.names}
    r_ = L.ordc_seg(n, hd['g'], hd['first'], pa.ctypes.data, cnt.ctypes.data, c, hi, ct.addressof(ck), 1, *[o2[k].ctypes.data for k in oc._COLS])
    okp += int(r_ >= 0 and all(np.array_equal(o2[k][c:hi], truth[k][c:hi]) for k in oc.EV.names))
print(f'  segments read from their own pages only: {okp}/{len(segs)} identical', flush=True)
# time seek: timestamp -> event number from the seek table's ts column + one gap-stream page (P = 2^14); 300 random times
ts_all = truth['ts']; tq = rng.integers(int(ts_all[0]), int(ts_all[-1]) + 1, 300); bnd = np.arange(0, n, P); tsb = np.array([TS[int(x)] for x in bnd]); okt = 0; gapb = []
gi = oc.STREAMS.index('gap'); h, metas, pgs, ne, sizes = pk[gi]
for t in tq:
    b = int(np.searchsorted(tsb, t, side='right')) - 1; b = max(b, 0)      # last boundary with ts <= t   (gap stream: one value per event)
    fd, _ = wrapped.FileDecompressor.new(h); cd, _ = fd.chunk_decompressor(metas[b], 'i64'); dst = np.empty(sizes[b], np.int64); cd.read_page_into(pgs[b], sizes[b], dst)
    tsx = np.int64(TS[int(bnd[b])]) + np.cumsum(uz(dst.view(np.uint64)))
    j = int(bnd[b]) + int(np.searchsorted(tsx.astype(np.uint64), np.uint64(t), side='left'))
    okt += int(j == int(np.searchsorted(ts_all, np.uint64(t), side='left'))); gapb.append(len(pgs[b]))
print(f'  time seeks: {okt}/{len(tq)} land on the same first event at or after the time; gap page bytes median {np.median(gapb):.0f}', flush=True)
res.update(one_chunk_over_bpe_2_14=one_chunk[1 << 14], replay_ok=replay_ok, replay_segments=nseg, page_only_ok=f'{okp}/{len(segs)}', time_seek_ok=f'{okt}/{len(tq)}', gap_page_bytes_med=float(np.median(gapb)),
           deltas_verified=nverified[0], full_verified=len(FULL))
# survival / delta share summary at a few spacings
for lag in [1 << 12, 1 << 14, 1 << 16, 1 << 18]:
    ids = [i for i in grid if i % lag == 0 and i - lag > 0]
    if ids: res.setdefault('delta_share_chain', {})[lag] = sum(dsize(i, i - lag) for i in ids) / sum(FULL[i] for i in ids)
os.makedirs('/home/claude/bench/proto/r87/out', exist_ok=True)
json.dump(res, open(f'/home/claude/bench/proto/r87/out/{name}.json', 'w'), default=lambda x: int(x) if isinstance(x, np.integer) else float(x))
print(f'  done {time.time()-t0:.0f}s', flush=True)
import resource; print(f'  peak RSS {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024:.0f} MB', flush=True)
