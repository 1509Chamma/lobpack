"""(1) a file mixing whole blocks and change blocks decodes exactly; (2) joint coding of the side info k, n"""
import sys; sys.path.insert(0, '/home/claude/bench/proto/r84a')
from snap import *
for d, every, depth in (('cb_ETH_09', 1, 50), ('cb_ETH_09', 1, 10), ('by_BTC_09', 1, 50)):
    sn = view(sample_full(d), every, depth); ts = np.array([x[0] for x in sn]); ex = [x[1] for x in sn]; bid = block_id(ts); truth = [x[2] for x in sn]
    enc = {m: encode(sn, m) for m in ('whole', 'plain', 'shiftmem')}
    pick = {b: ('whole', 'plain', 'shiftmem')[int(b) % 3] for b in np.unique(bid)}      # alternate kinds block by block
    gp, gq = units(sn); back = []
    for b, m in pick.items():
        idx = np.flatnonzero(bid == b); msgs, side = enc[m]; sub = [sn[i] for i in idx]
        T, EXu, nb, na, P, q = flat_msgs(sub, [msgs[i] for i in idx], gp, gq); buf = obf6.write(T, EXu, nb, na, P, q)
        rr = check_codec(buf, T, EXu, nb, na, P, q); back += decode(ts[idx], [ex[i] for i in idx], regroup(rr, gp, gq), None if side is None else side[idx], m)
    print(d, every, depth, 'mixed whole/plain/shiftmem blocks decode exactly:', same(back, truth))
    side = enc['shiftmem'][1]; sd = side.copy(); sd[:, 1] = np.diff(sd[:, 1], prepend=0); sd[:, 3] = np.diff(sd[:, 3], prepend=0)
    tup = [tuple(x) for x in sd.tolist()]; v, c = np.unique(np.array(tup), axis=0, return_counts=True); p = c / c.sum()
    print('   side info: per-column Huffman (measured)', sum(side_bytes(side, bid).values()), 'bytes; joint tuple entropy', round(float(-(c * np.log2(p)).sum()) / 8), 'bytes +', len(v), 'distinct tuples;',
          'share with k=0 on both sides', round(float(((side[:, 0] == 0) & (side[:, 2] == 0)).mean()), 3), 'n unchanged', round(float(((sd[:, 1] == 0) & (sd[:, 3] == 0)).mean()), 3))
