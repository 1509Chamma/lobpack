"""baseline check: write with obf6, parse, reproduce price symbols and size ids, check sizes, re-code streams."""
import sys, time, numpy as np, json
sys.path.insert(0,'/home/claude/bench/proto/r97')
from core import *
name=sys.argv[1]; t0=time.time()
T,ex,nb,na,P,q=load(name); st={}
buf=obf6.write(T,ex,nb,na,P,q,stats=st)
blocks=parse(buf); cut,J=block_cuts(T,nb,na); assert len(blocks)==len(cut)-1
recode={k:0 for k in NAMES}; bad_p=0; bad_s=0; chk=0
for bi,B in enumerate(blocks):
    a,b=cut[bi],cut[bi+1]; j0,j1=J[a],J[b]
    r=rows_pass(nb[a:b].astype(np.int64),na[a:b].astype(np.int64),P[j0:j1],q[j0:j1])
    side,t_,cnt,rm,psym,pnb,prm,msg=r[:8]
    S=B['S']
    f=t_==0
    bad_p+=int((psym[f]!=S[IDX['pos_first']]).sum()) if f.sum()==len(S[IDX['pos_first']]) else 10**9
    bad_p+=int((psym[~f]!=S[IDX['pos']]).sum()) if (~f).sum()==len(S[IDX['pos']]) else 10**9
    ids=size_ids(S); qk=q[j0:j1][q[j0:j1]>0]
    bd,ck,off,nbits=size_check(ids,S[IDX['bits_size']],qk,r[15],r[16]); bad_s+=bd; chk+=ck
    assert nbits.sum()<=8*len(S[IDX['bits_size']])
    sym,dic,esc=size_streams(ids,None)
    assert np.array_equal(sym,S[IDX['size_sym']]) and np.array_equal(dic,S[IDX['dictionary']]) and np.array_equal(esc,S[IDX['escapes']])
    for i,k in enumerate(NAMES): recode[k]+=enc_len(S[i])
print(name,'file',len(buf),'price sym mismatches',bad_p,'size mismatches',bad_s,'of',chk,'checked kept',len(q[q>0]))
for k in NAMES:
    if st[k]: print('  %-16s lobpack %9d  recoded %9d  %+.3f%%'%(k,st[k],recode[k],100*(recode[k]/st[k]-1)))
print('time %.1fs'%(time.time()-t0))
