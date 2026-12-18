"""Direction 3, per-order data: does a replay checkpoint at the END of each K-event segment pay for itself when the segment's
events are coded GIVEN it?  If the decoder knows which orders survive the segment, a delete/replace can name its order by
rank among the live orders that are doomed to die in this segment (not among all live orders), and an add whose order
survives can take its price and shares from the checkpoint. Bits are estimated with one estimator for both sides
(lobpack's quarter-octave bin code: in-sample bin entropy per segment + raw low bits). Dev data only (ITCH 30 Jan 2019)."""
import sys, numpy as np
from numba import njit
EV=np.dtype([('ts','<u8'),('ref','<u8'),('new_ref','<u8'),('shares','<u4'),('price','<u4'),('type','u1'),('side','u1')])

@njit(cache=True)
def binc(v):
    u=v+1; b=0; t=u
    while t>1: t>>=1; b+=1
    if b<2: return 4*b+(u-(1<<b)),0
    return 4*b+((u>>(b-2))&3), b-2

@njit(cache=True)
def fen_add(F,i,v):
    i+=1
    while i<len(F): F[i]+=v; i+=i&(-i)
@njit(cache=True)
def fen_sum(F,i):  # sum of [0,i)
    s=0
    while i>0: s+=F[i]; i-=i&(-i)
    return s

@njit(cache=True)
def lifetimes(typ,oid,noid,shares,nord):
    """arrival event and death event (full removal) of every order; -1 if alive at the end"""
    n=len(typ); born=np.full(nord,-1,np.int64); death=np.full(nord,-1,np.int64); sh=np.zeros(nord,np.int64)
    for i in range(n):
        t=typ[i]; o=oid[i]
        if t==65 or t==70: born[o]=i; sh[o]=shares[i]
        elif t==68: death[o]=i
        elif t==85: death[o]=i; m=noid[i]; born[m]=i; sh[m]=shares[i]
        else:  # E, C, X reduce
            sh[o]-=shares[i]
            if sh[o]<=0: death[o]=i
    return born,death

@njit(cache=True)
def run(typ,oid,noid,born,death,K,nord):
    """per event: kind (0 add,1 full-removal D/U,2 E/C/X full,3 E/C/X partial), rank among all live (newest=0), rank among
    live orders doomed in this segment (for kinds 1,2), add survives segment end flag; plus segment start live counts."""
    n=len(typ); rall=np.full(n,-1,np.int64); rdoom=np.full(n,-1,np.int64); kind=np.full(n,-1,np.int64); surv=np.full(n,-1,np.int64)
    FA=np.zeros(n+2,np.int64); FD=np.zeros(n+2,np.int64); live=np.zeros(n+1,np.uint8); ord_at=np.full(n+1,-1,np.int64)
    nseg=(n+K-1)//K; Lstart=np.zeros(nseg,np.int64); Lsurv=np.zeros(nseg,np.int64); nlive=0
    for i in range(n):
        if i%K==0:
            s=i//K; b=min(n,(s+1)*K)
            # rebuild the doomed tree: live orders with death in [i,b)
            FD[:]=0; ls=0; lsv=0
            for j in range(i):
                if live[j]:
                    o=ord_at[j]; ls+=1
                    d=death[o]
                    if d>=0 and d<b: fen_add(FD,j,1)
                    else: lsv+=1
            Lstart[s]=ls; Lsurv[s]=lsv
        b=min(n,(i//K+1)*K); t=typ[i]
        if t==65 or t==70 or t==85:
            if t==85:
                o=oid[i]; j=born[o]
                kind[i]=1; rall[i]=fen_sum(FA,n+1)-fen_sum(FA,j+1); rdoom[i]=fen_sum(FD,n+1)-fen_sum(FD,j+1)
                fen_add(FA,j,-1); fen_add(FD,j,-1); live[j]=0
                m=noid[i]
            else:
                m=oid[i]; kind[i]=0
            # the new order arrives at event i
            live[i]=1; ord_at[i]=m; fen_add(FA,i,1); d=death[m]
            if d>=0 and d<b: fen_add(FD,i,1); 
            if t!=85: surv[i]=0 if (d>=0 and d<b) else 1
        else:
            o=oid[i]; j=born[o]; full=death[o]==i
            rall[i]=fen_sum(FA,n+1)-fen_sum(FA,j+1)
            if full:
                kind[i]=1 if t==68 else 2
                rdoom[i]=fen_sum(FD,n+1)-fen_sum(FD,j+1)
                fen_add(FA,j,-1); fen_add(FD,j,-1); live[j]=0
            else: kind[i]=3
    return kind,rall,rdoom,surv,Lstart,Lsurv

def H(sym):
    if len(sym)==0: return 0.0
    _,c=np.unique(sym,return_counts=True); p=c/c.sum(); return float(-(c*np.log2(p)).sum())
def bincost(v,seg):
    """sum over segments of in-sample entropy of the bin symbols + raw bits (6 bits per used symbol for the table)"""
    B=np.empty(len(v),np.int64); R=np.empty(len(v),np.int64)
    for k,x in enumerate(v): B[k],R[k]=binc(int(x))
    tot=float(R.sum())
    for s in np.unique(seg):
        m=seg==s; tot+=H(B[m])+6*len(np.unique(B[m]))
    return tot
def hflag(x,seg):
    tot=0.0
    for s in np.unique(seg):
        m=x[seg==s]; p=m.mean()
        if 0<p<1: tot+=len(m)*(-(p*np.log2(p)+(1-p)*np.log2(1-p)))
    return tot

if __name__=='__main__':
    loc=sys.argv[1]; import os; pth=f'/home/claude/bench/data/itch/ev/{loc}.ev'; pth=pth if os.path.exists(pth) else f'/home/claude/bench/proto/r87/ev/{loc}.ev'; e=np.fromfile(pth,EV); n=len(e)
    typ=e['type'].astype(np.int64)
    refs=np.unique(np.r_[e['ref'],e['new_ref'][typ==85]]); oid=np.searchsorted(refs,e['ref']).astype(np.int64)
    noid=np.searchsorted(refs,e['new_ref']).astype(np.int64)
    born,death=lifetimes(typ,oid,noid,e['shares'].astype(np.int64),len(refs))
    # add price/shares proxy cost: price as zigzag distance from the previous add price on the same side, shares by value bin
    add=(typ==65)|(typ==70)|(typ==85)
    for K in [int(k) for k in sys.argv[2:]]:
        kind,rall,rdoom,surv,Ls,Lv=run(typ,oid,noid,born,death,K,len(refs))
        seg=np.arange(n)//K
        m=(kind==1)|(kind==2)
        c_all=bincost(rall[m],seg[m]); c_doom=bincost(rdoom[m],seg[m])
        ma=surv>=0; c_flag=hflag(surv[ma],seg[ma])
        # flat cost of the surviving adds' price and shares (same proxy as for the checkpoint's new orders, so they cancel
        # except for the checkpoint's own cost of stating them, which we count as equal: both sides cost the same fields)
        nsurv_new=int((surv==1).sum())
        # survivor bitmap over orders live at segment start: entropy-coded
        bm=0.0
        for ls,lv in zip(Ls,Lv):
            if ls>0 and 0<lv<ls: p=lv/ls; bm+=ls*(-(p*np.log2(p)+(1-p)*np.log2(1-p)))
        save=(c_all-c_doom)
        print(f'locate {loc} n={n} K={K}: full-removal refs {m.sum()} ({m.mean():.1%} of events); rank bits/ref all-live {c_all/m.sum():.2f} '
              f'-> doomed-only {c_doom/m.sum():.2f}; saving {save/n:.3f} bits/event. Survivor bitmap (entropy) {bm/n:.3f} b/ev; '
              f'add survivor flag {c_flag/n:.3f} b/ev ({nsurv_new} adds survive their segment, {nsurv_new/ma.sum():.2%}); '
              f'mean live at segment start {Ls.mean():.0f}, surviving {Lv.sum()/max(Ls.sum(),1):.1%}; '
              f'net (bitmap + flag - saving) {(bm+c_flag-save)/n:+.3f} b/ev', flush=True)
        if K==int(sys.argv[2]):
            q=np.percentile(rall[m],[50,90,99]); q2=np.percentile(rdoom[m],[50,90,99]); print('   rank percentiles all',q,'doomed',q2)
