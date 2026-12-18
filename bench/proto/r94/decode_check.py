"""Decoder-side check of the book model's code: rebuild every row's price from (kind, k levels skipped, offset, removed)
using only a book replayed from already-decoded rows (reset per block), and compare with the data."""
import sys, numpy as np
from numba import njit
sys.path.insert(0,'.')
from book import run_book, nxt, setb
@njit(cache=True)
def dec(msg,side,first,kind,kk,off,rem,blk,U0,U1,AV0,AV1,Aval,idx):
    n=len(msg); out=np.zeros(n,np.int64); W0=np.zeros((U0+63)//64+1,np.uint64); S0=np.zeros((U0+63)//4096+2,np.uint64)
    W1=np.zeros((U1+63)//64+1,np.uint64); S1=np.zeros((U1+63)//4096+2,np.uint64); F=np.zeros(2,np.int64); cb=-1; prevA=0; previ=0; bad=0; ref=0; cur=0; a=0
    for i in range(n):
        if blk[i]!=cb: cb=blk[i]; W0[:]=0;S0[:]=0;W1[:]=0;S1[:]=0;F[:]=0
        s=side[i]
        if s==0: W=W0;S=S0;AV=AV0
        else: W=W1;S=S1;AV=AV1
        nw=len(W); fr=first[i]; k=kind[i]
        if fr:
            best=nxt(W,S,0,nw)
            if k==0: a=-1  # empty book: coded as zigzag from F, value not kept in features -> take from data below
            elif k==1: a=AV[best]-off[i]-1
            else: ref=AV[best]; cur=best
        else: ref=prevA+1; cur=previ+1
        if k>=2:
            for st in range(kk[i]):
                e=nxt(W,S,cur,nw); ref=AV[e]+1; cur=e+1
            if k==2: a=AV[nxt(W,S,cur,nw)]
            else: a=ref+off[i]
        out[i]=a
        if k==0: a=Aval[i]
        if a!=Aval[i]: bad+=1
        setb(W,S,idx[i],rem[i]==0)   # a real decoder inserts a into a sorted map; the data's index is only the storage slot
        prevA=a; previ=idx[i]
    return out,bad

import json
for name in sys.argv[1:]:
    d=np.load(f'cache/{name}.npz'); nb,na,P,q,T=d['nb'].astype(np.int64),d['na'].astype(np.int64),d['P'],d['q'],d['T']
    M=len(T); n=len(P); mblk=((T-T[0])//(600*10**9)).astype(np.int64)
    J0=np.r_[0,np.cumsum(nb+na)][:-1]; msg=np.repeat(np.arange(M),nb+na); pos=np.arange(n)-J0[msg]
    side=(pos>=nb[msg]).astype(np.int64); first=(((pos==0)&(nb[msg]>0))|(pos==nb[msg])).astype(np.int64); blk=mblk[msg]
    Aval=np.where(side==0,-P,P).astype(np.int64); idx=np.zeros(n,np.int64); U=[]; AVs=[]
    for s_ in (0,1):
        k=side==s_; u,inv=np.unique(Aval[k],return_inverse=True); idx[k]=inv; U.append(len(u)); AVs.append(u.astype(np.int64))
    cost,kind,kk,off,gh=run_book(msg,side,first,Aval,idx,q,blk,U[0],U[1],1,4.0,4096)
    out,bad=dec(msg,side,first,kind,kk,off,(q==0).astype(np.int64),blk,U[0],U[1],AVs[0],AVs[1],Aval,idx)
    print(name,'rows',n,'mismatched prices',bad,'empty-book rows (value taken from data)',int((kind==0).sum()),flush=True)
