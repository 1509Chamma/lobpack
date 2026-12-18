"""Round 88: one timing sample in a fresh process, one thread: best of 3 lobpack.write (levels layout, read-back check
included) and best of 5 lobpack.read of the file that version wrote (prep.py). Usage: paired.py LOBPACK_DIR TAG HOUR"""
import sys, os, time, json
os.environ['LOBPACK_THREADS'] = '1'; sys.path.insert(0, sys.argv[1])
import numpy as np, lobpack
assert lobpack.__file__.startswith(sys.argv[1])
n = sys.argv[3]; z = np.load(f'/tmp/r88/{n}.npz')
c = dict(ts_recv=z['ts_recv'], ts_exch=z['ts_exch'], msg=z['msg'], side=z['side'], price=z['P'], size=z['q'])
c = {k: np.ascontiguousarray(v) for k, v in c.items()}
b = open(f'/tmp/r88/files/{sys.argv[2]}_{n}.lobpack', 'rb').read()
lobpack.write(c, layout='levels'); lobpack.read(b)      # warm
w = []; r = []
for _ in range(3): t0 = time.perf_counter(); lobpack.write(c, layout='levels'); w.append(time.perf_counter() - t0)
for _ in range(5): t0 = time.perf_counter(); lobpack.read(b); r.append(time.perf_counter() - t0)
print(json.dumps(dict(write=min(w), read=min(r), rows=len(c['price']))))
