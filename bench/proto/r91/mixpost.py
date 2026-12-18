"""Online mixtures (fixed-share Bayesian weights, one weight vector per context, reset per 600 s block) of chosen components,
including lobpack's own per-row code (2^-bits of its size code: its tables are sent in the block, so it is a valid code)."""
import sys, numpy as np, numba
R='/home/claude/bench/proto/r91/cache/'
@numba.njit(cache=True)
def mix(B,ctx,blk,alpha):
    n,K=B.shape; out=np.empty(n); W=np.full((4096,K),1.0/K); seen=np.zeros(4096,np.bool_); cur=-1
    for i in range(n):
        if blk[i]!=cur:
            cur=blk[i]; W[:,:]=1.0/K
        c=ctx[i]; p=np.exp2(-B[i]); w=W[c]; mp=(w*p).sum(); out[i]=-np.log2(mp)
        nw=w*p/mp; nw=nw/nw.sum(); W[c]=(1-alpha)*nw+alpha/K
    return out
name=sys.argv[1]
m=np.load(R+f'{name}_models_reset1.npz'); k=m['kept']; lp=np.load(R+f'{name}_cost_r0.npy')
d=np.load(R+f'{name}.npz'); T=d['T']; per=d['nb']+d['na']; msg=np.repeat(np.arange(len(T)),per); blk=((T-T[0])//(600*10**9))[msg][k].astype(np.int64)
pr=m['f_present'][k]; hl=m['f_hlen'][k]; db=m['f_dist'][k]+1
ctxs={'one':np.zeros(len(lp),np.int64),'present':pr.astype(np.int64),'present,hlen,dist':(pr*4+hl)*16+db}
B={nm[2:]:m[nm][k] for nm in m.files if nm.startswith('b_')}; B['lobpack']=lp
singles=['base','G','level','trans1','trans2','hist','delta','recent','dist','tzctx','histR','ord','histO','recentF']
sets={'all models':singles,'all models + lobpack':singles+['lobpack'],'lobpack + histR':['lobpack','histR'],
      'lobpack + histR + ord':['lobpack','histR','ord'],'lobpack + hist + level + trans1':['lobpack','hist','level','trans1'],
      'lobpack + histR + ord + level + trans1':['lobpack','histR','ord','level','trans1'],
      'lobpack + G':['lobpack','G']}
print(f'== {name}: lobpack {lp.mean():.3f} bits/size ({lp.sum()/8000:.1f} KB)')
res={}
for sn,comp in sets.items():
    X=np.ascontiguousarray(np.stack([B[c] for c in comp],1))
    for cn,cx in ctxs.items():
        if cn=='one' and sn not in ('all models + lobpack','lobpack + histR'): continue
        o=mix(X,cx,blk,1e-3); res[(sn,cn)]=o.mean()
        print('   %-42s weights by %-18s %7.3f bits/size  %9.1f KB  %+6.1f%%'%(sn,cn,o.mean(),o.sum()/8000,100*(o.sum()/lp.sum()-1)))
