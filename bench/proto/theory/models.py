"""Sequential adaptive estimates for the non-size streams of a price-level file. Every model gives a proper predictive
distribution before seeing the symbol, then updates; all state resets at each 600 s block (lobpack's blocks).
Costs in bits per item; raw bits counted at 1 bit each."""
import numpy as np, numba as nb
from numba import njit
LOG2=np.log2

@njit(cache=True)
def binc(v):
    """lobpack bin code of v>=0: returns (bin, raw bit count, raw value)"""
    u=v+1; b=0; t=u
    while t>1: t>>=1; b+=1
    if b<2: return 4*b+(u-(1<<b)),0,0
    return 4*b+((u>>(b-2))&3), b-2, u&((1<<(b-2))-1)

@njit(cache=True)
def ad3(c1,c2,sym,blk,K,n1,n2,beta1,beta2,lim):
    """multi-symbol adaptive: P(s)=(N1[c1,s]+beta1*P2(s))/(T1+beta1), P2(s)=(N2[c2,s]+beta2/K)/(T2+beta2). Counts halve at lim."""
    n=len(sym); out=np.empty(n); N1=np.zeros((n1,K)); T1=np.zeros(n1); N2=np.zeros((n2,K)); T2=np.zeros(n2); cb=-1
    for i in range(n):
        if blk[i]!=cb:
            cb=blk[i]; N1[:]=0; T1[:]=0; N2[:]=0; T2[:]=0
        a=c1[i]; b=c2[i]; s=sym[i]
        p2=(N2[b,s]+beta2/K)/(T2[b]+beta2); p=(N1[a,s]+beta1*p2)/(T1[a]+beta1)
        out[i]=-np.log2(p)
        N1[a,s]+=1; T1[a]+=1; N2[b,s]+=1; T2[b]+=1
        if T1[a]>=lim:
            for j in range(K): N1[a,j]*=0.5
            T1[a]*=0.5
        if T2[b]>=lim*4:
            for j in range(K): N2[b,j]*=0.5
            T2[b]*=0.5
    return out

@njit(cache=True)
def static_cost(ctx,sym,blk,nctx,K,entry_bits):
    """two-pass per-block table coder estimate: in-sample entropy of sym per (block, ctx) + entry_bits per used (ctx,sym)."""
    n=len(sym); tot=0.0; N=np.zeros((nctx,K)); start=0
    i=0
    while i<=n:
        if i==n or (i>start and blk[i]!=blk[start]):
            for c in range(nctx):
                s=0.0
                for j in range(K): s+=N[c,j]
                if s>0:
                    for j in range(K):
                        if N[c,j]>0: tot+=-N[c,j]*np.log2(N[c,j]/s)+entry_bits
            N[:]=0; start=i
            if i==n: break
        N[ctx[i],sym[i]]+=1; i+=1
    return tot

@njit(cache=True)
def bin_arrays(v):
    n=len(v); B=np.empty(n,np.int64); R=np.empty(n,np.int64)
    for i in range(n):
        b,r,x=binc(v[i]); B[i]=b; R[i]=r
    return B,R

@njit(cache=True)
def ilog2(x):
    b=0
    while x>1: x>>=1; b+=1
    return b

@njit(cache=True)
def adbin(c1,c2,bit,blk,n1,n2,beta,lim):
    """binary adaptive with back-off: p=(N1+beta*p2)/(T1+beta), p2 KT on coarse context."""
    n=len(bit); out=np.empty(n); A1=np.zeros(n1); T1=np.zeros(n1); A2=np.zeros(n2); T2=np.zeros(n2); cb=-1
    for i in range(n):
        if blk[i]!=cb: cb=blk[i]; A1[:]=0; T1[:]=0; A2[:]=0; T2[:]=0
        a=c1[i]; b=c2[i]; p2=(A2[b]+0.4)/(T2[b]+0.8); p=(A1[a]+beta*p2)/(T1[a]+beta)
        out[i]=-np.log2(p if bit[i] else 1-p)
        A1[a]+=bit[i]; T1[a]+=1; A2[b]+=bit[i]; T2[b]+=1
        if T1[a]>=lim: A1[a]*=0.5; T1[a]*=0.5
        if T2[b]>=lim*4: A2[b]*=0.5; T2[b]*=0.5
    return out

@njit(cache=True)
def mix2(a,b,ctx,blk,alpha=1e-3):
    """fixed-share Bayesian mixture of two sequential models given their per-item code lengths; weights per ctx, reset per block"""
    w=np.full((2,2),0.5); tot=0.0; cb=-1
    for i in range(len(a)):
        if blk[i]!=cb: cb=blk[i]; w[:]=0.5
        c=ctx[i]; pa=2.0**(-a[i]); pb=2.0**(-b[i]); p=w[c,0]*pa+w[c,1]*pb; tot+=-np.log2(p)
        x=w[c,0]*pa/p; y=w[c,1]*pb/p; w[c,0]=(1-alpha)*x+alpha*0.5; w[c,1]=(1-alpha)*y+alpha*0.5
    return tot
