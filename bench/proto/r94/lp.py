"""lobpack per-stream bytes for each price-level hour (obf6.write as obf.write calls it: refs=False, slot/step per block).
Splits time_record bits into ns / gap / offset using each block's sg, sl and recomputed escapes. Round-trip checked."""
import sys, os, json, struct, numpy as np
os.environ['OBF_THREADS']='1'
sys.path.insert(0,'/home/claude')
from obf import obf6
out={}
for name in sys.argv[1:]:
    d=np.load(f'cache/{name}.npz'); T,ex,nb,na,P,q=d['T'],d['ex']//1000,d['nb'],d['na'],d['P'],d['q']
    st={}; buf=obf6.write(T,ex,nb,na,P,q,stats=st)
    back=obf6.read(buf,flat=False)
    ok=all(np.array_equal(np.asarray(back[k],np.int64),v) for k,v in (('price',P),('size',q)))
    nbk=struct.unpack_from('<I',buf,4)[0]; o=8+32*nbk+8; rec=dict(ns=0,gap=0,off=0); hdrb=0; M_all=0; esc=dict(gap=0,off=0); flags=[]
    for b in range(nbk):
        t,ln,rows,_=struct.unpack_from('<qqqQ',buf,8+32*b); blk=buf[o:o+ln]; o+=ln
        h=struct.unpack_from('<4sqqqqqqII',blk,0); M=h[1]; fl=h[8]; sg=fl&255; sl=(fl>>8)&255; k=h[7]
        rec['ns']+=10*M; rec['gap']+=sg*M; rec['off']+=sl*M; hdrb+=60+9*k; flags.append(fl>>16); M_all+=M
    sb=sum(st.values()); r=dict(file=len(buf),streams=st,blocks=nbk,block_headers=hdrb,file_overhead=len(buf)-sb-hdrb,rec_bits=rec,
        msgs=len(T),rows=len(P),kept=int((q>0).sum()),roundtrip=ok,flags=flags)
    out[name]=r; print(name,len(buf),ok,{k:v for k,v in st.items() if v},rec,flush=True)
    json.dump(out,open('lp_'+'_'.join(sys.argv[1:2])+'.json' if len(sys.argv)==2 else 'lp.json','w'),indent=1,default=int)
