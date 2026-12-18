"""decode check for the FULL package's stream splits: the reader rebuilds every price, removed flag and the merged size-symbol
sequence from the split sub-streams alone, computing each context from what it has already decoded."""
import sys, numpy as np
sys.path.insert(0,'/home/claude/bench/proto/r97')
from core import *
@nb_.njit(cache=True)
def dec(nbm,nam,Fcat,Foff,Pcat,Poff,bf,bp,Zcat,Zoff,P,q,zsym):
    curF=Foff[:-1].copy(); curP=Poff[:-1].copy(); curZ=Zoff[:-1].copy(); fp=np.zeros(2,np.int64); posf=0; posp=0; j=0; k=0; prevrm=0; prev=0
    SLP=np.zeros(2*SLOTS,np.int64); GONE=np.zeros(2*SLOTS,np.uint8); badp=0; badz=0
    for m in range(len(nbm)):
        for sd in (1,0):
            c=nbm[m] if sd==1 else nam[m]
            for t in range(c):
                if t==0:
                    cx=min(c,3)-1; s=Fcat[curF[cx]]; curF[cx]+=1
                else:
                    t3=min(t,3)-1; rem=min(c-1-t,2); cx=(t3*3+rem)*2+prevrm; s=Pcat[curP[cx]]; curP[cx]+=1
                bn=s>>1; r=s&1; b=bn>>2; sub=bn&3
                if b<2: base=(1<<b)+sub; nbt=0
                else: base=(4+sub)<<(b-2); nbt=b-2
                if t==0: u=base|getbits(bf,posf,nbt); posf+=nbt; v=u-1; d=(v>>1)^-(v&1); p=fp[sd]+d; fp[sd]=p
                else:
                    u=base|getbits(bp,posp,nbt); posp+=nbt; v=u-1; p=prev-v-1 if sd==1 else prev+v+1
                badp+=(p!=P[j])|(r!=(q[j]==0)); prev=p; prevrm=r
                sp=-p if sd==1 else p; h=(sp&(SLOTS-1))|(sd*SLOTS)
                if r:
                    if SLP[h]==p: GONE[h]=1
                else:
                    AR=0 if SLP[h]!=p else (2 if GONE[h]==1 else 1)
                    kb=0 if t==0 else (1 if bn==0 else 2)
                    cz=(AR*3+kb)*2+sd; z=Zcat[curZ[cz]]; curZ[cz]+=1; badz+=z!=zsym[k]; k+=1
                    SLP[h]=p; GONE[h]=0
                j+=1
    return badp,badz,j,k
def cat(sym,ctx,n):
    parts=[sym[ctx==c] for c in range(n)]; off=np.r_[0,np.cumsum([len(x) for x in parts])]
    return (np.concatenate(parts) if len(sym) else sym).astype(np.int64),off.astype(np.int64)
for name in sys.argv[1:]:
    T,ex,nb,na,P,q=load(name); buf=obf6.write(T,ex,nb,na,P,q); blocks=parse(buf); cut,J=block_cuts(T,nb,na); tb=tz=0; rows=kept=0
    for bi,B in enumerate(blocks):
        a,b=cut[bi],cut[bi+1]; j0,j1=J[a],J[b]; S=B['S']; nbm=nb[a:b].astype(np.int64); nam=na[a:b].astype(np.int64)
        side,t_,cnt,rm,psym,pnb,prm,msg,kA,kB,kR,kJ,kH,kE,kRow,kS1,kS2=rows_pass(nbm,nam,P[j0:j1],q[j0:j1]); f=t_==0; o=~f
        to=t_[o]; co=cnt[o]; t3=np.minimum(to,3)-1; rem=np.minimum(co-1-to,2)
        Pc,Po=cat(S[IDX['pos']],(t3*3+rem)*2+prm[o],18); Fc,Fo=cat(S[IDX['pos_first']],np.minimum(cnt[f],3)-1,3)
        AR=np.where(kA==0,0,np.where(kR==1,2,1)); kt0=t_[kRow]==0; kps=psym[kRow]>>1; kbin=np.where(kt0,0,np.where(kps==0,1,2))
        Zc,Zo=cat(S[IDX['size_sym']],(AR*3+kbin)*2+side[kRow],18)
        r=dec(nbm,nam,Fc,Fo,Pc,Po,S[IDX['bits_first']],S[IDX['bits_pos']],Zc,Zo,P[j0:j1],q[j0:j1],S[IDX['size_sym']].astype(np.int64))
        tb+=r[0]; tz+=r[1]; rows+=r[2]; kept+=r[3]
    print(name,'rows',rows,'price/removed mismatches',tb,'kept',kept,'size symbol mismatches',tz,flush=True)
