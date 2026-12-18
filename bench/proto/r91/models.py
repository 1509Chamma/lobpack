"""Adaptive (sequential, honest) models of each kept row's exact size. Every model gives P(x) before seeing x and then updates;
bits = -log2 P. Every model is a proper distribution over the positive integers (escapes end in a base code), so a mixture of
them is too. Models reset at each 600 s block (as lobpack's blocks) unless RESET=0."""
import sys, os, math, heapq, numpy as np
LOG2=math.log2
name=sys.argv[1]; RESET=int(os.environ.get('RESET','1'))
d=np.load(f'/home/claude/bench/proto/r91/cache/{name}.npz'); T,nb,na,P,q=d['T'],d['nb'],d['na'],d['P'],d['q']
nrow=len(P); per=nb+na; msg=np.repeat(np.arange(len(T)),per); J0=np.r_[0,np.cumsum(per)][:-1]
isbid=(np.arange(nrow)-J0[msg])<nb[msg]
blk=((T-T[0])//(600*10**9))[msg]; t_s=((T-T[0])/1e9)[msg]

def tz_z(x):
    tz=0
    while x%10==0 and tz<12: x//=10; tz+=1
    return tz, x.bit_length()
class KT:      # adaptive counts over a small fixed alphabet, KT (add 1/2)
    __slots__=('c','n','a')
    def __init__(s,a): s.c={}; s.n=0.; s.a=a
    def p(s,y): return (s.c.get(y,0)+0.5)/(s.n+0.5*s.a)
    def up(s,y): s.c[y]=s.c.get(y,0)+1; s.n+=1
class PPM:     # PPMC over an open alphabet: escape d/(n+d) -> fallback
    __slots__=('c','n')
    def __init__(s): s.c={}; s.n=0
    def p(s,y,pf):
        n=s.n
        if n==0: return pf()
        c=s.c.get(y,0); dd=len(s.c)
        return c/(n+dd) if c else dd/(n+dd)*pf()
    def up(s,y): s.c[y]=s.c.get(y,0)+1; s.n+=1
def table(): return {}
def get(tb,k,f):
    m=tb.get(k)
    if m is None: m=tb[k]=f()
    return m
NAMES=['base','G','level','trans1','trans2','hist','delta','recent','dist','tzctx','histR','ord','histO','recentF','MIX','MIXctx']
bits={k:np.zeros(nrow) for k in NAMES}; kept=np.zeros(nrow,bool); feats={k:np.full(nrow,-9,np.int64) for k in ('histidx','dist','present','recidx','hlen')}
NB=741
def state():
    S=dict(base=KT(NB), G=PPM(), lvl=table(), tr1=table(), tr2=table(), hist=table(), dlt=PPM(), dbase=KT(64), rec=table(), dist=table(), tzc=table(), histR=table(), oc=table(), osg=table(), omtf=table(), omtfl=[], oppm=PPM(), obase=KT(NB), O={}, histO=table(), fen=[0]*(nrow+1), last={}, rF=table(), rFb=table(),
           mtf=[], H={}, w=None, wc={})
    return S
book=({},{}); heaps=([],[])      # bids: heap of -price; asks: heap of price
def best(side):
    hp=heaps[side]; bk=book[side]
    while hp:
        p=-hp[0] if side==0 else hp[0]
        if bk.get(p,0)>0: return p
        heapq.heappop(hp)
    return None
def dbucket(dt):
    if dt is None: return 9
    if dt<0: return -1
    if dt<3: return dt
    return 2+int(dt).bit_length()      # 3-4 ->4, 5-8 ->5 ...
    
S=state(); cur=-1; M=len(NAMES)-3; ALPHA=1e-3
for i in range(nrow):
    if RESET and blk[i]!=cur: S=state(); cur=blk[i]
    elif cur<0: cur=blk[i]
    side=0 if isbid[i] else 1; p=int(P[i]); x=int(q[i]); bk=book[side]
    if x==0:
        bk[p]=0; continue
    kept[i]=True
    b=best(side); dt=None if b is None else ((b-p) if side==0 else (p-b)); db=dbucket(dt)
    key=(side,p); H=S['H'].get(key); h=H if H is not None else []
    present=1 if bk.get(p,0)>0 else 0; h1=h[0] if h else None; h2=h[1] if len(h)>1 else None
    feats['dist'][i]=db; feats['present'][i]=present
    # base: (tz,z) joint adaptive + z-1 raw bits
    tz,z=tz_z(x); bsym=tz*64+z; base=S['base']
    pb=base.p(bsym)*2.0**-(z-1)
    G=S['G']; pG=G.p(x,lambda:pb)
    fG=lambda:pG
    # level: all past sizes at this price
    lv=get(S['lvl'],key,PPM); pl=lv.p(x,fG)
    # transition from previous size at this level (global table keyed by h1), and by (h1,h2)
    if h1 is not None:
        t1=get(S['tr1'],h1,PPM); pt1=t1.p(x,fG)
        t2=get(S['tr2'],(h1,h2),PPM); pt2=t2.p(x,lambda:pt1)
    else: t1=t2=None; pt1=pt2=pG
    # delta from the level's previous size (zigzag), base on its bit length
    if h1 is not None:
        dd=x-h1; zz=(dd<<1)^(dd>>63) if dd<0 else dd<<1; zb=zz.bit_length()
        pdb=S['dbase'].p(zb)*2.0**-max(zb-1,0); pdl=S['dlt'].p(zz,lambda:pdb)
    else: pdl=pG
    # recency: position among recent distinct sizes, any price (MTF of 64), context side
    mtf=S['mtf']
    try: ri=mtf.index(x)
    except ValueError: ri=64
    feats['recidx'][i]=ri
    rk=get(S['rec'],side,lambda:KT(65)); prc=rk.p(ri)*(1.0 if ri<64 else pG)
    # dist: exact size given distance bucket from the best price, escape to G
    dm=get(S['dist'],(side,db),PPM); pdist=dm.p(x,fG)
    # tz context: base (tz,z) conditioned on tz of previous size at the level, then exact value G-style per ctx
    tzk=tz_z(h1)[0] if h1 is not None else -1
    tb=get(S['tzc'],tzk,lambda:KT(NB)); ptz=tb.p(bsym)*2.0**-(z-1)
    # history candidates: index among the level's last 3 distinct sizes, else NEW -> delta model (or recency model)
    try: j=h.index(x) if h else 3
    except ValueError: j=3
    feats['histidx'][i]=j
    hk=(present,min(len(h),3),db); hm=get(S['hist'],hk,lambda:KT(4)); ph=hm.p(j)*(1.0 if j<3 else pdl)
    hR=get(S['histR'],hk,lambda:KT(4)); pR=hR.p(j)*(1.0 if j<3 else 0.5*pdl+0.5*prc)
    # order model: the level's change is an order size; v = change if the level is present, else the new size.
    # 1) -v among this level's recent added orders (a cancel of one of them), 2) |v| among recent order sizes (any price), 3) exact, 4) digits base
    v=(x-h1) if (present and h1 is not None) else x; av=abs(v); neg=1 if v<0 else 0
    Ol=S['O'].get(key,[])
    try: oi=Ol.index(-v) if v<0 else 4
    except ValueError: oi=4
    oi=min(oi,4)
    okk=(present,min(len(Ol),4)); ocm=get(S['oc'],okk,lambda:KT(5)); po1=ocm.p(oi)
    if oi<4: po=po1
    else:
        sg=get(S['osg'],present,lambda:KT(2)); psg=sg.p(neg) if present else 1.0
        om=S['omtfl']
        try: mi=om.index(av)
        except ValueError: mi=64
        omk=get(S['omtf'],present,lambda:KT(65)); pm=omk.p(mi)
        if mi<64: po=po1*psg*pm
        else:
            tz2,z2=tz_z(av); bs2=tz2*64+z2; pob=S['obase'].p(bs2)*2.0**-(z2-1)
            po=po1*psg*pm*S['oppm'].p(av,lambda:pob)
    hO=get(S['histO'],hk,lambda:KT(4)); pO=hO.p(j)*(1.0 if j<3 else po)
    # recency rank of x among all distinct sizes seen in the block (Fenwick tree over rows of last occurrence), binned like lobpack's bin code
    fen=S['fen']; lx=S['last'].get(x)
    if lx is None: rr=-1
    else:
        a=0; ii=i
        while ii>0: a+=fen[ii]; ii-=ii&-ii
        b2=0; ii=lx+1
        while ii>0: b2+=fen[ii]; ii-=ii&-ii
        rr=a-b2      # distinct values seen after x's last occurrence
    feats['hlen'][i]=min(len(h),3)
    if rr<0: rsym=255; rraw=0; 
    else:
        u=rr+1; bb=u.bit_length()-1; rsym=bb if bb<2 else 4*bb+((u>>(bb-2))&3); rraw=0 if bb<2 else bb-2
    rFm=get(S['rF'],present,lambda:KT(256)); prF=rFm.p(rsym)*2.0**-rraw*(pG if rr<0 else 1.0)
    ps=[pb,pG,pl,pt1,pt2,ph,pdl,prc,pdist,ptz,pR,po,pO,prF]
    for k,vv in zip(NAMES,ps): bits[k][i]=-LOG2(max(vv,1e-300))
    # mixtures: global weights, and weights per context (present, history length, dist bucket)
    for wn,wk in (('MIX',None),('MIXctx',hk)):
        W=S['wc'].get((wn,wk))
        if W is None: W=S['wc'][(wn,wk)]=[1.0/M]*M
        mp=sum(a*c for a,c in zip(W,ps)); bits[wn][i]=-LOG2(max(mp,1e-300))
        nw=[a*c/mp for a,c in zip(W,ps)]; s_=sum(nw); S['wc'][(wn,wk)]=[(1-ALPHA)*a/s_+ALPHA/M for a in nw]
    # updates
    base.up(bsym); G.up(x); lv.up(x)
    if t1 is not None: t1.up(x); t2.up(x)
    if h1 is not None: S['dlt'].up(zz); S['dbase'].up(zb)
    ocm.up(oi); hO.up(j)
    if oi==4:
        if present: sg.up(neg)
        omk.up(mi)
        if mi<64: om.pop(mi)
        else: S['oppm'].up(av); S['obase'].up(bs2)
        om.insert(0,av); del om[64:]
    if v>0: Ol.insert(0,v); del Ol[4:]
    elif oi<4: Ol.pop(oi)
    S['O'][key]=Ol
    rFm.up(rsym)
    if lx is not None:
        ii=lx+1
        while ii<=nrow: fen[ii]-=1; ii+=ii&-ii
    ii=i+1
    while ii<=nrow: fen[ii]+=1; ii+=ii&-ii
    S['last'][x]=i
    rk.up(ri); dm.up(x); tb.up(bsym); hm.up(j); hR.up(j)
    if ri<64: mtf.pop(ri)
    mtf.insert(0,x); 
    if len(mtf)>64: mtf.pop()
    if j<3: h.pop(j)
    h.insert(0,x); del h[3:]
    S['H'][key]=h
    if bk.get(p,0)<=0: heapq.heappush(heaps[side],-p if side==0 else p)
    bk[p]=x
np.savez(f'/home/claude/bench/proto/r91/cache/{name}_models_reset{RESET}.npz',kept=kept,t=t_s,**{'b_'+k:v for k,v in bits.items()},**{'f_'+k:v for k,v in feats.items()})
n=kept.sum()
print(name,'reset',RESET,'kept',n)
for k in NAMES: print('  %-8s %.3f bits/size'%(k,bits[k][kept].sum()/n))
