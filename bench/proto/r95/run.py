"""r95 driver: archive-profile prototype (libarc.so) on one DEV price-level hour (arrays from harness.tables, cached by r94's
prep.py: prices and sizes divided by their common divisor, as obf.write does). Per 600 s block (lobpack's cut): encode
price+size streams with the adaptive coder, decode them back (needs only nb/na per message, which lobpack's own streams
carry), check exactness. lobpack's bytes per stream from obf6.write(..., stats=st) on the same arrays.
usage: python3 run.py NAME FLAGS [REPS]   (FLAGS bit0 mix, bit1 two streams)"""
import sys, os, json, time, ctypes as ct, numpy as np
os.environ['OBF_THREADS']='1'
sys.path.insert(0,'/home/claude')
from obf import obf6
name=sys.argv[1]; base=int(sys.argv[2]); reps=int(sys.argv[3]) if len(sys.argv)>3 else 1
CANDS=[base|c for c in (0,16,64,80)] if len(sys.argv)<=4 else [base|int(c) for c in sys.argv[4].split(',')]
flags=base
L=ct.CDLL('/home/claude/bench/proto/r95/libarc.so')
L.arc_code.restype=ct.c_long
L.arc_code.argtypes=[ct.c_int,ct.c_long,ct.c_void_p,ct.c_void_p,ct.c_void_p,ct.c_void_p,ct.c_void_p,ct.c_long,ct.c_long,ct.c_int,ct.c_void_p]
d=np.load(f'/home/claude/bench/proto/r94/cache/{name}.npz'); T,ex,nb,na,P,q=d['T'],d['ex']//1000,d['nb'],d['na'],d['P'],d['q']
nb32=np.ascontiguousarray(nb,np.uint32); na32=np.ascontiguousarray(na,np.uint32); P=np.ascontiguousarray(P,np.int64); q=np.ascontiguousarray(q,np.int64)
CH=int(os.environ.get("CHUNK","600")); c=(T-T[0])//(CH*10**9); cut=np.r_[0,np.flatnonzero(np.diff(c))+1,len(T)]; J=np.r_[0,np.cumsum(nb+na)]
blocks=[]; tot=0; ok=True; te=0.0; td=0.0
for b in range(len(cut)-1):
    m0,m1=cut[b],cut[b+1]; j0,j1=J[m0],J[m1]; M=m1-m0; n=j1-j0
    nbb=nb32[m0:m1].copy(); nab=na32[m0:m1].copy(); Pb=P[j0:j1].copy(); qb=q[j0:j1].copy()
    cap=n*16+4096; buf=np.zeros(cap,np.uint8); part=np.zeros(3,np.int64)
    best_e=1e30; best_d=1e30; tsel=time.perf_counter(); bestc=None
    for fc in CANDS:
        lnc=L.arc_code(0,M,nbb.ctypes.data,nab.ctypes.data,Pb.ctypes.data,qb.ctypes.data,buf.ctypes.data,cap,0,fc,part.ctypes.data)
        if bestc is None or lnc<bestc[1]: bestc=(fc,lnc)
    tsel=time.perf_counter()-tsel; fl=bestc[0]
    for r in range(reps):
        t0=time.perf_counter(); ln=L.arc_code(0,M,nbb.ctypes.data,nab.ctypes.data,Pb.ctypes.data,qb.ctypes.data,buf.ctypes.data,cap,0,fl,part.ctypes.data); t1=time.perf_counter()
        best_e=min(best_e,t1-t0)
        P2=np.zeros(n,np.int64); q2=qb.copy() if (fl&128) else np.zeros(n,np.int64)
        t0=time.perf_counter(); L.arc_code(1,M,nbb.ctypes.data,nab.ctypes.data,P2.ctypes.data,q2.ctypes.data,buf.ctypes.data,cap,ln,fl,None); t1=time.perf_counter()
        best_d=min(best_d,t1-t0)
    assert ln<=cap
    good=bool(np.array_equal(P2,Pb) and np.array_equal(q2,qb)); ok&=good
    if not good:
        bad=np.flatnonzero((P2!=Pb)|(q2!=qb)); print('MISMATCH block',b,'first bad row',bad[0],'of',n,Pb[bad[0]],P2[bad[0]],qb[bad[0]],q2[bad[0]],flush=True)
    blocks.append(dict(rows=int(n),msgs=int(M),bytes=int(ln),price_bytes=int(part[0]),size_bytes=int(part[1]),walk_steps=int(part[2]),enc_s=best_e,dec_s=best_d,select_s=tsel,flags=fl,exact=good))
    ln+=1
    tot+=ln; te+=best_e; td+=best_d
st={}; buf=obf6.write(T,ex,nb,na,P,q,stats=st)
lp_read=1e30
for r in range(3):
    t0=time.perf_counter(); back=obf6.read(buf,flat=False); lp_read=min(lp_read,time.perf_counter()-t0)
assert np.array_equal(np.asarray(back['price'],np.int64),P) and np.array_equal(np.asarray(back['size'],np.int64),q)
PRICE=['pos_first','pos','ref_bin','bits_first','bits_pos','bits_ref']; SIZE=['size_sym','dollar_corr','samedollar_corr','escapes','dictionary','samedollar_row','bits_size']
lp=dict(file=len(buf),price=sum(st[k] for k in PRICE),size=sum(st[k] for k in SIZE)); lp['other']=lp['file']-lp['price']-lp['size']
nrow=len(P); kept=int((q>0).sum())
res=dict(name=name,flags=flags,rows=nrow,kept=kept,blocks=blocks,exact=ok,arc_bytes=tot,arc_price=sum(b['price_bytes'] for b in blocks),arc_size=sum(b['size_bytes'] for b in blocks),
         lobpack=lp,archive_file=lp['other']+tot+8*len(blocks),block_flags=[b['flags'] for b in blocks],enc_ns_row=te/nrow*1e9,select_ns_row=sum(b['select_s'] for b in blocks)/nrow*1e9,dec_ns_row=td/nrow*1e9,load=os.getloadavg(),lobpack_read_ns_row=lp_read/len(P)*1e9)
print(json.dumps({k:v for k,v in res.items() if k!='blocks'}),flush=True)
json.dump(res,open(f'/home/claude/bench/proto/r95/res_{name}_b{base}{"_c"+str(CH) if CH!=600 else ""}.json','w'),indent=1)
