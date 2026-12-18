import sys, os, tracemalloc, numpy as np
os.environ['OBF_THREADS'] = '1'; sys.path.insert(0, '/home/claude')
import obf, obf.frames as F
z = np.load('/home/claude/bench/data/wm/%s.npz' % sys.argv[1]); c = {k: np.ascontiguousarray(z[k]) for k in z.files}
tracemalloc.start(8)
obf.write(c, layout='levels')
cur, peak = tracemalloc.get_traced_memory(); print(f"python/numpy-traced peak {peak/2**20:.0f} MB")
