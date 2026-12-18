"""sizes of every design on one hour; every design is decoded back and compared with the whole snapshots"""
import sys, os, io, json; os.environ['OBF_THREADS'] = '1'
sys.path.insert(0, '/home/claude/bench/proto/r84a')
from snap import *
import obf, pyarrow as pa, pyarrow.parquet as pq

def r82_table(snaps, diff):
    """bench/proto/r82/agg.py table(): flat columns; diff drops snapshots with no change"""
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

def parquet(c):
    tab = pa.table({k: pa.array(np.ascontiguousarray(v)) for k, v in c.items()})
    s = io.BytesIO(); pq.write_table(tab, s, compression='zstd', compression_level=3); return s.tell()

d = sys.argv[1]; full = sample_full(d); res = {}
for every in (1, 5):
    for depth in (10, 50, 0):
        if d.startswith('by') and depth == 0: continue      # Bybit's feed is 50 deep: full depth = top 50
        sn = view(full, every, depth); key = f"every {every} s, {'top %d' % depth if depth else 'full depth'}"
        gp, gq = units(sn); ts = [x[0] for x in sn]; ex = [x[1] for x in sn]; bid = block_id(ts); truth = [x[2] for x in sn]
        r = dict(gp=gp, gq=gq, snapshots=len(sn), levels=int(sum(len(S[0][0]) + len(S[1][0]) for S in truth)))
        cw = r82_table(sn, False); r['parquet_whole'] = parquet(cw); r['obf_whole_frames'] = len(obf.write(cw, layout='levels'))
        cc = r82_table(sn, True); r['obf_changes_frames_r82'] = len(obf.write(cc, layout='levels')); r['parquet_changes_r82'] = parquet(cc)
        blocks = {}
        for mode in ('whole', 'plain', 'shift', 'shiftmem'):
            msgs, side = encode(sn, mode); T, EXu, nb, na, P, q = flat_msgs(sn, msgs, gp, gq); st = {}
            buf = obf6.write(T, EXu, nb, na, P, q, stats=st); rr = check_codec(buf, T, EXu, nb, na, P, q)
            back = decode(ts, ex, regroup(rr, gp, gq), side, mode); assert same(back, truth), (key, mode)
            sb = side_bytes(side, bid) if side is not None else {}
            sec = (20 + sum(sb.values())) if sb else 0
            r[mode] = len(buf) + sec; r[mode + '_rows'] = int(len(P)); r[mode + '_side'] = sec
            r[mode + '_stats'] = {k: v for k, v in st.items() if v > 64}
            blocks[mode] = [b + sb.get(i, 0) for i, b in enumerate(block_sizes(buf))]
            hdr = len(buf) - sum(block_sizes(buf))
            if mode != 'whole':      # design (b): per block whichever is smaller, one flag byte per block
                r['choose_' + mode] = hdr + sum(min(a, b) for a, b in zip(blocks['whole'], blocks[mode])) + len(blocks[mode]) + (20 if sb else 0)
                r['choose_' + mode + '_whole_blocks'] = int(sum(a <= b for a, b in zip(blocks['whole'], blocks[mode])))
            for sl in (True, False):  # size coding: force 'change at this price' on or off
                buf2 = obf6.write(T, EXu, nb, na, P, q, slot=sl); r[f'{mode}_slot{sl}'] = len(buf2) + sec
                blocks[f'{mode}_slot{sl}'] = [b + sb.get(i, 0) for i, b in enumerate(block_sizes(buf2))]
        r['blocks'] = len(blocks['whole'])
        for name, keys in (('best_default', ['whole', 'plain', 'shift', 'shiftmem']), ('best_all', list(blocks))):
            mins = [min(blocks[k][i] for k in keys) for i in range(r['blocks'])]
            r[name] = hdr + sum(mins) + r['blocks'] + 20; r[name + '_kinds'] = [min(keys, key=lambda k: blocks[k][i]) for i in range(r['blocks'])]
        res[key] = r; print(d, key, {k: v for k, v in r.items() if not k.endswith('_stats')}, flush=True)
json.dump(res, open(f'/home/claude/bench/proto/r84a/{d}.json', 'w'), indent=1)
