"""context maps (Brotli-style): the encoder merges contexts that are cheaper sharing one Huffman table (greedy, entropy + description
estimate), stores the map (one nibble or byte per context), and the merged sub-streams are coded by lobpack's huf_enc (real bytes)."""
import sys, os, json, numpy as np
sys.path.insert(0,'/home/claude/bench/proto/r97')
from core import *
def desc(h):   # description bytes of a table with this histogram as lobpack stores it (+9 B stream header)
    nz=np.flatnonzero(h)
    if len(nz)==0: return 0
    if len(nz)==1: return 10
    return 9+1+(int(nz[-1])+2)//2+28+8
def ent(h):
    n=h.sum(); h=h[h>0]; return float((h*np.log2(n/h)).sum())/8 if n else 0.0
def cmap(sym,ctx,n):
    H=[np.bincount(sym[ctx==c],minlength=256).astype(np.int64) for c in range(n)]
    groups=[[c] for c in range(n) if H[c].sum()>0]; G=[H[g[0]] for g in groups]
    cost=lambda h: ent(h)+desc(h)
    while len(groups)>1:
        best=None
        for i in range(len(groups)):
            for j in range(i+1,len(groups)):
                d=cost(G[i]+G[j])-cost(G[i])-cost(G[j])
                if best is None or d<best[0]: best=(d,i,j)
        if best[0]>=0: break
        d,i,j=best; groups[i]=groups[i]+groups[j]; G[i]=G[i]+G[j]; del groups[j]; del G[j]
    m=np.zeros(n,np.int64)
    for gi,g in enumerate(groups):
        for c in g: m[c]=gi
    real=sum(enc_len(sym[np.isin(ctx,g)]) for g in groups)+9*(len(groups)-1)+(n+1)//2
    return real,len(groups)
if __name__=='__main__':
    name=sys.argv[1]; T,ex,nb,na,P,q=load(name); buf=obf6.write(T,ex,nb,na,P,q); blocks=parse(buf); cut,J=block_cuts(T,nb,na)
    prev=json.load(open(f'res_{name}.json')); out=[]
    for bi,B in enumerate(blocks):
        a,b=cut[bi],cut[bi+1]; j0,j1=J[a],J[b]; S=B['S']; nbm=nb[a:b].astype(np.int64); nam=na[a:b].astype(np.int64)
        side,t_,cnt,rm,psym,pnb,prm,msg,kA,kB,kR,kJ,kH,kE,kRow,kS1,kS2=rows_pass(nbm,nam,P[j0:j1],q[j0:j1]); f=t_==0; o=~f
        to=t_[o]; co=cnt[o]; t3=np.minimum(to,3)-1; rem=np.minimum(co-1-to,2); t4=np.minimum(to,4)-1
        AR=np.where(kA==0,0,np.where(kR==1,2,1)); kt0=t_[kRow]==0; kps=psym[kRow]>>1; kbin=np.where(kt0,0,np.where(kps==0,1,2)); kbin5=np.where(kt0,0,np.where(kps==0,1,np.where(kps==1,2,np.where(kps<=3,3,4)))); ksd=side[kRow].astype(np.int64); H2=(kH>=2).astype(np.int64); kprm=prm[kRow].astype(np.int64)
        R={}
        so=S[IDX['pos']].astype(np.int64)
        for k,c,n in [('t3_rem3_prevrm',(t3*3+rem)*2+prm[o],18),('t3_remaining3',t3*3+rem,9),('t4_rem3',t4*3+rem,12),('t4_rem3_prevrm',(t4*3+rem)*2+prm[o],24)]: R['pos|'+k]=cmap(so,c,n)
        sf=S[IDX['pos_first']].astype(np.int64); R['pos_first|cnt3']=cmap(sf,np.minimum(cnt[f],3)-1,3); R['pos_first|side_cnt3']=cmap(sf,side[f]*3+np.minimum(cnt[f],3)-1,6)
        R['na|nb4']=cmap(S[IDX['na']].astype(np.int64),np.minimum(nbm,3),4); R['nb|prev4']=cmap(S[IDX['nb']].astype(np.int64),np.r_[0,np.minimum(nbm[:-1],3)],4)
        sz=S[IDX['size_sym']].astype(np.int64)
        zc={'AR_bin3':(AR*3+kbin,9),'AR_bin3_side':((AR*3+kbin)*2+ksd,18),'AR_bin5_side':((AR*5+kbin5)*2+ksd,30),'AR_bin5_H2_side':(((AR*5+kbin5)*2+H2)*2+ksd,60),'AR_bin3_prm_side':(((AR*3+kbin)*2+kprm)*2+ksd,36)}
        for k,(c,n) in zc.items(): R['size_sym|'+k]=cmap(sz,c,n)
        R['slot']=prev['blocks'][bi]['slot']
        if R['slot']:
            # the E-kind symbol stream: rebuild exactly as step2 did (same switching rule)
            ids=size_ids(S); qk=q[j0:j1][q[j0:j1]>0]; bd,ck,off,nbits=size_check(ids,S[IDX['bits_size']],qk,kS1,kS2)
            isd=(ids>=960)&(ids<1088); iss=ids==1088; corrb=np.where(isd,3.0,np.where(iss,11.0,0.0)); sw=np.zeros(len(ids),bool)
            for it in range(3):
                ids1=np.where(sw,1345,ids); u,cn=np.unique(ids1,return_counts=True); cnts=dict(zip(u.tolist(),cn.tolist()))
                nE=max(cnts.get(1345,0),1) if it else max(int(kE.sum()),1); tot=len(ids)
                Lz=lambda x: np.log2((4*tot+256)/(4*np.vectorize(lambda y:cnts.get(y,0))(x)+1)); sw=(kE==1)&(Lz(ids)+nbits+corrb>np.log2((4*tot+256)/(4*nE+1)))
            assert int(sw.sum())==prev['blocks'][bi]['E_switched']
            sym1,_,_=size_streams(np.where(sw,1345,ids),None); sym1=sym1.astype(np.int64)
            for k,(c,n) in zc.items(): R['size_symE|'+k]=cmap(sym1,c,n)
        out.append(R); print(name,bi,flush=True)
    json.dump(out,open(f'cmap_{name}.json','w'),indent=1)
