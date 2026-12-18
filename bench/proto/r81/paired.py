import sys, os, time, numpy as np
os.environ['OBF_THREADS']='1'; sys.path.insert(0, sys.argv[1])
import obf
z=np.load('/home/claude/bench/data/wm/%s.npz'%sys.argv[2]); c={k:np.ascontiguousarray(z[k]) for k in z.files}
obf.write(c,layout='levels'); ts=[]
for _ in range(3): t0=time.perf_counter(); obf.write(c,layout='levels'); ts.append(time.perf_counter()-t0)
print(min(ts))
