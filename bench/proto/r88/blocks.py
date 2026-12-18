"""Round 88: per block of the eight development hours, the full and 10%-prefix encoded sizes of plain / undo x refs off / on
(step=None, as the writer). Sizes only. Usage: blocks.py LOBPACK_DIR OUT.json"""
import sys, os, json
os.environ['LOBPACK_THREADS'] = '1'; sys.path.insert(0, sys.argv[1])
import numpy as np
from lobpack import obf6
HOURS = ['cb_ETH_09', 'cb_ETH_21', 'cb_BTC_09', 'cb_BTC_21', 'by_BTC_09', 'by_BTC_21', 'by_ETH_10', 'by_ETH_21']
KR = [(False, False), ('undo', False), (False, True), ('undo', True)]; NM = ['plain', 'undo', 'plain+refs', 'undo+refs']
res = {}
for n in HOURS:
    z = np.load(f'/tmp/r88/{n}.npz'); T, ex, nb, na, P, q = z['T'], z['EX'] // 1000, z['nb'], z['na'], z['P'], z['q']
    J = np.r_[0, np.cumsum(nb + na)]; c = (T - T[0]) // (600 * 10**9); cut = np.r_[0, np.flatnonzero(np.diff(c)) + 1, len(T)]
    today = len(obf6.write(T, ex, nb, na, P, q)); full = {k: [] for k in NM}; pre = {k: [] for k in NM}; msgs = []
    for i in range(len(cut) - 1):
        a, b = cut[i], cut[i + 1]; e = a + (b - a) // 10; msgs.append(int(b - a))
        for (sl, rf), k in zip(KR, NM):
            full[k].append(len(obf6.encode_block(T[a:b], ex[a:b], nb[a:b], na[a:b], P[J[a]:J[b]], q[J[a]:J[b]], 19, None, rf, sl, None)[0]))
            pre[k].append(len(obf6.encode_block(T[a:e], ex[a:e], nb[a:e], na[a:e], P[J[a]:J[e]], q[J[a]:J[e]], 19, None, rf, sl, None)[0]))
    res[n] = dict(today=today, blocks=len(cut) - 1, hdr=16 + 32 * (len(cut) - 1), msgs=msgs, rows=int(len(P)), full=full, prefix=pre)
    print(n, today, {k: sum(v) for k, v in full.items()}, flush=True)
json.dump(res, open(sys.argv[2], 'w'), indent=1)
