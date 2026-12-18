"""Direction 3, price-level data: a resolution-layered file. Layer 1 = for every Δ-second segment the net change of the book
(levels whose size differs at the segment end, with their new size: the 'changes' snapshot coding of r84a). Layer 2 = the rows,
where a row that is the LAST touch of its (side, price) in the segment needs no size (it is in layer 1, or equal to the size at
the segment start). Counted here: how many rows a coarse reader decodes, how many rows are last touches, and the extra bits the
layering needs (the set of changed prices in layer 1 and a last-touch flag per row), with one estimator (bin code, in-sample
entropy per 600 s block). Dev data only."""
import sys, numpy as np
from numba import njit
C='/home/claude/bench/proto/r94/cache'
@njit(cache=True)
def binc(v):
    u=v+1; b=0; t=u
    while t>1: t>>=1; b+=1
    if b<2: return 4*b+(u-(1<<b)),0
    return 4*b+((u>>(b-2))&3), b-2

@njit(cache=True)
def scan(seg,side,P,q,U):
    """per row: last touch of its key in its segment; per row: key in D (net change at segment end)"""
    n=len(P); last=np.zeros(n,np.uint8); inD=np.zeros(n,np.uint8)
    cur=np.zeros(U,np.int64); start=np.full(U,-1,np.int64); lastrow=np.full(U,-1,np.int64); stamp=np.full(U,-1,np.int64)
    i=0
    while i<n:
        s=seg[i]; j=i
        while j<n and seg[j]==s: j+=1
        for r in range(i,j):
            k=P[r]
            if stamp[k]!=s: stamp[k]=s; start[k]=cur[k]
            lastrow[k]=r; cur[k]=q[r]
        for r in range(i,j):
            k=P[r]
            if lastrow[k]==r:
                last[r]=1
                if cur[k]!=start[k]: inD[r]=1
        i=j
    return last,inD

def H(x):
    _,c=np.unique(x,return_counts=True); p=c/c.sum(); return float(-(c*np.log2(p)).sum()), len(c)

for name in sys.argv[1:]:
    d=np.load(f'{C}/{name}.npz'); T,nb,na,P,q=d['T'],d['nb'].astype(np.int64),d['na'].astype(np.int64),d['P'],d['q']
    M=len(T); n=len(P); per=nb+na; msg=np.repeat(np.arange(M),per); J0=np.r_[0,np.cumsum(per)][:-1]; pos=np.arange(n)-J0[msg]
    side=(pos>=nb[msg]).astype(np.int64); key=P*2+side; u,kid=np.unique(key,return_inverse=True)
    blk=((T-T[0])//(600*10**9))[msg]
    for dt in (1,10,60):
        seg=((T-T[0])//(dt*10**9))[msg].astype(np.int64)
        last,inD=scan(seg,side,kid.astype(np.int64),q.astype(np.int64),len(u))
        # layer-1 price set cost: per segment and side, sorted changed prices as gaps (first one from the previous segment's first)
        D=np.flatnonzero(inD); dk=key[D]; ds=seg[D]; o=np.lexsort((dk,ds)); dk=dk[o]; ds=ds[o]; dsd=side[D][o]
        gaps=np.empty(len(D),np.int64); prev_seg=-1; prev_side=-1; prev=0
        first_in=np.zeros(len(D),np.int64)
        for t in range(len(D)):
            if ds[t]!=prev_seg or dsd[t]!=prev_side: g=abs(int(dk[t]//2)-int(prev)); first_in[t]=1
            else: g=int(dk[t]//2)-int(prev)-1
            gaps[t]=g; prev=dk[t]//2; prev_seg=ds[t]; prev_side=dsd[t]
        bins=np.array([binc(int(g))[0] for g in gaps]); raws=np.array([binc(int(g))[1] for g in gaps])
        db=blk[D][o]; cD=float(raws.sum())
        for b in np.unique(db):
            for fi in (0,1):
                m=(db==b)&(first_in==fi)
                if m.any(): h,k=H(bins[m]); cD+=h+6*k
        # count of D entries per segment per side (how many changed levels) ~ log2 of count: small, add 8 bits per segment-side
        nsegside=len(np.unique(ds*2+dsd)); cD+=8*nsegside
        # flag cost: last-touch given (price in D at segment end is NOT known to the decoder in order) -> context: row is
        # kept/removed and side; plus the D-membership is known only by looking up the price in layer 1: context inD-price
        keyD=set(zip(ds.tolist(),dk.tolist()))
        inDprice=np.array([(int(s),int(k)) in keyD for s,k in zip(seg.tolist(),key.tolist())],np.uint8)
        cf=0.0
        for b in np.unique(blk):
            mb=blk==b
            for ctx in (0,1):
                for rm in (0,1):
                    m=mb&(inDprice==ctx)&((q==0)==rm)
                    if m.any():
                        p=last[m].mean()
                        if 0<p<1: cf+=m.sum()*(-(p*np.log2(p)+(1-p)*np.log2(1-p)))
        lt_kept=int(((last==1)&(q>0)).sum()); lt_kept_noD=int(((last==1)&(q>0)&(inD==0)).sum())
        print(f'{name} dt={dt}s: rows {n}, layer-1 entries {len(D)} ({len(D)/n:.1%} of rows); last-touch rows {last.mean():.1%} '
              f'(kept {lt_kept/n:.1%}, of which unchanged-net {lt_kept_noD/n:.2%}); layer-1 price-set bits {cD/n:.3f} b/row; '
              f'last-touch flag bits {cf/n:.3f} b/row; sizes freed: kept last-touch rows {lt_kept/n:.1%} of rows', flush=True)
