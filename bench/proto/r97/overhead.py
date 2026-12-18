"""table-description overhead of the FULL package's sub-streams (mx byte, 4-bit lengths, 7 part sizes, 8 pad bytes, 9 B stream header) and row mix."""
import sys, numpy as np
sys.path.insert(0,'/home/claude/bench/proto/r97')
from core import *
def hdr(x):
    x=np.asarray(x,np.uint8)
    if len(x)==0: return 0,0
    u=np.unique(x); 
    if len(u)==1: return 9+1,1
    return 9+1+(int(x.max())+2)//2+28+8, 1
for name in sys.argv[1:]:
    T,ex,nb,na,P,q=load(name); buf=obf6.write(T,ex,nb,na,P,q); blocks=parse(buf); cut,J=block_cuts(T,nb,na); ov=0; ns=0; ov0=0
    for bi,B in enumerate(blocks):
        a,b=cut[bi],cut[bi+1]; j0,j1=J[a],J[b]; S=B['S']; nbm=nb[a:b].astype(np.int64); nam=na[a:b].astype(np.int64)
        side,t_,cnt,rm,psym,pnb,prm,msg,kA,kB,kR,kJ,kH,kE,kRow,kS1,kS2=rows_pass(nbm,nam,P[j0:j1],q[j0:j1]); f=t_==0; o=~f
        to=t_[o]; co=cnt[o]; t3=np.minimum(to,3)-1; rem=np.minimum(co-1-to,2)
        AR=np.where(kA==0,0,np.where(kR==1,2,1)); kt0=t_[kRow]==0; kps=psym[kRow]>>1; kbin=np.where(kt0,0,np.where(kps==0,1,2))
        for sym,ctx,n in [(S[IDX['pos']],(t3*3+rem)*2+prm[o],18),(S[IDX['pos_first']],np.minimum(cnt[f],3)-1,3),(S[IDX['size_sym']],(AR*3+kbin)*2+side[kRow],18),
                          (S[IDX['na']],np.minimum(nbm,3),4),(S[IDX['nb']],np.r_[0,np.minimum(nbm[:-1],3)],4)]:
            for c in range(n): h,u=hdr(sym[ctx==c]); ov+=h; ns+=u
            ov0+=hdr(sym)[0]
    print(f"{name}: FULL sub-streams non-empty {ns/len(blocks):.1f} per block (today 5 such streams); table+stream headers {ov} B vs today {ov0} B for these streams: +{ov-ov0} B = {100*(ov-ov0)/len(buf):.3f}% of file;"
          f" rows/msg {len(P)/len(T):.1f}, removals {100*(q==0).mean():.1f}% of rows, first rows {100*((nb>0).sum()+(na>0).sum())/len(P):.1f}%")
