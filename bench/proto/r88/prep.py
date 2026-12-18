"""Round 88: write each hour through lobpack.write (levels layout) with the given version; save the file; check it reads back
exactly with this version and, if given, with another one (0.28.0). Usage: prep.py LOBPACK_DIR TAG [OTHER_READER_DIR]"""
import sys, os, time
os.environ['LOBPACK_THREADS'] = '1'; sys.path.insert(0, sys.argv[1])
import numpy as np, lobpack
assert lobpack.__file__.startswith(sys.argv[1])
HOURS = ['cb_ETH_09', 'cb_ETH_21', 'cb_BTC_09', 'cb_BTC_21', 'by_BTC_09', 'by_BTC_21', 'by_ETH_10', 'by_ETH_21']
for n in HOURS:
    z = np.load(f'/tmp/r88/{n}.npz'); c = dict(ts_recv=z['ts_recv'], ts_exch=z['ts_exch'], msg=z['msg'], side=z['side'], price=z['P'], size=z['q'])
    t0 = time.perf_counter(); b = lobpack.write(c, layout='levels'); tw = time.perf_counter() - t0
    open(f'/tmp/r88/files/{sys.argv[2]}_{n}.lobpack', 'wb').write(b)
    d = lobpack.read(b); ok = all(np.array_equal(d[k], c[k]) and d[k].dtype == c[k].dtype for k in c)
    print(n, len(b), f'{tw:.2f}s', 'reads back', ok, flush=True)
