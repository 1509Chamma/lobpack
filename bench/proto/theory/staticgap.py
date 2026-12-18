"""Direction 1, first check: how much of the adaptive book-walk price gain (r94/r95) survives with STATIC per-block tables
(two-pass), with day-level trained tables, and with an O(1)-decode multi-symbol rank code. Dev data only (r94 cache)."""
import sys, os, json, numpy as np
from numba import njit
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from book_log import run_book
from models import bin_arrays
C='/home/claude/bench/proto/r94/cache'

def prep(name):
    d=np.load(f'{C}/{name}.npz'); T,nb,na,P,q=d['T'],d['nb'].astype(np.int64),d['na'].astype(np.int64),d['P'],d['q']
    mblk=((T-T[0])//(600*10**9)).astype(np.int64); nbk=int(os.environ.get('NBLK','99'))
    keep=mblk<nbk; Mk=int(keep.sum()); nr=int((nb+na)[:Mk].sum()); T,nb,na,P,q,mblk=T[:Mk],nb[:Mk],na[:Mk],P[:nr],q[:nr],mblk[:Mk]
    M=len(T); n=len(P)
    J0=np.r_[0,np.cumsum(nb+na)][:-1]; msg=np.repeat(np.arange(M),nb+na); pos=np.arange(n)-J0[msg]
    side=(pos>=nb[msg]).astype(np.int64); first=((pos==0)&(nb[msg]>0))|(pos==nb[msg]); first=(first&((nb+na)[msg]>pos)).astype(np.int64)
    blk=mblk[msg]; Aval=np.where(side==0,-P,P).astype(np.int64); idx=np.zeros(n,np.int64); U=[]
    for s in (0,1):
        k=side==s; u,inv=np.unique(Aval[k],return_inverse=True); idx[k]=inv; U.append(len(u))
    return msg,side,first,Aval,idx,q,blk,U,n

def run(name):
    msg,side,first,Aval,idx,q,blk,U,n=prep(name)
    LG=np.zeros((int(os.environ.get('DPR','60'))*n,5),np.int64); cnt=np.zeros(1,np.int64); LS=np.zeros((2*n,6),np.int64); cs=np.zeros(1,np.int64); RS=np.zeros((n,2),np.int64)
    cost,kind,kk,off,gh=run_book(msg,side,first,Aval,idx,q,blk,U[0],U[1],1,4.0,4096,LG,cnt,LS,cs,RS)
    return dict(cost=cost,kind=kind,kk=kk,off=off,LG=LG[:cnt[0]].copy(),LS=LS[:cs[0]].copy(),RS=RS,first=first,side=side,q=q,blk=blk,n=n)

def H(counts):
    c=counts[counts>0]; s=c.sum(); return float(-(c*np.log2(c/s)).sum())

def qcost(c1,c0,levels=64):
    """cost of c1 ones and c0 zeros coded with the probability quantized to one of `levels` logit-spaced values (stored in log2(levels) bits)"""
    n=c1+c0; p=(c1+0.5)/(n+1.0); L=np.log(p/(1-p)); grid=np.linspace(-9,9,levels); g=grid[np.clip(np.rint((L+9)/18*(levels-1)).astype(int),0,levels-1)]
    pq=1/(1+np.exp(-g)); return -(c1*np.log2(pq)+c0*np.log2(1-pq))

def static_binary(LG, entry_bits=6, prune=True):
    """per block, per (type, fine ctx): two-pass static probability. With prune, per (block,type,coarse ctx) choose the fine split
    or one shared probability, whichever is cheaper incl. entry bits. Returns (ideal in-sample entropy, practical quantized cost)."""
    typ,a,b,bit,bk=LG.T
    key=((bk*4+typ)<<32)|a; u,inv=np.unique(key,return_inverse=True); c1=np.bincount(inv,weights=bit); ct=np.bincount(inv)
    c0=ct-c1; p=np.where(ct>0,c1/np.maximum(ct,1),0.5)
    with np.errstate(divide='ignore',invalid='ignore'):
        ideal=float(-(np.where(c1>0,c1*np.log2(p),0)+np.where(c0>0,c0*np.log2(1-p),0)).sum())
    fine=qcost(c1,c0)+entry_bits
    if not prune: return ideal, float(fine.sum())
    # coarse group of each fine key
    gb=np.zeros(len(u),np.int64); first_i=np.zeros(len(u),np.int64); first_i[inv]=np.arange(len(inv))
    gkey=((bk*4+typ)<<32)|b; gb=gkey[first_i]; gu,ginv=np.unique(gb,return_inverse=True)
    fsum=np.bincount(ginv,weights=fine); g1=np.bincount(ginv,weights=c1); gt=np.bincount(ginv,weights=ct)
    coarse=qcost(g1,gt-g1)+entry_bits
    return ideal, float(np.minimum(fsum,coarse).sum())

def trained_binary(LGtr, LGte, prior=0.5):
    """fixed tables learned on another hour (fine ctx with back-off to coarse), applied with no per-block cost"""
    def tab(LG,kf):
        typ,a,b,bit,bk=LG.T; key=(typ<<32)|(a if kf else b); u,inv=np.unique(key,return_inverse=True)
        return dict(zip(u.tolist(),zip(np.bincount(inv,weights=bit).tolist(),np.bincount(inv).tolist())))
    F=tab(LGtr,1); Cc=tab(LGtr,0); typ,a,b,bit,bk=LGte.T; tot=0.0
    kf=((typ<<32)|a).tolist(); kc=((typ<<32)|b).tolist()
    for x,y,v in zip(kf,kc,bit.tolist()):
        g1,gt=Cc.get(y,(0,0)); pc=(g1+prior)/(gt+2*prior); f1,ft=F.get(x,(0,0)); p=(f1+8*pc)/(ft+8)
        p=min(max(p,1/4096),1-1/4096); tot+=-np.log2(p if v else 1-p)
    return tot

def static_multi(ctx,sym,blk,entry_bits=6):
    key=(blk<<40)|(ctx<<20)|sym; u,c=np.unique(key,return_counts=True); g=u>>20; gu,gi=np.unique(g,return_inverse=True)
    tot=np.bincount(gi,weights=c); return float(-(c*np.log2(c/tot[gi])).sum()+entry_bits*len(u))

if __name__=='__main__':
    out={}
    for pair in sys.argv[1:]:
        tr,te=pair.split(':')
        R_te=run(te); R_tr=run(tr) if tr!=te else R_te
        n=R_te['n']; c=R_te['cost']; LG=R_te['LG']; LS=R_te['LS']
        adapt_walk=c[:,0].sum(); adapt_rem=c[:,2].sum(); adapt_off=c[:,1].sum()
        walk=LG[LG[:,0]<3]; rem=LG[LG[:,0]==3]
        iw,sw=static_binary(walk); ir,sr=static_binary(rem); iw0,sw0=static_binary(walk,prune=False)
        # offsets: static per block per (ctx a) over bins + raw
        offs=static_multi(LS[:,1],LS[:,3],LS[:,5])+LS[:,4].sum()
        tw=trained_binary(R_tr['LG'][R_tr['LG'][:,0]<3],walk) if tr!=te else float('nan')
        trm=trained_binary(R_tr['LG'][R_tr['LG'][:,0]==3],rem) if tr!=te else float('nan')
        # O(1)-decode rank code: symbol (kind, k capped by bin) given start context
        kind,kk,first,side,RS,blk=R_te['kind'],R_te['kk'],R_te['first'],R_te['side'],R_te['RS'],R_te['blk']
        kB,kR=bin_arrays(kk); sym=kind*64+np.minimum(kB,63)
        pk=np.r_[0,kind[:-1]]
        rk0=np.minimum(RS[:,0],15); sb=RS[:,1]
        ctxA=first
        ctxB=first*512+side*256+np.minimum(rk0,15)*16+np.where(first==1,np.minimum(sb,15),pk)
        ms_A=static_multi(ctxA,sym,blk)+kR.sum(); ms_B=static_multi(ctxB,sym,blk)+kR.sum()
        ndec=len(walk)/n
        r=dict(rows=int(n),decisions_per_row=ndec,mean_k=float(kk.mean()),
          adaptive=dict(walk=adapt_walk/n,removed=adapt_rem/n,offsets=adapt_off/n,total=(adapt_walk+adapt_rem+adapt_off)/n),
          static_ideal=dict(walk=iw/n,removed=ir/n),
          static_practical=dict(walk=sw/n,walk_noprune=sw0/n,removed=sr/n,offsets=offs/n,total=(sw+sr+offs)/n),
          trained_other_hour=dict(walk=tw/n,removed=trm/n,total=(tw+trm+offs)/n,trained_on=tr),
          rank_code_O1=dict(k_ctx_first_only=ms_A/n,k_ctx_rich=ms_B/n,total_rich=(ms_B+sr+offs)/n))
        out[te]=r; print(te,json.dumps(r),flush=True)
    json.dump(out,open('staticgap_res.json','w'),indent=1)
