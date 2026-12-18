import sys, os, numpy as np
os.environ['OBF_THREADS']='1'
sys.path.insert(0,'/home/claude'); sys.path.insert(0,'/home/claude/bench')
import harness as h
name=sys.argv[1]
kind,t=h.tables(name); m,r=t['messages'],t['rows']
P=np.asarray(r['price'],np.int64); Q=np.asarray(r['size'],np.int64)
gp=int(np.gcd.reduce(P)); gq=int(np.gcd.reduce(Q[Q>0]))
np.savez(f'/home/claude/bench/proto/r91/cache/{name}.npz',T=m['recv_ns'],ex=m['exch_ns'],nb=m['n_bids'],na=m['n_asks'],P=P//gp,q=Q//gq,gp=gp,gq=gq)
print(name,len(m['recv_ns']),'msgs',len(P),'rows','kept',(Q>0).sum(),'gp',gp,'gq',gq,'distinct sizes',len(np.unique(Q)))
