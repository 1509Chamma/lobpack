"""Static two-pass estimate: per 600 s block, an in-sample code table over lobpack's own size ids (as its Huffman tables are),
with candidate kinds added. Rows whose size is a history candidate the codec lacks get a new raw-bit-free symbol. Table cost
6 bits per used entry per table. Compared like with like against the same estimate for today's ids."""
import sys, numpy as np
name=sys.argv[1]; R='/home/claude/bench/proto/r91/cache/'
m=np.load(R+f'{name}_models_reset1.npz'); kept=m['kept']
lp=np.load(R+f'{name}_cost_r0.npy'); ids=np.load(R+f'{name}_ids_r0.npy')
d=np.load(R+f'{name}.npz'); T=d['T']; per=d['nb']+d['na']; msg=np.repeat(np.arange(len(T)),per); blk=((T-T[0])//(600*10**9))[msg][kept]
j=m['f_histidx'][kept]; pres=m['f_present'][kept]; db=m['f_dist'][kept]
def nbt(b): b=b>>2; return np.where(b<2,0,b-2)
raw=np.select([ids<832,ids<960,ids<1088,ids==1088,ids<1344,ids==1344],[(ids&63)-1,nbt(ids-832),nbt(ids-960)+8,16,nbt(ids-1216),0],0).astype(float)
def est(sym,ctx,rawb):
    tot=0.
    for b in np.unique(blk):
        k=blk==b; s=sym[k]; c=ctx[k]; key=c*4096+s; u,cn=np.unique(key,return_counts=True); cu=u//4096
        uc,inv=np.unique(cu,return_inverse=True); nc=np.bincount(inv,weights=cn)[inv]
        tot+=-(cn*np.log2(cn/nc)).sum()+6*len(u)+rawb[k].sum()
    return tot
z=np.zeros(len(ids),np.int64); base=est(ids,z,raw)
print(f'== {name}: actual lobpack size bits {lp.sum()/8000:.1f} KB; in-sample estimate of the same ids {base/8000:.1f} KB')
rows=[('today: ids, one table',ids,z,raw)]
s2=ids.copy(); r2=raw.copy(); k2=(j==2); s2[k2]=1400; r2[k2]=0
rows.append(('+ second-before kind',s2,z,r2))
s3=s2.copy(); r3=r2.copy(); k0=(j==0); s3[k0]=1401; r3[k0]=0
rows.append(('+ second-before + same-as-last',s3,z,r3))
rows.append(('  same, tables by level present',s3,pres,r3))
dc=np.minimum(np.maximum(db,0),3)   # 0,1,2,3+ (better-than-best -> 0)
rows.append(('  same, tables by present x dist(4)',s3,pres*4+dc,r3))
rows.append(('today ids, tables by present',ids,pres,raw))
for nm,s,c,r in rows:
    e=est(s,c,r); print('   %-40s %9.1f KB  %6.3f bits/size  %+5.1f%% vs today-estimate'%(nm,e/8000,e/len(ids),100*(e/base-1)))
