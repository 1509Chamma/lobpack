"""Round 81: where the price-level write's peak memory goes. Fresh process per variant; peak = maxrss after - maxrss after loading input."""
import sys, os, resource, numpy as np
os.environ['OBF_THREADS'] = sys.argv[3] if len(sys.argv) > 3 else '1'
sys.path.insert(0, '/home/claude')
import obf, obf.frames as F
rss = lambda: resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
z = np.load('/home/claude/bench/data/wm/%s.npz' % sys.argv[1]); c = {k: np.ascontiguousarray(z[k]) for k in z.files}
v = sys.argv[2]
if v == 'noreadback':
    real = F.read; F.read = lambda out, columns=None: {k: np.asarray(c[k]) for k in c}
base = rss()
if v == 'readonly':
    b = obf.write(c, layout='levels'); base = rss(); F.read(b)
else:
    obf.write(c, layout='levels')
print(f"{sys.argv[1]} {v}: {rss() - base:.0f} MB")
