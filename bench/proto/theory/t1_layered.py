"""Round T1 (theory): layered checkpoints for per-order data, with prefix-code bits and an exact decode check.
Per K-event segment: layer 1 = survivor bitmap over orders live at the segment start + new survivors' fields (moved, not
duplicated); layer 2 = events given layer 1. Costs:
  ranks: canonical Huffman over lobpack's bin symbols per segment and kind, + raw low bits, + 4 bits per alphabet entry (table);
  flags and bitmap: static binary arithmetic coding per segment, n*h(p) + 16 bits (probability) per segment and flag kind.
Baseline: every reference named by rank among all live orders (same coder). Decode check: the decoder's Fenwick select on the
doomed set returns the true order for every doomed-ranked reference. Dev data only."""
import sys, os, heapq, numpy as np
from numba import njit
from doomed import EV, binc, fen_add, fen_sum, lifetimes

@njit(cache=True)
def fen_select(F,k,LOG):
    """smallest position p with prefix count (positions [0,p]) = k+1, i.e. the k-th (0-based) set position from the oldest"""
    pos=0; rem=k+1; step=LOG
    while step>0:
        if pos+step<len(F) and F[pos+step]<rem: pos+=step; rem-=F[pos]
        step>>=1
    return pos  # Fenwick index pos+1 -> array position pos

@njit(cache=True)
def run(typ,oid,noid,born,death,shares,K,n_ord):
    n=len(typ); rall=np.full(n,-1,np.int64); rdoom=np.full(n,-1,np.int64); kind=np.full(n,-1,np.int64)
    surv=np.full(n,-1,np.int64); chg=np.full(n,-1,np.int64)
    FA=np.zeros(n+2,np.int64); FD=np.zeros(n+2,np.int64); live=np.zeros(n+1,np.uint8); ord_at=np.full(n+1,-1,np.int64)
    sh=np.zeros(n_ord,np.int64); addsh=np.zeros(n_ord,np.int64)
    nseg=(n+K-1)//K; Ls=np.zeros(nseg,np.int64); Lv=np.zeros(nseg,np.int64); bad=0
    LOG=1
    while LOG*2<len(FD): LOG*=2
    # survivors' share at segment end: precompute per order its shares at each segment end lazily via second pass
    for i in range(n):
        if i%K==0:
            s=i//K; b=min(n,(s+1)*K); FD[:]=0; ls=0; lsv=0
            for j in range(i):
                if live[j]:
                    o=ord_at[j]; ls+=1; d=death[o]
                    if d>=0 and d<b: fen_add(FD,j,1)
                    else: lsv+=1
            Ls[s]=ls; Lv[s]=lsv
        b=min(n,(i//K+1)*K); t=typ[i]
        if t==65 or t==70 or t==85:
            if t==85:
                o=oid[i]; j=born[o]; kind[i]=1
                rall[i]=fen_sum(FA,n+1)-fen_sum(FA,j+1); rdoom[i]=fen_sum(FD,n+1)-fen_sum(FD,j+1)
                tot=fen_sum(FD,n+1); jj=fen_select(FD,tot-1-rdoom[i],LOG)
                if jj!=j: bad+=1
                fen_add(FA,j,-1); fen_add(FD,j,-1); live[j]=0; m=noid[i]
            else:
                m=oid[i]; kind[i]=0
            live[i]=1; ord_at[i]=m; fen_add(FA,i,1); d=death[m]; sh[m]=shares[i]; addsh[m]=shares[i]
            if d>=0 and d<b: fen_add(FD,i,1)
            surv[i]=0 if (d>=0 and d<b) else 1
        else:
            o=oid[i]; j=born[o]; full=death[o]==i
            rall[i]=fen_sum(FA,n+1)-fen_sum(FA,j+1)
            if t!=68: sh[o]-=shares[i]
            if full:
                kind[i]=1 if t==68 else 2
                rdoom[i]=fen_sum(FD,n+1)-fen_sum(FD,j+1)
                tot=fen_sum(FD,n+1); jj=fen_select(FD,tot-1-rdoom[i],LOG)
                if jj!=j: bad+=1
                fen_add(FA,j,-1); fen_add(FD,j,-1); live[j]=0
            else: kind[i]=3
    return kind,rall,rdoom,surv,Ls,Lv,bad

def huff_bits(sym):
    """exact canonical-Huffman code length total for one alphabet + 4 bits per alphabet entry up to the largest symbol"""
    if len(sym)==0: return 0.0
    u,c=np.unique(sym,return_counts=True)
    if len(u)==1: return float(len(sym))+4*(int(u.max())+1)
    h=[(int(x),[k]) for k,x in enumerate(c)]; heapq.heapify(h); L=np.zeros(len(c),np.int64)
    while len(h)>1:
        a=heapq.heappop(h); b=heapq.heappop(h)
        for k in a[1]+b[1]: L[k]+=1
        heapq.heappush(h,(a[0]+b[0],a[1]+b[1]))
    return float((L*c).sum())+4*(int(u.max())+1)
def rank_bits(v,seg):
    B=np.empty(len(v),np.int64); R=np.empty(len(v),np.int64)
    for k,x in enumerate(v): B[k],R[k]=binc(int(x))
    return float(R.sum())+sum(huff_bits(B[seg==s]) for s in np.unique(seg))
def flag_bits(x,seg):
    tot=0.0
    for s in np.unique(seg):
        m=x[seg==s]; p=m.mean(); tot+=16
        if 0<p<1: tot+=len(m)*(-(p*np.log2(p)+(1-p)*np.log2(1-p)))
    return tot

if __name__=='__main__':
    loc=sys.argv[1]; pth=f'/home/claude/bench/data/itch/ev/{loc}.ev'
    if not os.path.exists(pth): pth=f'/home/claude/bench/proto/r87/ev/{loc}.ev'
    e=np.fromfile(pth,EV); n=len(e); typ=e['type'].astype(np.int64); shares=e['shares'].astype(np.int64)
    refs=np.unique(np.r_[e['ref'],e['new_ref'][typ==85]]); oid=np.searchsorted(refs,e['ref']).astype(np.int64)
    noid=np.searchsorted(refs,e['new_ref']).astype(np.int64)
    born,death=lifetimes(typ,oid,noid,shares,len(refs))
    for K in [int(k) for k in sys.argv[2:]]:
        kind,rall,rdoom,surv,Ls,Lv,bad=run(typ,oid,noid,born,death,shares,K,len(refs))
        seg=np.arange(n)//K; ref=kind>=1
        base=rank_bits(rall[ref],seg[ref]*4+kind[ref])          # all-live ranks, tables per kind
        D=(kind==1)|(kind==2); P=kind==3; X=(kind==2)|(kind==3)  # X: executions/partial cancels need the full? flag
        lay=rank_bits(rdoom[D],seg[D]*4+kind[D])+rank_bits(rall[P],seg[P])
        fullflag=flag_bits((kind[X]==2).astype(np.int64),seg[X])
        ma=surv>=0; addflag=flag_bits(surv[ma],seg[ma])
        bm=0.0
        for ls,lv in zip(Ls,Lv):
            bm+=16
            if 0<lv<ls: p=lv/ls; bm+=ls*(-(p*np.log2(p)+(1-p)*np.log2(1-p)))
        net=lay+fullflag+addflag+bm-base
        print(f'locate {loc} n={n} K={K}: decode check {"exact" if bad==0 else f"{bad} MISMATCHES"}; ranks (Huffman, all refs) '
              f'{base/n:.3f} -> layered {lay/n:.3f} b/ev (saving {(base-lay)/n:.3f}); full? flag on E/C/X {fullflag/n:.3f}; '
              f'add survives? flag {addflag/n:.3f}; survivor bitmap {bm/n:.3f}; NET index cost {net/n:+.3f} b/ev '
              f'({int((surv==1).sum())} surviving adds whose fields move to layer 1)',flush=True)
