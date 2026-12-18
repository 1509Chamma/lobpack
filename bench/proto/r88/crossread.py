"""Round 88: read files written by one version with another (here: the new writer's files with the 0.28.0 reader).
Usage: crossread.py READER_DIR TAG"""
import sys, os
os.environ['LOBPACK_THREADS'] = '1'; sys.path.insert(0, sys.argv[1])
import numpy as np, lobpack
assert lobpack.__file__.startswith(sys.argv[1]); print('reader', lobpack.__version__, lobpack.__file__)
for n in ['cb_ETH_09', 'cb_ETH_21', 'cb_BTC_09', 'cb_BTC_21', 'by_BTC_09', 'by_BTC_21', 'by_ETH_10', 'by_ETH_21']:
    z = np.load(f'/tmp/r88/{n}.npz'); c = dict(ts_recv=z['ts_recv'], ts_exch=z['ts_exch'], msg=z['msg'], side=z['side'], price=z['P'], size=z['q'])
    b = open(f'/tmp/r88/files/{sys.argv[2]}_{n}.lobpack', 'rb').read(); d = lobpack.read(b)
    e, o, _ = lobpack.obf6._index(b); refs = 0
    for t, ln, r, h in e: refs += (int.from_bytes(b[o + 56:o + 60], 'little') >> 16) & 1; o += ln
    print(n, 'refs blocks', refs, 'of', len(e), 'same values', all(np.array_equal(d[k], c[k]) and d[k].dtype == c[k].dtype for k in c), flush=True)
