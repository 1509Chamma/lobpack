"""Round 80b: what is in a checkpoint (bits for ref, shares, price) and how much of the live set survives between checkpoints."""
import sys, os, json; sys.path.insert(0, '/home/claude'); sys.path.insert(0, '/home/claude/bench')
import numpy as np, ctypes as ct, harness as h
from obf.experimental import ordc as oc
from obf.columns import enc
L = oc.L; zz = lambda v: ((v.astype(np.int64) << 1) ^ (v.astype(np.int64) >> 63)).astype(np.uint64)
out = {}
for loc in sys.argv[1].split(','):
    _, t = h.itch_table(loc); ev = t['events']; e = np.zeros(len(ev['ts']), oc.EV)
    for k in ev: e[k] = ev[k]
    hd, s = oc.transform(e); n = hd['n']; bufs = [np.ascontiguousarray(s[k], np.uint64) for k in oc.STREAMS]
    cnt = np.array([len(b) for b in bufs], np.int64); arr = np.array([b.ctypes.data for b in bufs], np.uint64)
    tmp = {k: np.empty(n, oc.EV.fields[k][0]) for k in oc.EV.names}
    K0 = 1 << 14; snaps = []; parts = np.zeros(3); fixed = 0
    for i0 in range(K0, n, K0):
        ck = oc._CK(); assert L.ordc_ck_make(n, hd['g'], hd['first'], arr.ctypes.data, cnt.ctypes.data, i0, ct.addressof(ck), *[tmp[k].ctypes.data for k in oc._COLS]) >= 0
        Lv = ck.L
        ref = np.ctypeslib.as_array(ct.cast(ck.ref, ct.POINTER(ct.c_uint64)), (Lv,)).copy(); sh = np.ctypeslib.as_array(ct.cast(ck.shares, ct.POINTER(ct.c_int32)), (Lv,)).copy()
        px = np.ctypeslib.as_array(ct.cast(ck.price, ct.POINTER(ct.c_uint32)), (Lv,)).copy()
        parts += [len(enc(zz(np.diff(ref.astype(np.int64), prepend=np.int64(0))))) * 8, len(enc(sh.astype(np.uint64))) * 8, len(enc(zz(np.diff(px.astype(np.int64), prepend=np.int64(0))))) * 8]
        fixed += (33 + 128 + 2 + 9 * sum(1 for i in range(256) if ck.last_px[i]) + 8) * 8
        snaps.append((ref, sh, px)); L.ordc_ck_free(ct.addressof(ck))
    tot_live = sum(len(r) for r, _, _ in snaps)
    res = dict(n=n, live_total=tot_live, bits_per_live=dict(ref=parts[0] / tot_live, shares=parts[1] / tot_live, price=parts[2] / tot_live), fixed_bits_per_ck=fixed / len(snaps), lags={})
    print(f"{loc}: per live order ref {parts[0]/tot_live:.1f}, shares {parts[1]/tot_live:.1f}, price {parts[2]/tot_live:.1f} bits; fixed part {fixed/len(snaps)/8:.0f} B per checkpoint")
    for lag in [1, 2, 4, 8, 16, 32, 64]:
        if lag >= len(snaps): break
        surv = []; dbits = []; fbits = []
        for j in range(lag, len(snaps), lag):
            a, b = snaps[j - lag], snaps[j]
            keep = np.isin(b[0], a[0]); old_in_new = np.isin(a[0], b[0])
            new = b[0][~keep]; nsh = b[1][~keep]; npx = b[2][~keep]
            # delta checkpoint: survivors of the previous full one as a bitmap over it (plus changed sizes), new orders coded in full
            ash = dict(zip(a[0].tolist(), a[1].tolist())); changed = sum(1 for r, s_ in zip(b[0][keep].tolist(), b[1][keep].tolist()) if ash[r] != s_)
            d = len(a[0]) + changed * (np.ceil(np.log2(max(2, keep.sum()))) + 16) + (len(enc(zz(np.diff(new.astype(np.int64), prepend=np.int64(0))))) + len(enc(nsh.astype(np.uint64))) + len(enc(zz(np.diff(npx.astype(np.int64), prepend=np.int64(0)))))) * 8
            full = (len(enc(zz(np.diff(b[0].astype(np.int64), prepend=np.int64(0))))) + len(enc(b[1].astype(np.uint64))) + len(enc(zz(np.diff(b[2].astype(np.int64), prepend=np.int64(0)))))) * 8
            surv.append(keep.mean()); dbits.append(d); fbits.append(full)
        res['lags'][lag * K0] = dict(survive=float(np.mean(surv)), delta_over_full=float(np.sum(dbits) / np.sum(fbits)))
        print(f"  checkpoints 2^{14 + int(np.log2(lag))} apart: {np.mean(surv)*100:.1f}% of live orders survive; delta checkpoint = {np.sum(dbits)/np.sum(fbits)*100:.0f}% of a full one")
    out[loc] = res
json.dump(out, open('/home/claude/bench/results/r80_ck_contents.json', 'w'), indent=1, default=float)
