"""Dump the book-walk decision sequence of one hour with per-block static (two-pass) 16-bit probabilities, for the C
speed benchmark of binary rANS vs hazard-walk rANS. Also reports the 'position-only' (no per-level features) static cost."""
import sys, os, numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from staticgap import run, static_binary
name=sys.argv[1]; R=run(name); LG=R['LG']; n=R['n']
typ,a,b,bit,bk=LG.T
key=((bk*4+typ)<<32)|a; u,inv=np.unique(key,return_inverse=True); c1=np.bincount(inv,weights=bit); ct=np.bincount(inv)
p=(c1+0.5)/(ct+1.0); p16=np.clip(np.rint(p*65536),1,65535).astype(np.uint32)[inv]
# position-only contexts: coarse ctx b for walk decisions (drops level age, size, gap size, spread)
walk=LG[typ<3]; iw,sw=static_binary(walk); wc=walk.copy(); wc[:,1]=wc[:,2]; iwc,swc=static_binary(wc)
print(name,'walk static per-level-features %.3f  position-only %.3f b/row (practical); ideal %.3f vs %.3f'%(sw/n,swc/n,iw/n,iwc/n))
np.savez(f'/tmp/dec_{name}.npz',typ=typ.astype(np.uint8),bit=bit.astype(np.uint8),p16=p16)
print('decisions',len(typ),'rows',n)
d=np.load(f'/tmp/dec_{name}.npz'); 
with open(f'/tmp/dec_{name}.bin','wb') as f:
    f.write(np.uint64(len(d['typ'])).tobytes()); f.write(d['typ'].tobytes()); f.write(d['bit'].tobytes()); f.write(d['p16'].astype(np.uint32).tobytes())
