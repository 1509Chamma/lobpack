"""Kraken level3 (per-order) recordings (JSON lines, one {"recv_ns":..,"msg":{..}} per line) <-> one file, byte for byte.
pack(text) -> file bytes;  unpack(file bytes) -> the recording's text again.
This is not the price-level format of level_blocks: the file has no blocks and its own section, KL31.
What it does: an order id is written once (10 bytes; it is random) and later events name the order by how many events ago it
was last seen; a price, quantity or timestamp that equals what is known about the order costs a flag; and the per-message CRC32
is recomputed from the order book the reader keeps (from the first snapshot line on) and stored only where that fails."""
import re, json, struct, zlib, bisect, base64, calendar, time, numpy as np, zstandard as zs
try:
    from .. import level_blocks
except ImportError:            # run from inside the folder, not as the installed package
    import level_blocks
L, p_, l_ = level_blocks.L, level_blocks.p_, level_blocks.l_
_TS=rb'(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)\.(\d{9})Z'
_UPD=re.compile(rb'\{"recv_ns":(\d{1,19}),"msg":\{"channel":"level3","type":"update","data":\[\{"checksum":(\d{1,10}),"symbol":"([^"\\]+)","timestamp":"'+_TS+rb'","bids":\[(.*)\],"asks":\[(.*)\]\}\]\}\}\n\Z')
_SNAP=re.compile(rb'\{"recv_ns":(\d{1,19}),"msg":\{"channel":"level3","type":"snapshot","data": \[\{"symbol":"([^"\\]+)","checksum":(\d{1,10}),"timestamp":"'+_TS+rb'","bids":\[(.*)\],"asks":\[(.*)\]\}\]\}\}\n\Z')
_BODY=rb'"order_id":"O([A-Z2-7]{5})-([A-Z2-7]{5})-([A-Z2-7]{6})","limit_price":(\d{1,10})\.(\d+),"order_qty":(\d{1,10})\.(\d+),"timestamp":"'+_TS+rb'"\}'
_EV=re.compile(rb'\{"event":"(add|delete|modify)",'+_BODY);_SEV=re.compile(rb'\{()'+_BODY)
_HB=re.compile(rb'\{"recv_ns":(\d{1,19}),"msg":\{"channel":"heartbeat"\}\}\n\Z')
_KIND={b'add':0,b'delete':1,b'modify':2,b'':3};_KNAME=['add','delete','modify']
def _ns(g):
    y,mo,d,h,mi,s,f=(int(x) for x in g)
    if not (1970<=y<2200 and 1<=mo<=12 and 1<=d<=31 and h<24 and mi<60 and s<60): return None
    t=calendar.timegm((y,mo,d,h,mi,s))
    return t*1000000000+f if time.gmtime(t)[:6]==(y,mo,d,h,mi,s) else None
_tc={}
def _tstr(ns):
    s=ns//1000000000;a=_tc.get(s)
    if a is None:
        if len(_tc)>50000: _tc.clear()
        a=_tc[s]=time.strftime('%Y-%m-%dT%H:%M:%S',time.gmtime(s))
    return '%s.%09dZ'%(a,ns%1000000000)
def _events(s,rx,dp,dq):
    """the events of one side as (kind, id, price, qty, ts) or None if the text is not exactly such events"""
    if not s: return []
    out=[];used=-1
    for m in rx.finditer(s):
        g=m.groups()
        if m.start()!=used+1 or len(g[5])!=dp or len(g[7])!=dq or (len(g[4])>1 and g[4][:1]==b'0') or (len(g[6])>1 and g[6][:1]==b'0'): return None
        t=_ns(g[8:15])
        if t is None: return None
        out.append((_KIND[g[0]],g[1]+g[2]+g[3],int(g[4]+g[5]),int(g[6]+g[7]),t));used=m.end()
        if used<len(s) and s[used:used+1]!=b',': return None
    return out if used==len(s) else None
# ---- the order book, kept only to recompute the checksum (asks low to high then bids high to low, top 10 price levels, order by order)
_d=lambda v:b'%d'%v if v else b''
class _Side:
    def __init__(s,sign): s.sign=sign;s.keys=[];s.lv={}
    def add(s,oid,p,q,where):
        k=s.sign*p;Lv=s.lv.get(k)
        if Lv is None: Lv=s.lv[k]=[];bisect.insort(s.keys,k)
        Lv.append([oid,_d(p)+_d(q),p,q]);where[oid]=(s,k)
    def remove(s,oid,k):
        Lv=s.lv[k]
        for i,e in enumerate(Lv):
            if e[0]==oid: del Lv[i];break
        if not Lv: del s.lv[k];s.keys.pop(bisect.bisect_left(s.keys,k))
    def top(s): return b''.join(e[1] for k in s.keys[:10] for e in s.lv[k])
    def truncate(s,depth,where):
        while len(s.keys)>depth:
            for e in s.lv.pop(s.keys.pop()): where.pop(e[0],None)
class _Book:
    def __init__(b,depth): b.depth=depth;b.reset()
    def reset(b): b.bid=_Side(-1);b.ask=_Side(1);b.where={};b.ts={}
    def apply(b,isbid,kind,oid,p,q,ts):
        side=b.bid if isbid else b.ask;w=b.where.get(oid)
        if kind==1:
            if w: del b.where[oid];w[0].remove(oid,w[1])
        elif kind==2 and w and ts==b.ts.get(oid) and w[1]==w[0].sign*p:          # a quantity change that keeps the order's timestamp keeps its place in the queue
            for x in w[0].lv[w[1]]:
                if x[0]==oid: x[1]=_d(p)+_d(q);x[3]=q;break
        elif kind!=2 or w:                                                         # add, snapshot entry, or a modify with a new timestamp: to the back of its level
            if w: del b.where[oid];w[0].remove(oid,w[1])
            side.add(oid,p,q,b.where);b.ts[oid]=ts
    def orders(b):
        """every order as (is bid, id, price, qty, timestamp): bids best first, then asks best first, each level in queue order"""
        return [(sd is b.bid,e[0],e[2],e[3],b.ts[e[0]]) for sd in (b.bid,b.ask) for k in sd.keys for e in sd.lv[k]]
    def checksum(b):
        b.bid.truncate(b.depth,b.where);b.ask.truncate(b.depth,b.where);return zlib.crc32(b.ask.top()+b.bid.top())
def _mtf_enc(q,size=4096):
    """each quantity as 0 (new: given in the list of misses) or 1 + its place in a move-to-front list of the last distinct ones"""
    lst=[];ref=[];miss=[]
    for x in q:
        try: r=lst.index(x);ref.append(r+1);del lst[r]
        except ValueError: ref.append(0);miss.append(x);del lst[size-1:]
        lst.insert(0,x)
    return ref,miss
def _mtf_dec(ref,miss,size=4096):
    lst=[];out=[];j=0
    for r in ref:
        if r: 
            if r>len(lst): raise ValueError('damaged section')
            x=lst.pop(r-1)
        else:
            if j>=len(miss): raise ValueError('damaged section')
            x=miss[j];j+=1;del lst[size-1:]
        lst.insert(0,x);out.append(x)
    if j!=len(miss): raise ValueError('damaged section')
    return out
# ---- whole-number columns
def _hb(raw):
    raw=bytes(raw);src=np.frombuffer(raw,np.uint8);dst=np.zeros(len(raw)*2+700,np.uint8);c=L.huf_enc(p_(src),l_(len(raw)),p_(dst)) if len(raw) else 0
    f,y=(3,bytes(dst[:1])) if c==-1 else (2,dst[:c].tobytes()) if 0<c<len(raw) else (0,raw)
    if len(raw)>64:
        z=zs.ZstdCompressor(level=19).compress(raw)                      # flags that come in long runs: Zstandard beats one bit a symbol
        if len(z)<len(y): f,y=4,z
    return struct.pack('<BII',f,len(y),len(raw))+y
def _unhb(b,o):
    f,st,rw=struct.unpack_from('<BII',b,o);o+=9;y=b[o:o+st]
    if len(y)!=st or rw>(1<<31): raise ValueError('damaged section')
    if f==0: raw=bytes(y)
    elif f==3: raw=bytes(y[:1])*rw
    elif f==4:
        try: cs=zs.frame_content_size(bytes(y))
        except zs.ZstdError: raise ValueError('damaged section')
        if cs not in (-1,rw): raise ValueError('damaged section')                 # never let a damaged frame header ask for a huge buffer
        try: raw=zs.ZstdDecompressor().decompress(bytes(y),max_output_size=rw)
        except zs.ZstdError: raise ValueError('damaged section')      # corrupt data: report it as damage, like every other check
        if len(raw)!=rw: raise ValueError('damaged section')
    elif f==2:
        dst=np.zeros(rw+64,np.uint8);src=np.frombuffer(bytes(y)+bytes(64),np.uint8)
        if L.huf_dec_n(p_(src),l_(len(y)),p_(dst),l_(rw))<0: raise ValueError('damaged section')
        raw=dst[:rw].tobytes()
    else: raise ValueError('damaged section')
    return raw,o+st
def _var(v):
    bs=bytearray()
    for x in v:
        while x>=128: bs.append((x&127)|128);x>>=7
        bs.append(x)
    return bytes(bs)
def _unvar(raw,n):
    a=np.frombuffer(raw,np.uint8);last=np.flatnonzero(a<128)
    if len(last)!=n or (n and last[-1]!=len(a)-1): raise ValueError('damaged section')
    start=np.r_[0,last[:-1]+1] if n else last;z=np.zeros(n,np.uint64)
    for sft in range(10):
        idx=start+sft;ok=idx<=last
        if not ok.any(): break
        z[ok]|=(a[idx[ok]]&127).astype(np.uint64)<<np.uint64(7*sft)
    return z
def _bitlen(u):
    """bit length - 1 of each value of a uint64 array of values >= 1"""
    b=np.floor(np.log2(u.astype(np.float64))).astype(np.int64);b=np.clip(b,0,63)
    lo=(u>>b.astype(np.uint64))==0;b[lo]-=1;b=np.clip(b,0,63);hi=(b<63)&((u>>(b+1).astype(np.uint64))>0);b[hi]+=1;return b
def _putbits(vals,nb):
    """values with the given bit counts (0 to 62), packed back to back, low bit first"""
    pos=np.cumsum(nb)-nb;tot=int(pos[-1]+nb[-1]) if len(nb) else 0;arr=np.zeros(tot//64+2,np.uint64);w=(pos>>6);off=(pos&63).astype(np.uint64);m=nb>0
    np.bitwise_or.at(arr,w[m],vals[m]<<off[m]);s=m&(off>0)
    np.bitwise_or.at(arr,w[s]+1,vals[s]>>(np.uint64(64)-off[s]));return arr.astype('<u8').tobytes(),tot
def _getbits(raw,nb,tot):
    raw=bytes(raw);arr=np.frombuffer(raw+bytes(16+(-len(raw))%8),'<u8');pos=np.cumsum(nb)-nb
    if len(nb) and int(pos[-1]+nb[-1])!=tot: raise ValueError('damaged section')
    w=pos>>6;off=(pos&63).astype(np.uint64);v=arr[w]>>off;s=off>0;v[s]|=arr[w[s]+1]<<(np.uint64(64)-off[s])
    return v&((np.uint64(1)<<nb.astype(np.uint64))-np.uint64(1))
def _enc(v):
    """non-negative whole numbers -> bytes: the smallest of (a) 7-bit groups, Huffman coded, (b) high part Huffman coded, low bits
    packed raw, (c) quarter-octave bins Huffman coded, then the bits below the bin packed raw"""
    v=np.ascontiguousarray(v,np.uint64);n=len(v);a=b'\0'+_hb(_var(v.tolist()))
    if n==0: return struct.pack('<I',n)+a
    if int(v.max())<2**62:
        u=v+np.uint64(1);b=_bitlen(u);nraw=np.maximum(b-2,0);sub=np.where(b>=2,(u>>nraw.astype(np.uint64))&np.uint64(3),u-(np.uint64(1)<<b.astype(np.uint64))).astype(np.int64)
        bits,tot=_putbits(u&((np.uint64(1)<<nraw.astype(np.uint64))-np.uint64(1)),nraw);c=b'\2'+_hb((4*b+sub).astype(np.uint8).tobytes())+struct.pack('<Q',tot)+bits[:(tot+7)//8]
        if len(c)<len(a): a=c
    s=level_blocks.block_times.cheapest_split(v.astype(np.int64)).low_bits if int(v.max())<2**62 else 20;hi=v>>np.uint64(s);rb=np.zeros(n*8+64,np.uint8);rn=L.packw(p_(np.ascontiguousarray(v&np.uint64((1<<s)-1))),l_(n),s,p_(rb))
    b=b'\1'+struct.pack('<BI',s,rn)+_hb(np.minimum(hi,255).astype(np.uint8).tobytes())+_hb(_var(hi[hi>=255].tolist()))+rb[:rn].tobytes()
    return struct.pack('<I',n)+(a if len(a)<=len(b) else b)
def _dec(b,o):
    n=struct.unpack_from('<I',b,o)[0];o+=4;mode=b[o];o+=1
    if mode==0: raw,o=_unhb(b,o);return _unvar(raw,n),o
    if mode==2:
        sy,o=_unhb(b,o);tot=struct.unpack_from('<Q',b,o)[0];o+=8;nbyte=(tot+7)//8
        if len(sy)!=n or o+nbyte>len(b): raise ValueError('damaged section')
        sym=np.frombuffer(sy,np.uint8).astype(np.int64);bb=sym>>2;sub=sym&3;nraw=np.maximum(bb-2,0)
        if (bb>61).any(): raise ValueError('damaged section')
        low=_getbits(bytes(b[o:o+nbyte]),nraw,tot);o+=nbyte
        u=np.where(bb>=2,((np.uint64(4)+sub.astype(np.uint64))<<nraw.astype(np.uint64))|low,(np.uint64(1)<<bb.astype(np.uint64))+sub.astype(np.uint64))
        return u-np.uint64(1),o
    s,rn=struct.unpack_from('<BI',b,o);o+=5;sym,o=_unhb(b,o);er,o=_unhb(b,o);low=np.frombuffer(bytes(b[o:o+rn])+bytes(8),np.uint8).astype(np.uint64);o+=rn
    if len(sym)!=n or s>20: raise ValueError('damaged section')
    hi=np.frombuffer(sym,np.uint8).astype(np.uint64);big=hi>=255;hi[big]=_unvar(er,int(big.sum()))
    pos=np.arange(n,dtype=np.int64)*s;i=pos>>3
    if n and i[-1]+3>=len(low): raise ValueError('damaged section')
    w=(low[i]|(low[i+1]<<np.uint64(8))|(low[i+2]<<np.uint64(16))|(low[i+3]<<np.uint64(24)))>>(pos&7).astype(np.uint64)
    return (hi<<np.uint64(s))|(w&np.uint64((1<<s)-1)),o
_zz=lambda v:(np.asarray(v,np.int64)<<1)^(np.asarray(v,np.int64)>>63)
_uz=lambda z:(z>>np.uint64(1)).astype(np.int64)^-(z&np.uint64(1)).astype(np.int64)
def _book_section(orders):
    nb=sum(1 for o in orders if o[0]);ids=base64.b32decode(b''.join(o[1] for o in orders)) if orders else b'';pr=np.array([o[2] for o in orders],np.int64);t=np.array([o[4] for o in orders],np.int64);t0=int(t.max()) if len(t) else 0
    return level_blocks._section(b'KLB1',struct.pack('<IIq',len(orders),nb,t0)+ids+_enc(_zz(np.diff(pr,prepend=0)))+_enc([o[3] for o in orders])+_enc(t0-t))
def _book_read(s):
    n,nb,t0=struct.unpack_from('<IIq',s,0);o=16;ids=base64.b32encode(bytes(s[o:o+10*n]));o+=10*n;pr,o=_dec(s,o);q,o=_dec(s,o);t,o=_dec(s,o)
    if len(pr)!=n or len(q)!=n or len(t)!=n or len(ids)!=16*n or nb>n: raise ValueError('damaged section')
    pr=np.cumsum(_uz(pr)).tolist();q=q.tolist();t=(t0-t.astype(np.int64)).tolist()
    return [(j<nb,ids[16*j:16*j+16],pr[j],q[j],t[j]) for j in range(n)]
def pack(text,after=None):
    """text: the recording (bytes). Returns the file. Raises if the result would not give the text back exactly.
    after: the packed file of the recording that ends where this one starts (the hour before). The order book at its end is then
    written at the head of this file, so the checksums of this hour can be recomputed from its first line and need not be stored.
    The file stays readable without the earlier one."""
    lines=text.splitlines(keepends=True);sym=None;dp=dq=None
    for l in lines:
        m=_UPD.match(l) or _SNAP.match(l)
        if m:
            e=(_EV if l[42:80].find(b'"update"')>=0 else _SEV).search(l)
            if e: sym=m.group(3) if b'"type":"update"' in l[:80] else m.group(2);dp,dq=len(e.group(6)),len(e.group(8));break
    if sym is None: raise ValueError('no level3 lines found')
    depth=1000
    for l in lines:
        m=_SNAP.match(l)
        if m:
            ev=_events(m.group(11),_SEV,dp,dq)
            if ev: k=len({x[2] for x in ev});depth=k if k in (10,100,1000) else 1000
            break
    R=[];MT=[];SH=[];TY=[];NB=[];NA=[];CF=[];CX=[];code=[];ids=[];age=[];pr=[];qt=[];tx=[];hbr=[];hbl=[];other=[];opos=[]
    seen={};nev=0;lastp=[0,0];book=_Book(depth);synced=False;start=[]
    if after is not None:
        ma=json.loads(level_blocks.sections(after)[b'META']);end=_unpack(after,_book=True)
        if end is not None and (ma['symbol'],ma['price_decimals'],ma['size_decimals'])==(sym.decode(),dp,dq):
            start=end.orders();book=_Book(ma['depth']);depth=ma['depth'];synced=True
            for isbid,oid,p_,q_,t_ in start: book.apply(isbid,0,oid,p_,q_,t_);seen[oid]=(nev,p_,q_,t_);nev+=1
    for i,l in enumerate(lines):
        m=_UPD.match(l);snap=False
        if m: g=m.groups();recv,ck,sy,tg,bs,as_=g[0],g[1],g[2],g[3:10],g[10],g[11];rx=_EV
        else:
            m=_SNAP.match(l)
            if m: g=m.groups();recv,sy,ck,tg,bs,as_=g[0],g[1],g[2],g[3:10],g[10],g[11];rx=_SEV;snap=True
        if m and sy==sym and int(recv)<2**62 and int(ck)<2**32 and (len(ck)==1 or ck[:1]!=b'0'):
            mts=_ns(tg);b=_events(bs,rx,dp,dq);a=_events(as_,rx,dp,dq)
            if mts is not None and b is not None and a is not None:
                if snap: book.reset();synced=True
                R.append(int(recv));MT.append(mts);sh=0 if (not snap and len(b)==1 and not a) else 1 if (not snap and len(a)==1 and not b) else 2;SH.append(sh)
                if sh==2: TY.append(int(snap));NB.append(len(b));NA.append(len(a))
                for isbid,evs in ((1,b),(0,a)):
                    for kind,oid,p,q,ts in evs:
                        o=seen.get(oid);known=o is not None;c=kind|(known<<2)
                        if known:
                            age.append(nev-o[0])
                            if o[1]==p: c|=8
                            if o[2]==q: c|=16
                            tcode=0 if ts==mts else 1 if ts==o[3] else 2
                        else: ids.append(oid);tcode=0 if ts==mts else 2
                        if not c&8: pr.append(p-lastp[isbid])
                        if not c&16: qt.append(q)
                        if tcode==2: tx.append(mts-ts)
                        code.append(c|(tcode<<5));lastp[isbid]=p;seen[oid]=(nev,p,q,o[3] if (known and kind==1) else ts);nev+=1
                        if synced: book.apply(isbid,kind,oid,p,q,ts)
                if synced and book.checksum()==int(ck): CF.append(0)
                else: CF.append(1);CX.append(int(ck))
                continue
        m=_HB.match(l)
        if m and int(m.group(1))<2**62: hbr.append(int(m.group(1)));hbl.append(i);continue
        other.append(l);opos.append(i)
    R=np.array(R,np.int64);MT=np.array(MT,np.int64);lat=R-MT;best=None
    for choice,(c1,c2) in enumerate(((np.diff(R,prepend=0),lat),(np.diff(MT,prepend=0),lat),(np.diff(MT,prepend=0),np.diff(lat,prepend=0)),(np.diff(R,prepend=0),np.diff(lat,prepend=0)))):
        x=bytes([choice])+_enc(_zz(c1))+_enc(_zz(c2))
        if best is None or len(x)<len(best): best=x
    idraw=base64.b32decode(b''.join(ids)) if ids else b''
    cols=[best,_hb(bytes(SH)),_enc(TY),_enc(NB),_enc(NA),_hb(bytes(CF)),struct.pack('<I',len(CX))+np.array(CX,'<u4').tobytes(),_hb(bytes(code)),struct.pack('<I',len(idraw))+idraw,_enc(age),_enc(_zz(pr)),*(lambda r,m:(_enc(r),_enc(m)))(*_mtf_enc(qt)),_enc(_zz(tx)),_enc(np.diff(np.array(hbr,np.int64),prepend=0)) if not (np.diff(hbr)<0).any() else None,_enc(np.diff(np.array(hbl,np.int64),prepend=0))]
    if cols[14] is None: raise ValueError('heartbeat times go backwards')
    names=['times','shape','type','n_bids','n_asks','checksum_stored','checksums','event_code','new_ids','age','price','qty_ref','qty','old_timestamps','heartbeat_recv','heartbeat_line']
    meta=dict(venue='kraken',channel='level3',symbol=sym.decode(),price_decimals=dp,size_decimals=dq,depth=depth,lines=len(lines),other_lines=len(other),messages=len(R),events=nev-len(start),start_book_orders=len(start),checksums_stored=len(CX),bytes={k:len(c) for k,c in zip(names,cols)})
    head=level_blocks.FILE_MARKER+struct.pack('<I',0);out=head+struct.pack('<Q',level_blocks._xxh(head))+level_blocks._section(b'KL32',struct.pack('<I',len(cols))+b''.join(struct.pack('<I',len(c)) for c in cols)+b''.join(cols))+(_book_section(start) if start else b'')+level_blocks._section(b'META',json.dumps(meta,sort_keys=True).encode())+level_blocks.lines_section(opos,other)
    if unpack(out)!=text: raise ValueError('internal error: the packed file does not give the recording back')
    return out
def meta(buf): return json.loads(level_blocks.sections(buf)[b'META'])
def read(buf):
    """The events as arrays, without making text (for analysis). Per message: recv_ns, ts_ns, is_snapshot, first_event.
    Per event: msg (its message), is_bid, kind (0 add, 1 delete, 2 modify, 3 entry of a snapshot), order (0, 1, 2 ... in the order
    the ids first appear; orders of the starting book come first), price and qty (in units of the last decimal), ts_ns (the event's
    timestamp). ids: the order ids as bytes, by order number. start_book: per-order arrays of the book the file starts from, if any.
    A damaged file raises ValueError."""
    try: return _read(buf)
    except ValueError: raise
    except Exception as e: raise ValueError('damaged file (%s)'%type(e).__name__) from e
def _read(buf):
    sec,mt,M,R,MT,SH,TY,NB,NA,CF,CX,code,idtxt,age,pr,qt,tx,hbr,hbl,opos,other=_columns(buf)
    ne=len(code);ev_msg=np.empty(ne,np.int64);ev_bid=np.empty(ne,np.bool_);ev_kind=np.empty(ne,np.int8);ev_ord=np.empty(ne,np.int64);ev_p=np.empty(ne,np.int64);ev_q=np.empty(ne,np.int64);ev_t=np.empty(ne,np.int64)
    first=np.empty(M,np.int64);snapm=np.zeros(M,np.bool_);byidx=[];state={};num={};ids=[];lastp=[0,0];e=0;ii=0;ia=0;ip=0;iq=0;ix=0;im=0;sb=None
    if b'KLB1' in sec:
        sb=_book_read(sec[b'KLB1'])
        for isbid,oid,p_,q_,t_ in sb: byidx.append(oid);state[oid]=(p_,q_,t_);num[oid]=len(ids);ids.append(oid)
        sb=dict(is_bid=np.array([x[0] for x in sb],np.bool_),order=np.arange(len(sb),dtype=np.int64),price=np.array([x[2] for x in sb],np.int64),qty=np.array([x[3] for x in sb],np.int64),ts_ns=np.array([x[4] for x in sb],np.int64))
    MTl=MT.tolist()
    for m in range(M):
        mts=MTl[m];sh=SH[m];first[m]=e
        if sh==2: snap,cb,ca=TY[im],NB[im],NA[im];im+=1
        else: snap,cb,ca=0,1-sh,sh
        snapm[m]=bool(snap)
        for isbid,cnt in ((1,cb),(0,ca)):
            for _ in range(cnt):
                c=code[e];kind=c&3;tcode=c>>5
                if c&4:
                    j=len(byidx)-age[ia];ia+=1
                    if j<0: raise ValueError('damaged file')
                    oid=byidx[j];st=state[oid]
                else: oid=idtxt[16*ii:16*ii+16];ii+=1;st=None
                if c&8: p=st[0]
                else: p=lastp[isbid]+pr[ip];ip+=1
                if c&16: q=st[1]
                else: q=qt[iq];iq+=1
                if tcode==0: ts=mts
                elif tcode==1: ts=st[2]
                else: ts=mts-tx[ix];ix+=1
                byidx.append(oid);state[oid]=(p,q,st[2] if (st is not None and kind==1) else ts);lastp[isbid]=p
                o=num.get(oid)
                if o is None: o=num[oid]=len(ids);ids.append(oid)
                ev_msg[e]=m;ev_bid[e]=isbid;ev_kind[e]=kind;ev_ord[e]=o;ev_p[e]=p;ev_q[e]=q;ev_t[e]=ts;e+=1
    if e!=ne: raise ValueError('damaged file')
    return dict(recv_ns=np.asarray(R,np.int64),ts_ns=np.asarray(MT,np.int64),is_snapshot=snapm,first_event=first,msg=ev_msg,is_bid=ev_bid,kind=ev_kind,order=ev_ord,price=ev_p,qty=ev_q,ev_ts_ns=ev_t,
                ids=ids,price_decimals=mt['price_decimals'],qty_decimals=mt['size_decimals'],symbol=mt['symbol'],start_book=sb)
def unpack(buf,*a,**k):
    """The recording's text, byte for byte. A damaged file raises ValueError."""
    try: return _unpack(buf,*a,**k)
    except ValueError: raise
    except Exception as e: raise ValueError('damaged file (%s)'%type(e).__name__) from e
def _columns(buf):
    """every stored column of a Kraken file, decoded"""
    sec=level_blocks.sections(buf);mt=json.loads(sec[b'META']);v2=b'KL32' in sec;s=sec[b'KL32' if v2 else b'KL31'];k=struct.unpack_from('<I',s,0)[0]
    if k!=(16 if v2 else 15) or 4+4*k>len(s): raise ValueError('damaged section')
    lens=struct.unpack_from('<%dI'%k,s,4);o=4+4*k;C=[]
    for ln in lens: C.append(s[o:o+ln]);o+=ln
    if o!=len(s): raise ValueError('damaged section')
    if not v2: C=C[:11]+[None]+C[11:]          # early files (KL31) had no move-to-front column
    choice=C[0][0];c1,p=_dec(C[0],1);c2,_=_dec(C[0],p);c1=_uz(c1);c2=_uz(c2);M=len(c1)
    if choice in (0,3): R=np.cumsum(c1);lat=c2 if choice==0 else np.cumsum(c2);MT=R-lat
    else: MT=np.cumsum(c1);lat=c2 if choice==1 else np.cumsum(c2);R=MT+lat
    SH=_unhb(C[1],0)[0];TY=_dec(C[2],0)[0].tolist();NB=_dec(C[3],0)[0].tolist();NA=_dec(C[4],0)[0].tolist();CF=_unhb(C[5],0)[0];CX=np.frombuffer(C[6][4:],'<u4').tolist();code=_unhb(C[7],0)[0]
    nid=struct.unpack_from('<I',C[8],0)[0];idtxt=base64.b32encode(C[8][4:4+nid]);age=_dec(C[9],0)[0].tolist();pr=_uz(_dec(C[10],0)[0]).tolist();qt=_dec(C[12],0)[0].tolist();qt=_mtf_dec(_dec(C[11],0)[0].tolist(),qt) if C[11] is not None else qt;tx=_uz(_dec(C[13],0)[0]).tolist()
    hbr=np.cumsum(_dec(C[14],0)[0].astype(np.int64)).tolist();hbl=np.cumsum(_dec(C[15],0)[0].astype(np.int64)).tolist();opos,other=level_blocks.read_lines(buf)
    if len(SH)!=M or len(CF)!=M: raise ValueError('damaged section')
    return sec,mt,M,R,MT,SH,TY,NB,NA,CF,CX,code,idtxt,age,pr,qt,tx,hbr,hbl,opos,other
def _unpack(buf,_book=False):
    """The recording's text, byte for byte."""
    sec,mt,M,R,MT,SH,TY,NB,NA,CF,CX,code,idtxt,age,pr,qt,tx,hbr,hbl,opos,other=_columns(buf)
    dp,dq,sym=mt['price_decimals'],mt['size_decimals'],mt['symbol'];pp,qq=10**dp,10**dq;R=R.tolist();MT=MT.tolist()
    book=_Book(mt['depth']);synced=False;byidx=[];state={};lastp=[0,0];out=[]
    if b'KLB1' in sec:
        synced=True
        for isbid,oid,p_,q_,t_ in _book_read(sec[b'KLB1']): book.apply(isbid,0,oid,p_,q_,t_);byidx.append(oid);state[oid]=(p_,q_,t_)
    n0=len(byidx);m=0;h=0;oi=0;e=0;ii=0;ia=0;ip=0;iq=0;ix=0;ic=0;im=0;nh=len(hbl);no=len(opos)
    upd='{"recv_ns":%d,"msg":{"channel":"level3","type":"update","data":[{"checksum":%d,"symbol":"'+sym+'","timestamp":"%s","bids":[%s],"asks":[%s]}]}}\n'
    snp='{"recv_ns":%d,"msg":{"channel":"level3","type":"snapshot","data": [{"symbol":"'+sym+'","checksum":%d,"timestamp":"%s","bids":[%s],"asks":[%s]}]}}\n'
    for i in range(mt['lines']):
        if h<nh and hbl[h]==i: out.append(b'{"recv_ns":%d,"msg":{"channel":"heartbeat"}}\n'%hbr[h]);h+=1;continue
        if oi<no and opos[oi]==i: out.append(other[oi]);oi+=1;continue
        if m>=M: raise ValueError('damaged file')
        mts=MT[m];sh=SH[m];txt=[[],[]]
        if sh==2: snap,cb,ca=TY[im],NB[im],NA[im];im+=1
        else: snap,cb,ca=0,1-sh,sh
        if snap: book.reset();synced=True
        for isbid,cnt in ((1,cb),(0,ca)):
            for _ in range(cnt):
                c=code[e];kind=c&3;tcode=c>>5
                if c&4:
                    j=len(byidx)-age[ia];ia+=1
                    if j<0: raise ValueError('damaged file')
                    oid=byidx[j];st=state[oid]
                else: oid=idtxt[16*ii:16*ii+16];ii+=1;st=None
                if c&8: p=st[0]
                else: p=lastp[isbid]+pr[ip];ip+=1
                if c&16: q=st[1]
                else: q=qt[iq];iq+=1
                if tcode==0: ts=mts
                elif tcode==1: ts=st[2]
                else: ts=mts-tx[ix];ix+=1
                byidx.append(oid);state[oid]=(p,q,st[2] if (st is not None and kind==1) else ts);lastp[isbid]=p;e+=1
                if synced: book.apply(isbid,kind,oid,p,q,ts)
                body='"order_id":"O%s-%s-%s","limit_price":%d.%0*d,"order_qty":%d.%0*d,"timestamp":"%s"}'%(oid[:5].decode(),oid[5:10].decode(),oid[10:].decode(),p//pp,dp,p%pp,q//qq,dq,q%qq,_tstr(ts))
                txt[1-isbid].append(('{"event":"%s",'%_KNAME[kind] if kind<3 else '{')+body)
        if CF[m]:
            ck=CX[ic];ic+=1
            if synced: book.checksum()             # (keeps the book cut to its depth, as the writer's did)
        else: ck=book.checksum()
        out.append(((snp if snap else upd)%(R[m],ck,_tstr(mts),','.join(txt[0]),','.join(txt[1]))).encode());m+=1
    if m!=M or h!=nh or oi!=no or e!=len(code): raise ValueError('damaged file')
    if _book: return book if synced else None
    return b''.join(out)
