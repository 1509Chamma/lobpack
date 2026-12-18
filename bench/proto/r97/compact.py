"""how much of the sub-streams' table descriptions a compact layout would reclaim: code lengths with zero runs (nibble 0 + run nibble),
part sizes as LEB128 instead of 7 x u32. Exact bytes of that layout from lobpack's own Huffman lengths; for today's streams and the FULL splits."""
import sys, numpy as np
sys.path.insert(0,'/home/claude/bench/proto/r97')
from core import *
def leb(v): n=1
def lebn(v):
    n=1
    while v>=128: v>>=7; n+=1
    return n
def desc_bytes(x):
    x=np.ascontiguousarray(x,np.uint8)
    if len(x)==0: return 0,0
    dst=np.zeros(len(x)*2+700,np.uint8); k=L.huf_enc(p_(x),l_(len(x)),p_(dst))
    if k==-1 or not (0<k<len(x)): return 0,0
    mx=int(dst[0]); nl=(mx+2)//2; lens=[]
    for i in range(nl): v=int(dst[1+i]); lens+= [v&15, v>>4]
    lens=lens[:mx+1]; sz=np.frombuffer(dst[1+nl:1+nl+28].tobytes(),'<u4')
    nib=0; i=0
    while i<len(lens):
        if lens[i]==0:
            r=1
            while i+r<len(lens) and lens[i+r]==0 and r<16: r+=1
            nib+=2; i+=r
        else: nib+=1; i+=1
    old=1+nl+28; new=1+(nib+1)//2+sum(lebn(int(s)) for s in sz)
    return old,new
for name in sys.argv[1:]:
    T,ex,nb,na,P,q=load(name); buf=obf6.write(T,ex,nb,na,P,q); blocks=parse(buf); cut,J=block_cuts(T,nb,na); o0=n0=o1=n1=0
    for bi,B in enumerate(blocks):
        a,b=cut[bi],cut[bi+1]; j0,j1=J[a],J[b]; S=B['S']; nbm=nb[a:b].astype(np.int64); nam=na[a:b].astype(np.int64)
        for x in S: o,n=desc_bytes(x); o0+=o; n0+=n
        side,t_,cnt,rm,psym,pnb,prm,msg,kA,kB,kR,kJ,kH,kE,kRow,kS1,kS2=rows_pass(nbm,nam,P[j0:j1],q[j0:j1]); f=t_==0; oo=~f
        to=t_[oo]; co=cnt[oo]; t3=np.minimum(to,3)-1; rem=np.minimum(co-1-to,2)
        AR=np.where(kA==0,0,np.where(kR==1,2,1)); kt0=t_[kRow]==0; kps=psym[kRow]>>1; kbin=np.where(kt0,0,np.where(kps==0,1,2))
        for sym,ctx,nn in [(S[IDX['pos']],(t3*3+rem)*2+prm[oo],18),(S[IDX['pos_first']],np.minimum(cnt[f],3)-1,3),(S[IDX['size_sym']],(AR*3+kbin)*2+side[kRow],18),(S[IDX['na']],np.minimum(nbm,3),4),(S[IDX['nb']],np.r_[0,np.minimum(nbm[:-1],3)],4)]:
            for c in range(nn): o,n=desc_bytes(sym[ctx==c]); o1+=o; n1+=n
    F=len(buf); print(f'{name}: today all streams: descriptions {o0} B -> compact {n0} B ({100*(n0-o0)/F:+.3f}% of file); FULL split sub-streams: {o1} B -> {n1} B ({100*(n1-o1)/F:+.3f}% of file)',flush=True)
