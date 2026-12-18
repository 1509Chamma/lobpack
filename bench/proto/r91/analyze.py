import sys, numpy as np, json
name=sys.argv[1]; R='/home/claude/bench/proto/r91/cache/'
m=np.load(R+f'{name}_models_reset1.npz'); kept=m['kept']; t=m['t'][kept]
lp=np.load(R+f'{name}_cost_r0.npy'); ids=np.load(R+f'{name}_ids_r0.npy'); assert len(lp)==kept.sum()
d=np.load(R+f'{name}.npz'); T=d['T']; per=d['nb']+d['na']; msg=np.repeat(np.arange(len(T)),per); blk=((T-T[0])//(600*10**9))[msg][kept]
j=m['f_histidx'][kept]; pres=m['f_present'][kept]; db=m['f_dist'][kept]; mix=m['b_MIXctx'][kept]; hr=m['b_histR'][kept]
hl=np.minimum(np.array([0]),0)  # placeholder
def kind(i): return np.where(i<832,'digits',np.where(i<960,'copy',np.where(i<1088,'dollar',np.where(i==1088,'samedollar',np.where(i<1344,'change',np.where(i==1344,'undo','other'))))))
kd=kind(ids)
n=len(lp); out={}
print(f'== {name}: kept sizes {n:,}; lobpack {lp.sum()/8/1000:.1f} KB = {lp.mean():.3f} bits/size; best adaptive mix {mix.sum()/8/1000:.1f} KB = {mix.mean():.3f} ({100*(1-mix.sum()/lp.sum()):.1f}% less)')
late=t>=300; print(f'   after the first 300 s ({late.sum():,} sizes): lobpack {lp[late].mean():.3f}, mix {mix[late].mean():.3f} bits/size ({100*(1-mix[late].sum()/lp[late].sum()):.1f}% less)')
print('   by history index (0 = same as the level\'s last size, 1 = the one before, 2 = the one before that, 3 = new), level present or not')
print('   %-14s %9s %6s %9s %9s %9s   lobpack kinds' % ('class','rows','share','lp b/row','mix b/row','saved KB'))
for pr in (1,0):
    for jj in (0,1,2,3):
        k=(j==jj)&(pres==pr)
        if k.sum()==0: continue
        ks,kc=np.unique(kd[k],return_counts=True); o=np.argsort(-kc)
        print('   %-14s %9d %5.1f%% %9.2f %9.2f %9.1f   %s'%(f'j={jj} pres={pr}',k.sum(),100*k.mean(),lp[k].mean(),mix[k].mean(),(lp[k].sum()-mix[k].sum())/8000,', '.join(f'{ks[x]} {100*kc[x]/k.sum():.0f}%' for x in o[:3])))
# static two-pass estimate: per block, the history index coded with an in-sample table per context, NEW rows at lobpack's own cost
def static(ctx, tab_bits=6):
    tot=0.
    for b in np.unique(blk):
        kb=blk==b; c=ctx[kb]; jj=j[kb]
        key=c*4+jj; u,cn=np.unique(key,return_counts=True); cu=u//4
        nc=np.bincount(np.searchsorted(np.unique(cu),cu),weights=cn); ctot=nc[np.searchsorted(np.unique(cu),cu)]
        tot+=-(cn*np.log2(cn/ctot)).sum()+tab_bits*len(u)
        tot+=lp[kb][jj==3].sum()
    return tot
ctxs={'none':np.zeros(n,np.int64),'present':pres,'dist bucket':db+1,'present x dist':pres*16+db+1}
print('   static two-pass (per-block tables, 6 bits per table entry), history index j in {0,1,2,new}, new sizes at lobpack\'s cost:')
for k,c in ctxs.items():
    s=static(c); print('     context %-15s %9.1f KB = %.3f bits/size (%.1f%% less than lobpack)'%(k,s/8000,s/n,100*(1-s/lp.sum())))
# a static coder that only adds j=0 and j=2 rows to lobpack (all other rows unchanged): cost = lobpack, but rows with j in {0,2} cost the in-sample code of their class
print('   in-sample entropy of j: ', ' '.join(f'{x}:{(j==x).mean():.3f}' for x in range(4)))
