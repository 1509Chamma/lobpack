"""per block: real bytes of each stream under each candidate context split (lobpack's huf_enc per sub-stream, +9 B per extra stream),
and the 'second size before' kind (id 1345) in slot blocks. Writes res_<hour>.json."""
import sys, os, time, json, numpy as np
sys.path.insert(0,'/home/claude/bench/proto/r97')
from core import *
name=sys.argv[1]; t0=time.time()
T,ex,nb,na,P,q=load(name); st={}
SLOT=os.environ.get('SLOT')=='1'
buf=obf6.write(T,ex,nb,na,P,q,stats=st,slot=True if SLOT else None)
blocks=parse(buf); cut,J=block_cuts(T,nb,na)
SZS=['size_sym','dictionary','escapes','bits_size','dollar_corr','samedollar_corr','samedollar_row']
res=dict(name=name,file=len(buf),stats=st,rows=int(len(P)),kept=int((q>0).sum()),msgs=int(len(T)),blocks=[])
def ctxcost(sym,ctxs):
    return {k:split_cost(sym,c.astype(np.int64),int(c.max())+1 if len(c) else 1) for k,c in ctxs.items()}
for bi,B in enumerate(blocks):
    a,b=cut[bi],cut[bi+1]; j0,j1=J[a],J[b]; S=B['S']
    nbm=nb[a:b].astype(np.int64); nam=na[a:b].astype(np.int64)
    side,t_,cnt,rm,psym,pnb,prm,msg,kA,kB,kR,kJ,kH,kE,kRow,kS1,kS2=rows_pass(nbm,nam,P[j0:j1],q[j0:j1])
    f=t_==0; o=~f; R=dict(blen=int(B['blen']),rows=int(j1-j0),kept=int(len(kA)),msgs=int(b-a),flags=int(B['flags']))
    # ---- prices, other rows (stream pos)
    so=S[IDX['pos']]; fidx=np.flatnonzero(f); fro=rm[fidx[np.searchsorted(fidx,np.flatnonzero(o),side='right')-1]].astype(np.int64); to=t_[o]; co=cnt[o]; ro=prm[o]; sdo=side[o]
    t2=np.minimum(to,2)-1; t3=np.minimum(to,3)-1; last=(to==co-1).astype(np.int64); rem=np.minimum(co-1-to,2)
    R['pos']=ctxcost(so,{'none':np.zeros(len(so),np.int64),'t2':t2,'t3':t3,'prevrm':ro,'t2_prevrm':t2*2+ro,'t3_prevrm':t3*2+ro,
        'remaining3':rem,'t2_last':t2*2+last,'t3_remaining3':t3*3+rem,'t4':np.minimum(to,4)-1,'t4_rem3':(np.minimum(to,4)-1)*3+rem,'t3_rem3_prevrm':(t3*3+rem)*2+ro,'firstrm':fro,'t3_firstrm':t3*2+fro,'t3_rem3_firstrm':(t3*3+rem)*2+fro,'t3_prevrm_firstrm':(t3*2+ro)*2+fro,'side':sdo,'t3_side':t3*2+sdo,'t2_last_side':(t2*2+last)*2+sdo})
    # ---- prices, first rows (stream pos_first)
    sf=S[IDX['pos_first']]; cf=cnt[f]; rf=prm[f]; sdf=side[f]; c1=(cf>1).astype(np.int64); c3=np.minimum(cf,3)-1
    # other side present in this message (known from counts)
    mf=msg[f]; oth=np.where(sdf==1,nam[mf]>0,nbm[mf]>0).astype(np.int64)
    R['pos_first']=ctxcost(sf,{'none':np.zeros(len(sf),np.int64),'side':sdf,'cnt1':c1,'cnt3':c3,'side_cnt1':sdf*2+c1,'side_cnt3':sdf*3+c3,'prevrm':rf,'side_prevrm':sdf*2+rf,'side_cnt3_other':(sdf*3+c3)*2+oth})
    # ---- counts (nb, na symbol streams; per message)
    snb=S[IDX['nb']]; sna=S[IDX['na']]
    pnb_=np.r_[0,np.minimum(nbm[:-1],3)]; pna_=np.r_[0,np.minimum(nam[:-1],3)]; nb0=(nbm>0).astype(np.int64)
    R['nb']=ctxcost(snb,{'none':np.zeros(len(snb),np.int64),'prev4':pnb_,'prevna4':pna_})
    R['na']=ctxcost(sna,{'none':np.zeros(len(sna),np.int64),'prev4':pna_,'nbpos':nb0,'prev4_nbpos':pna_*2+nb0,'nb4':np.minimum(nbm,3)})
    # ---- sizes
    ids=size_ids(S); qk=q[j0:j1][q[j0:j1]>0]
    bd,ck,off,nbits=size_check(ids,S[IDX['bits_size']],qk,kS1,kS2); assert bd==0
    kt0=(t_[kRow]==0).astype(np.int64); kps=psym[kRow]>>1; kbin=np.where(kt0==1,0,np.where(kps==0,1,2)); ksd=side[kRow].astype(np.int64); kbin5=np.where(kt0==1,0,np.where(kps==0,1,np.where(kps==1,2,np.where(kps<=3,3,4)))); kprm=prm[kRow].astype(np.int64)
    A=kA.astype(np.int64); Bp=kB.astype(np.int64); AR=np.where(kA==0,0,np.where(kR==1,2,1)); H=kH.astype(np.int64); H2=(kH>=2).astype(np.int64)
    slotblk=bool(((ids>=1216)&(ids<=1344)).any()); R['slot']=slotblk
    def size_ctx():
        return {'none':np.zeros(len(ids),np.int64),'A':A,'B':Bp,'AR':AR,'t0':kt0,'bin3':kbin,'side':ksd,'H':H,'B_t0':Bp*2+kt0,'AR_t0':AR*2+kt0,
                'AR_bin3':AR*3+kbin,'B_H2':Bp*2+H2,'AR_H2':AR*2+H2,'AR_bin3_side':(AR*3+kbin)*2+ksd,'AR_bin5':AR*5+kbin5,'AR_bin3_H2':(AR*3+kbin)*2+H2,'AR_bin5_H2':(AR*5+kbin5)*2+H2,'AR_H':AR*4+H,'AR_bin3_H':(AR*3+kbin)*4+H,'AR_prm':AR*2+kprm,'AR_bin3_prm':(AR*3+kbin)*2+kprm}
    sym=S[IDX['size_sym']]
    R['size_sym']=ctxcost(sym,size_ctx())
    R['size_other']=sum(enc_len(S[IDX[k]]) for k in SZS[1:])
    R['kinds']={int(x):int(c) for x,c in zip(*np.unique(ids,return_counts=True)) if x in (1344,)}
    R['eligE']=int(kE.sum()); R['jcls']=np.bincount(kJ,minlength=4).tolist(); R['A_share']=float(A.mean()) if len(A) else 0; R['B_share']=float(Bp.mean()) if len(A) else 0
    # ---- new kind 1345 'second size before' (slot blocks only)
    if slotblk:
        isd=(ids>=960)&(ids<1088); iss=ids==1088
        corrb=np.where(isd,3.0,np.where(iss,11.0,0.0))
        sw=np.zeros(len(ids),bool)
        for it in range(3):
            ids1=np.where(sw,1345,ids); u,c=np.unique(ids1,return_counts=True); cnts=dict(zip(u.tolist(),c.tolist()))
            nE=max(cnts.get(1345,0),1) if it else max(int(kE.sum()),1); tot=len(ids)
            Lz=lambda x: np.log2((4*tot+256)/(4*np.vectorize(lambda y:cnts.get(y,0))(x)+1))
            cold=Lz(ids)+nbits+corrb; cnew=np.log2((4*tot+256)/(4*nE+1))
            sw=(kE==1)&(cnew<cold)
        ids1=np.where(sw,1345,ids)
        sym1,dic1,esc1=size_streams(ids1,None)
        assert np.array_equal(repack_bits(S[IDX['bits_size']],off,nbits,np.ones(len(ids),bool))[:len(S[IDX['bits_size']])],S[IDX['bits_size']])
        bz1=repack_bits(S[IDX['bits_size']],off,nbits,~sw)
        dsel=np.ones(int(isd.sum()),bool); dsel[np.flatnonzero(sw[isd])]=False
        ssel=np.ones(int(iss.sum()),bool); ssel[np.flatnonzero(sw[iss])]=False
        other1=enc_len(dic1)+enc_len(esc1)+enc_len(bz1)+enc_len(S[IDX['dollar_corr']][dsel])+enc_len(S[IDX['samedollar_corr']][ssel])+enc_len(S[IDX['samedollar_row']][ssel])
        R['E_switched']=int(sw.sum()); R['E_from']={str(k):int(v) for k,v in zip(*np.unique(np.where(ids>=1216,1216,np.where(ids>=832,832,0))[sw],return_counts=True))}
        R['size_sym_E']=ctxcost(sym1,size_ctx()); R['size_other_E']=other1
        R['size_check_bits']=[int(nbits.sum()),int(nbits[~sw].sum())]
    res['blocks'].append(R)
    print(name,'block',bi,'rows',R['rows'],'slot',slotblk,'E',R.get('E_switched'),'%.0fs'%(time.time()-t0),flush=True)
json.dump(res,open(f'/home/claude/bench/proto/r97/res_{name}'+('_slot' if SLOT else '')+'.json','w'),indent=1)
