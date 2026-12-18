"""How deep must the per-level context walk go? Static cost when decisions at walk depth >= d use only position contexts (which
lets the rest of the walk be one multi-symbol 'levels skipped' decode via select), and the sequential decisions left per row."""
import sys, os, numpy as np
from numba import njit
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from staticgap import run, static_binary
@njit(cache=True)
def depth(typ):
    n=len(typ); dep=np.zeros(n,np.int64); k=0
    for i in range(n):
        dep[i]=k
        if typ[i]==2: k+=1
        if typ[i]==3: k=0
    return dep
name=sys.argv[1]; R=run(name); LG=R['LG']; n=R['n']; dep=depth(LG[:,0])
walk=LG[LG[:,0]<3]; dw=dep[LG[:,0]<3]
_,full=static_binary(walk)
for d in (0,1,2,3,4,6,8,12):
    w=walk.copy(); m=dw>=d; w[m,1]=w[m,2]+(1<<20)   # coarse (position) context beyond depth d
    _,c=static_binary(w)
    seq=np.minimum(R['kk'],d).mean()*2+1  # approx sequential decisions per row before the cut (gap+hit per level, +1)
    print(f'{name} d={d}: walk {c/n:.3f} b/row (full per-level {full/n:.3f}); rows reaching depth d {np.mean(R["kk"]>=d):.1%}; ~sequential decisions/row {seq:.1f}',flush=True)
