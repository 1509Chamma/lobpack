import sys, os, json, numpy as np
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from models import ad3, static_cost, bin_arrays, ilog2
from book import run_book, lp_symbols
name=sys.argv[1]; d=np.load(f'cache/{name}.npz')
T,ex,nb,na,P,q=d['T'],d['ex']//1000,d['nb'].astype(np.int64),d['na'].astype(np.int64),d['P'],d['q']
M=len(T); n=len(P); E=6.0  # bits per static table entry, as r91
mblk=((T-T[0])//(600*10**9)).astype(np.int64)
R={}
def tot(x): return float(np.sum(x))
# ---------- counts per side
def cb(v): v=np.asarray(v); return np.where(v<8,v,np.minimum(8+np.floor(np.log2(np.maximum(v,1))).astype(np.int64)-3,15))
def csym(v):
    B,Rw=bin_arrays(np.maximum(v-64,0)); return np.where(v<64,v,64+B),np.where(v<64,0,Rw)
snb,rnb=csym(nb); sna,rna=csym(na)
pnb=np.r_[0,nb[:-1]]; pna=np.r_[0,na[:-1]]
K=256
c_nb0=ad3(np.zeros(M,np.int64),np.zeros(M,np.int64),snb,mblk,K,1,1,4.,4.,1<<16)+rnb
c_na0=ad3(np.zeros(M,np.int64),np.zeros(M,np.int64),sna,mblk,K,1,1,4.,4.,1<<16)+rna
c_nb=ad3(cb(pnb)*16+cb(pna),cb(pnb),snb,mblk,K,256,16,4.,4.,4096)+rnb
c_na=ad3(cb(nb)*16+cb(pna),cb(nb),sna,mblk,K,256,16,4.,4.,4096)+rna
R['counts']=dict(adaptive_order0=tot(c_nb0)+tot(c_na0),adaptive_ctx=tot(c_nb)+tot(c_na),
  static_1table=static_cost(np.zeros(M,np.int64),snb,mblk,1,K,E)+static_cost(np.zeros(M,np.int64),sna,mblk,1,K,E)+tot(rnb)+tot(rna),
  static_4tables=static_cost(np.minimum(cb(pnb),15)//4,snb,mblk,4,K,E)+static_cost(np.minimum(cb(nb),15)//4,sna,mblk,4,K,E)+tot(rnb)+tot(rna),
  frac_both_sides=float(((nb>0)&(na>0)).mean()),mean_rows=float((nb+na).mean()))
# ---------- times
us=T//1000; ns=T-us*1000
R['ns']=dict(adaptive_order0=tot(ad3(np.zeros(M,np.int64),np.zeros(M,np.int64),ns,mblk,1000,1,1,32.,64.,1<<20)),
  distinct=int(len(np.unique(ns))),share_mult10=float((ns%10==0).mean()))
gap=np.diff(us,prepend=us[0]).astype(np.int64)
# per block min gap removed as lobpack (g(0)=0)
for b in np.unique(mblk):
    k=np.flatnonzero(mblk==b); g=gap[k]; g[0]=0; mg=g[1:].min() if len(k)>1 else 0; g[1:]-=mg; gap[k]=g
gB,gR=bin_arrays(gap); pgB=np.r_[0,gB[:-1]]; ppgB=np.r_[0,0,gB[:-2]]
rows_prev=np.r_[0,(nb+na)[:-1]]; rb=np.minimum(np.floor(np.log2(np.maximum(rows_prev,1))).astype(np.int64),7)
KB=192
gap0=ad3(np.zeros(M,np.int64),np.zeros(M,np.int64),gB,mblk,KB,1,1,8.,8.,1<<16)+gR
gap1=ad3(pgB,np.zeros(M,np.int64),gB,mblk,KB,KB,1,8.,8.,4096)+gR
gap2=ad3(pgB*KB+np.minimum(ppgB,KB-1),pgB,gB,mblk,KB,KB*KB,KB,8.,8.,4096)+gR
gap3=ad3(pgB*8+rb,pgB,gB,mblk,KB,KB*8,KB,8.,8.,4096)+gR
# exchange time
eu=1000 if not (ex%1000).any() else 1
delay=(us-ex).astype(np.int64); dl=delay.copy()
for b in np.unique(mblk):
    k=np.flatnonzero(mblk==b); dl[k]-=dl[k].min()
lB,lR=bin_arrays(dl); plB=np.r_[0,lB[:-1]]
dd=np.diff(delay,prepend=delay[0]); zdd=(dd<<1)^(dd>>63); dB,dR=bin_arrays(zdd); pdB=np.r_[0,dB[:-1]]
stp=np.diff(ex,prepend=ex[0])//eu
for b in np.unique(mblk):
    k=np.flatnonzero(mblk==b); s_=stp[k]; s_[0]=0; s_[1:]-=s_[1:].min() if len(k)>1 else 0; stp[k]=s_
sB,sR=bin_arrays(stp); psB=np.r_[0,sB[:-1]]
off_l=ad3(plB,np.zeros(M,np.int64),lB,mblk,KB,KB,1,8.,8.,4096)+lR
off_dd=ad3(pdB,np.zeros(M,np.int64),dB,mblk,KB,KB,1,8.,8.,4096)+dR
off_dd2=ad3(pdB*KB+gB,pdB,dB,mblk,KB,KB*KB,KB,8.,8.,4096)+dR     # given this message's receive gap bin (coded first)
ex_st=ad3(psB,np.zeros(M,np.int64),sB,mblk,KB,KB,1,8.,8.,4096)+sR
gap_g_st=ad3(sB*KB+pgB,sB,gB,mblk,KB,KB*KB,KB,8.,8.,4096)+gR       # receive gap given exchange step (coded first)
R['times']=dict(gap_order0=tot(gap0),gap_prev=tot(gap1),gap_prev2=tot(gap2),gap_prev_rows=tot(gap3),
  off_delay_prev=tot(off_l),off_ddelay_prev=tot(off_dd),off_ddelay_prev_gap=tot(off_dd2),exstep_prev=tot(ex_st),gap_given_exstep=tot(gap_g_st),
  static_gap_1=static_cost(np.zeros(M,np.int64),gB,mblk,1,KB,E)+tot(gR),static_gap_4=static_cost(np.minimum(pgB//8,3),gB,mblk,4,KB,E)+tot(gR),
  static_gap_8=static_cost(np.minimum(pgB//6,7),gB,mblk,8,KB,E)+tot(gR),
  static_delay_1=static_cost(np.zeros(M,np.int64),lB,mblk,1,KB,E)+tot(lR),static_dd_1=static_cost(np.zeros(M,np.int64),dB,mblk,1,KB,E)+tot(dR),
  static_dd_4=static_cost(np.minimum(pdB//6,3),dB,mblk,4,KB,E)+tot(dR),static_exstep_1=static_cost(np.zeros(M,np.int64),sB,mblk,1,KB,E)+tot(sR),
  static_exstep_4=static_cost(np.minimum(psB//6,3),sB,mblk,4,KB,E)+tot(sR),eu=eu)
# ---------- prices
J0=np.r_[0,np.cumsum(nb+na)][:-1]; msg=np.repeat(np.arange(M),nb+na); pos=np.arange(n)-J0[msg]
side=(pos>=nb[msg]).astype(np.int64); first=((pos==0)&(nb[msg]>0))|(pos==nb[msg]); first=first&((nb+na)[msg]>pos); first=first.astype(np.int64)
ri=np.where(side==0,pos,pos-nb[msg])   # row index within side
blk=mblk[msg]
sym,raw=lp_symbols(side,first,P,q,blk)
Aval=np.where(side==0,-P,P).astype(np.int64)
idx=np.zeros(n,np.int64); U=[]
for s in (0,1):
    k=side==s; u,inv=np.unique(Aval[k],return_inverse=True); idx[k]=inv; U.append(len(u))
f=first==1; nf=~f
# plain adaptive model of lobpack's symbols
prev=np.r_[0,sym[:-1]]
pfs=np.zeros(n,np.int64)  # previous first-row symbol on this side
last=[0,0]
fi=np.flatnonzero(f); ps=np.zeros(len(fi),np.int64)
for j,i in enumerate(fi): ps[j]=last[side[i]]; last[side[i]]=sym[i]
K=256
cf=ad3(side[f]*32+np.minimum(ps>>1,15)*2+(ps&1),side[f],sym[f],blk[f],K,64,2,4.,8.,4096)+raw[f]
c1=(side[nf]*4+np.minimum(ri[nf],3))*32+np.minimum(prev[nf]>>1,15)*2+(prev[nf]&1)
cn=ad3(c1,side[nf]*4+np.minimum(ri[nf],3),sym[nf],blk[nf],K,8*32,8,4.,8.,4096)+raw[nf]
cf0=ad3(np.zeros(f.sum(),np.int64),np.zeros(f.sum(),np.int64),sym[f],blk[f],K,1,1,8.,8.,1<<16)+raw[f]
cn0=ad3(np.zeros(nf.sum(),np.int64),np.zeros(nf.sum(),np.int64),sym[nf],blk[nf],K,1,1,8.,8.,1<<16)+raw[nf]
st_lp=static_cost(np.zeros(f.sum(),np.int64),sym[f],blk[f],1,K,E)+static_cost(np.zeros(nf.sum(),np.int64),sym[nf],blk[nf],1,K,E)+tot(raw)
ctxs=np.minimum(ri[nf],3)-1+3*(prev[nf]&1)   # row index 1,2,3+ x previous row removed
st_lp6=static_cost(np.zeros(f.sum(),np.int64),sym[f],blk[f],1,K,E)+static_cost(ctxs,sym[nf],blk[nf],6,K,E)+tot(raw)
R['prices']=dict(first_rows=int(f.sum()),other_rows=int(nf.sum()),removed=int((q==0).sum()),
  lp_adapt0=tot(cf0)+tot(cn0),lp_adapt_ctx=tot(cf)+tot(cn),lp_adapt_first=tot(cf),lp_adapt_other=tot(cn),lp_static_1=st_lp,lp_static_ctx6=st_lp6,raw_bits=tot(raw))
for rb_ in (0,1):
    cost,kind,kk,off,ghosts=run_book(msg,side,first,Aval,idx,q,blk,U[0],U[1],rb_,4.0,4096)
    key='book_carry' if rb_==0 else 'book_reset'
    # static estimate of the rank code: symbol = (kind, bin(k) capped, removed) per first/other table; offsets by bin + raw
    kB,kR=bin_arrays(kk); ssym=(kind*64+np.minimum(kB,31))*2+(q==0); oo=off>=0; oB,oR=bin_arrays(np.maximum(off,0))
    st=static_cost(first,ssym,blk,2,640,E)+tot(kR)+static_cost(first[oo]*5+kind[oo],oB[oo],blk[oo],10,160,E)+tot(oR[oo])
    R['prices'][key]=dict(total=float(cost.sum()),walk=float(cost[:,0].sum()),offsets=float(cost[:,1].sum()),removed_flag=float(cost[:,2].sum()),
      first=float(cost[f].sum()),other=float(cost[nf].sum()),ghost_removals=int(ghosts),
      kinds={int(k):int((kind==k).sum()) for k in range(5)},mean_k_existing=float(kk[kind==2].mean()) if (kind==2).any() else 0,
      share_k0_existing=float((kk[kind==2]==0).mean()),static_rank_code=float(st))
    if rb_==0:
        lpc=np.empty(n); lpc[f]=cf0; lpc[nf]=cn0
        # sequential Bayesian mixture (fixed share 1e-3) of the book model and the lobpack-symbol adaptive model, weights per first/other
        bc=cost.sum(1); w=np.array([[0.5,0.5],[0.5,0.5]]); mix=0.0; cbk=-1
        lw=np.log2(w)
        from models import mix2
        mix=mix2(bc,lpc,first,blk)
        R['prices']['mix_book_lp']=float(mix)
        np.save(f'cache/{name}_pricecost.npy',np.c_[bc,lpc])
        # removal flag alone under lobpack-symbol model is folded in sym; report book model per kind
        R['prices'][key]['by_kind']={int(k):[int((kind==k).sum()),float(cost[kind==k].sum())] for k in range(5)}
R['n']=dict(msgs=M,rows=n,kept=int((q>0).sum()),U=U)
json.dump(R,open(f'res_{name}.json','w'),indent=1)
print(name,json.dumps(R)[:3000])
