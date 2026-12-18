"""Book-aware sequential model of which level each row changes (price + removed flag), and a plain adaptive model of
lobpack's own price symbols. Coordinates: A = price for asks, -price for bids, so 'away from the best' is increasing A."""
import numpy as np
from numba import njit
from models import binc, ilog2

@njit(cache=True)
def nxt(W,S,i,nw):
    """smallest set index >= i in two-level bitset (W words, S summary of non-zero words), -1 if none"""
    if i<0: i=0
    w=i>>6
    if w>=nw: return -1
    x=W[w]&(~np.uint64(0)<<np.uint64(i&63))
    if x: return (w<<6)+tz(x)
    w+=1
    while w<nw:
        sw=w>>6; y=S[sw]&(~np.uint64(0)<<np.uint64(w&63))
        if y:
            w2=(sw<<6)+tz(y); return (w2<<6)+tz(W[w2])
        w=(sw+1)<<6
    return -1
@njit(cache=True)
def tz(x):
    n=0
    while (x&np.uint64(1))==0: x>>=np.uint64(1); n+=1
    return n
@njit(cache=True)
def setb(W,S,i,v):
    w=i>>6
    if v: W[w]|=np.uint64(1)<<np.uint64(i&63); S[w>>6]|=np.uint64(1)<<np.uint64(w&63)
    else:
        W[w]&=~(np.uint64(1)<<np.uint64(i&63))
        if W[w]==0: S[w>>6]&=~(np.uint64(1)<<np.uint64(w&63))

@njit(cache=True)
def bcost(A,T,B2,T2,a,b,bit,beta,lim):
    p2=(B2[b]+0.4)/(T2[b]+0.8); p=(A[a]+beta*p2)/(T[a]+beta); c=-np.log2(p if bit else 1.0-p)
    A[a]+=bit; T[a]+=1; B2[b]+=bit; T2[b]+=1
    if T[a]>=lim: A[a]*=0.5; T[a]*=0.5
    if T2[b]>=4*lim: B2[b]*=0.5; T2[b]*=0.5
    return c
@njit(cache=True)
def bL(A,T,B2,T2,a,b,bit,beta,lim,LG,cnt,typ,blkid):
    j=cnt[0]; LG[j,0]=typ; LG[j,1]=a; LG[j,2]=b; LG[j,3]=bit; LG[j,4]=blkid; cnt[0]=j+1
    return bcost(A,T,B2,T2,a,b,bit,beta,lim)
@njit(cache=True)
def sL(N,T,N2,T2,a,b,v,beta1,beta2,lim,LS,cs,typ,blkid):
    s_,r_,x_=binc(v); j=cs[0]; LS[j,0]=typ; LS[j,1]=a; LS[j,2]=b; LS[j,3]=s_; LS[j,4]=r_; LS[j,5]=blkid; cs[0]=j+1
    return scost(N,T,N2,T2,a,b,v,beta1,beta2,lim)
@njit(cache=True)
def scost(N,T,N2,T2,a,b,v,beta1,beta2,lim):
    """value v>=0 by its lobpack bin (adaptive) + raw bits"""
    s,r,x=binc(v); K=N.shape[1]
    if s>=K: s=K-1
    p2=(N2[b,s]+beta2/K)/(T2[b]+beta2); p=(N[a,s]+beta1*p2)/(T[a]+beta1); c=-np.log2(p)+r
    N[a,s]+=1; T[a]+=1; N2[b,s]+=1; T2[b]+=1
    if T[a]>=lim:
        for j in range(K): N[a,j]*=0.5
        T[a]*=0.5
    if T2[b]>=4*lim:
        for j in range(K): N2[b,j]*=0.5
        T2[b]*=0.5
    return c

@njit(cache=True)
def run_book(msg,side,first,Aval,idx,q,blk,U0,U1,reset_book,beta,lim,LG,cnt,LS,cs,RS):
    """returns per-row cost [walk decisions, offsets, removed flag] and features for the static estimate:
    kind (0 empty,1 improve,2 existing,3 new in gap,4 beyond last), k levels skipped, offset value (or -1), ghost flag"""
    n=len(msg); cost=np.zeros((n,3)); kind=np.zeros(n,np.int64); kk=np.zeros(n,np.int64); off=np.full(n,-1,np.int64)
    W0=np.zeros((U0+63)//64+1,np.uint64); S0=np.zeros((U0+63)//4096+2,np.uint64); W1=np.zeros((U1+63)//64+1,np.uint64); S1=np.zeros((U1+63)//4096+2,np.uint64)
    sz0=np.zeros(U0,np.int64); sz1=np.zeros(U1,np.int64); la0=np.zeros(U0,np.int64); la1=np.zeros(U1,np.int64)
    AV0=np.zeros(U0,np.int64); AV1=np.zeros(U1,np.int64)
    for i in range(n):
        if side[i]==0: AV0[idx[i]]=Aval[i]
        else: AV1[idx[i]]=Aval[i]
    # adaptive tables
    I_A=np.zeros(64); I_T=np.zeros(64); I_B=np.zeros(4); I_U=np.zeros(4)
    N_A=np.zeros(2*4*16*16); N_T=np.zeros(2*4*16*16); N_B=np.zeros(64); N_U=np.zeros(64)
    H_A=np.zeros(2*4*16*16*16); H_T=np.zeros(2*4*16*16*16); H_B=np.zeros(2*4*16); H_U=np.zeros(2*4*16)
    R_A=np.zeros(16*16*16+8); R_T=np.zeros(16*16*16+8); R_B=np.zeros(32); R_U=np.zeros(32)
    K=160
    O_N=np.zeros((64,K)); O_T=np.zeros(64); O_N2=np.zeros((4,K)); O_T2=np.zeros(4)
    F=np.zeros(2,np.int64); cb=-1; ghosts=0
    prevA=0; prevx=0; prank=0; rank=0; ref=0; cur=0; skip=False
    i=0
    while i<n:
        if blk[i]!=cb:
            cb=blk[i]
            I_A[:]=0;I_T[:]=0;I_B[:]=0;I_U[:]=0;N_A[:]=0;N_T[:]=0;N_B[:]=0;N_U[:]=0;H_A[:]=0;H_T[:]=0;H_B[:]=0;H_U[:]=0
            R_A[:]=0;R_T[:]=0;R_B[:]=0;R_U[:]=0;O_N[:]=0;O_T[:]=0;O_N2[:]=0;O_T2[:]=0;F[:]=0
            if reset_book:
                W0[:]=0;S0[:]=0;W1[:]=0;S1[:]=0
        s=side[i]
        if s==0: W=W0;S=S0;SZ=sz0;LA=la0;AV=AV0;nw=len(W0)
        else: W=W1;S=S1;SZ=sz1;LA=la1;AV=AV1;nw=len(W1)
        m=msg[i]; x=idx[i]; ax=Aval[i]; rem=1 if q[i]==0 else 0; fr=first[i]
        if fr:
            best=nxt(W,S,0,nw)
            if best<0:
                kind[i]=0; v=ax-F[s]; z=(v<<1)^(v>>63)
                cost[i,1]=sL(O_N,O_T,O_N2,O_T2,62,3,z,1.0,1.0,lim,LS,cs,0,cb)
                cost[i,2]=bL(R_A,R_T,R_B,R_U,16*16*16+1,17,rem,beta,lim,LG,cnt,3,cb)
                rank=0; ref=0; cur=0; skip=True
            else:
                b0=nxt(W0,S0,0,len(W0)); b1=nxt(W1,S1,0,len(W1))
                if b0>=0 and b1>=0:
                    spr=AV1[b1]+AV0[b0]; sb=min(ilog2(spr)+1,12) if spr>0 else 0
                else: sb=13
                RS[i,1]=sb
                imp=1 if ax<AV[best] else 0
                cost[i,0]+=bL(I_A,I_T,I_B,I_U,s*16+sb,s,imp,beta,lim,LG,cnt,0,cb)
                if imp:
                    kind[i]=1; d=AV[best]-ax-1; off[i]=d
                    cost[i,1]=sL(O_N,O_T,O_N2,O_T2,48+min(sb,13),2,d,1.0,1.0,lim,LS,cs,0,cb)
                    cost[i,2]=bL(R_A,R_T,R_B,R_U,16*16*16+2,18,rem,beta,lim,LG,cnt,3,cb)
                    rank=0; skip=True
                else:
                    ref=AV[best]; cur=best; rank=0; skip=False
            F[s]=ax
        else:
            ref=prevA+1; cur=prevx+1; rank=prank; skip=False
        if not skip:
            RS[i,0]=rank
            steps=0
            while True:
                e=nxt(W,S,cur,nw)
                if e<0:
                    kind[i]=4; kk[i]=steps; o=ax-ref; off[i]=o
                    cost[i,1]+=sL(O_N,O_T,O_N2,O_T2,40+fr,1,o,1.0,1.0,lim,LS,cs,0,cb)
                    cost[i,2]+=bL(R_A,R_T,R_B,R_U,16*16*16+3+fr,19,rem,beta,lim,LG,cnt,3,cb)
                    if rem: ghosts+=1
                    break
                G=AV[e]-ref; st=min(steps,3); rk=min(rank,15)
                if G>0:
                    nw_=1 if ax<AV[e] else 0; gb=min(ilog2(G),15)
                    cost[i,0]+=bL(N_A,N_T,N_B,N_U,((fr*4+st)*16+rk)*16+gb,fr*16+rk,nw_,beta,lim,LG,cnt,1,cb)
                    if nw_:
                        kind[i]=3; kk[i]=steps; o=ax-ref; off[i]=o
                        cost[i,1]+=sL(O_N,O_T,O_N2,O_T2,fr*20+min(ilog2(G),19),fr,o,1.0,1.0,lim,LS,cs,0,cb)
                        cost[i,2]+=bL(R_A,R_T,R_B,R_U,16*16*16+5+fr,20+fr,rem,beta,lim,LG,cnt,3,cb)
                        if rem: ghosts+=1
                        break
                ag=min(ilog2(m-LA[e]+1),15); zb=min(ilog2(SZ[e]+1)//2,15)
                hit=1 if e==x else 0
                cost[i,0]+=bL(H_A,H_T,H_B,H_U,(((fr*4+st)*16+rk)*16+ag)*16+zb,(fr*4+st)*16+rk,hit,beta,lim,LG,cnt,2,cb)
                if hit:
                    kind[i]=2; kk[i]=steps
                    cost[i,2]+=bL(R_A,R_T,R_B,R_U,(rk*16+ag)*16+zb,rk,rem,beta,lim,LG,cnt,3,cb)
                    break
                ref=AV[e]+1; cur=e+1; rank+=1; steps+=1
        # apply the row
        if rem: setb(W,S,x,False)
        else:
            setb(W,S,x,True); SZ[x]=q[i]; LA[x]=m; rank+=1
        prevA=ax; prevx=x; prank=rank
        i+=1
    return cost,kind,kk,off,ghosts

@njit(cache=True)
def lp_symbols(side,first,P,q,blk):
    """lobpack's price symbol per row (section 6, refs off): bin*2+removed, raw bit count, and the bin."""
    n=len(P); sym=np.empty(n,np.int64); raw=np.empty(n,np.int64); F=np.zeros(2,np.int64); cb=-1
    for i in range(n):
        if blk[i]!=cb: cb=blk[i]; F[:]=0
        if first[i]:
            c=P[i]-F[side[i]]; v=(c<<1)^(c>>63); F[side[i]]=P[i]
        else: v=abs(P[i]-P[i-1])-1
        b,r,x=binc(v); sym[i]=b*2+(1 if q[i]==0 else 0); raw[i]=r
    return sym,raw
