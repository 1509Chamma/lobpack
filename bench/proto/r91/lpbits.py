"""lobpack's size bits per kept row, split by size kind. Encodes with obf6.write (as obf.write: refs=False, slot=None) and parses
each block's size streams to recover every kept row's size id."""
import sys, os, json, struct, numpy as np
os.environ['OBF_THREADS']='1'
sys.path.insert(0,'/home/claude')
from obf import obf6
L=obf6.L
NAMES=obf6.NAMES; SZ=['size_sym','dollar_corr','samedollar_corr','escapes','dictionary','samedollar_row','bits_size']
def nbt(bin): b=bin>>2; return 0 if b<2 else b-2
def kind_bits(i):
    if i<832: return 'digits', (i&63)-1
    if i<960: return 'copy', nbt(i-832)
    if i<1088: return 'dollar', nbt(i-960)
    if i==1088: return 'samedollar', 0
    if i<1344: return 'change', nbt(i-1216)
    if i==1344: return 'undo', 0
    return 'other',0
def parts(blk):
    hdr=struct.unpack_from('<4sqqqqqqII',blk,0); k=hdr[7]; o=60; meta=[struct.unpack_from('<BII',blk,o+9*j) for j in range(k)]; o+=9*k; res=[]
    for f,ln,raw in meta:
        y=blk[o:o+ln]; o+=ln
        if f==0: res.append((bytes(y),ln))
        elif f==3: res.append((bytes(y[:1])*raw,ln))
        else:
            src=np.zeros(ln+64,np.uint8); src[:ln]=np.frombuffer(y,np.uint8); dst=np.zeros(raw+64,np.uint8)
            n=L.huf_dec_n(src.ctypes.data_as(obf6.ct.c_void_p),obf6.l_(ln),dst.ctypes.data_as(obf6.ct.c_void_p),obf6.l_(raw)); assert n>=0
            res.append((dst[:raw].tobytes(),ln))
    return hdr,res
def run(name, slot=None, refs=False):
    d=np.load(f'/home/claude/bench/proto/r91/cache/{name}.npz')
    T,ex,nb,na,P,q=d['T'],d['ex']//1000,d['nb'],d['na'],d['P'],d['q']
    st={}; buf=obf6.write(T,ex,nb,na,P,q,stats=st,slot=slot,refs=refs)
    back=obf6.read(buf,flat=False); assert np.array_equal(np.asarray(back['size'],np.int64),q) and np.array_equal(np.asarray(back['price'],np.int64),P)
    nbk=struct.unpack_from('<I',buf,4)[0]; o=8+32*nbk+8; ids=[]; agg={}; costs=[]
    for b in range(nbk):
        t,ln,rows,_=struct.unpack_from('<qqqQ',buf,8+32*b); blk=buf[o:o+ln]; o+=ln
        hdr,ps=parts(blk); S={nm:ps[i] for i,nm in enumerate(NAMES)}
        sym=np.frombuffer(S['size_sym'][0],np.uint8); dic=np.frombuffer(S['dictionary'][0],'<u2'); esc=np.frombuffer(S['escapes'][0],'<u2')
        idv=np.empty(len(sym),np.int64); e=sym==255; idv[~e]=dic[sym[~e]]; idv[e]=esc[:e.sum()]
        ids.append(idv)
        # attribute bytes: symbol stream by -log2 p within the block (scaled to the stream's real bytes), raw bits exact
        c=np.bincount(sym,minlength=256); p=c/len(sym); cl=-np.log2(p[sym]); cl*= S['size_sym'][1]*8/cl.sum() if cl.sum()>0 else 0
        kb=[kind_bits(int(i)) for i in idv]; kinds=np.array([k for k,_ in kb]); raw=np.array([x for _,x in kb],float)
        escb=np.zeros(len(sym)); 
        if e.any(): escb[e]=S['escapes'][1]*8/e.sum()
        extra={'dollar':S['dollar_corr'][1]*8,'samedollar':(S['samedollar_corr'][1]+S['samedollar_row'][1])*8}
        rc=cl+escb+raw+S['dictionary'][1]*8/len(sym)
        for k,v in extra.items():
            mk=kinds==k
            if mk.any(): rc[mk]+=v/mk.sum()
        costs.append(rc)
        for k in set(kinds):
            mk=kinds==k; a=agg.setdefault(k,[0,0.,0.,0.]); a[0]+=mk.sum(); a[1]+=cl[mk].sum()+escb[mk].sum(); a[2]+=raw[mk].sum(); a[3]+=extra.get(k,0)
        agg.setdefault('_dict',[0,0.,0.,0.])[1]+=S['dictionary'][1]*8
        rawtot=sum(x for _,x in kb); assert abs(rawtot-len(S['bits_size'][0])*8)<8 or S['bits_size'][1]*8>=rawtot-8, (rawtot,len(S['bits_size'][0]))
    sizebytes=sum(st[k] for k in SZ)
    c=np.concatenate(costs); print('  per-row cost total vs streams: %.4f'%(c.sum()/(sizebytes*8)))
    return dict(file=len(buf),size_bytes=sizebytes,stats=st,kept=int((q>0).sum()),kinds={k:[int(v[0]),v[1]+v[2]+v[3]] for k,v in agg.items()}),np.concatenate(ids),c
if __name__=='__main__':
    out={}
    for name in sys.argv[1:]:
        for refs in (False,True):
            slot=None; r,ids,c=run(name,None,refs); out[f'{name}|refs={refs}']=r
            np.save(f'/home/claude/bench/proto/r91/cache/{name}_ids_r{int(refs)}.npy',ids); np.save(f'/home/claude/bench/proto/r91/cache/{name}_cost_r{int(refs)}.npy',c)
            print(name,'refs',refs,'file',r['file'],'size bytes',r['size_bytes'],'bits/kept size %.3f'%(r['size_bytes']*8/r['kept']))
            for k,(n,b) in sorted(r['kinds'].items()): print('   %-11s rows %9d  bits %12.0f  per row %.2f'%(k,n,b,b/max(n,1)))
    json.dump(out,open('/home/claude/bench/proto/r91/lpbits.json','w'),indent=1,default=float)
