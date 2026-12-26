"""Bybit orderbook.N recordings (JSON lines, one {"recv_ns":..,"msg":{..}} per line) <-> packed file, byte for byte.
pack(text) -> file bytes;  unpack(file bytes) -> the recording's text again;  level_blocks.read(file bytes) -> the book updates as arrays.
Prices are stored in ticks and sizes in lots (the largest unit that divides every value of the recording); meta() gives the units.
A line that does not fit the expected shape is kept as text in its own section, so any input comes back exactly."""
import re, json, numpy as np
try:
    from .. import level_blocks
except ImportError:            # run from inside the folder, not as the installed package
    import level_blocks
_LINE=re.compile(rb'\{"recv_ns":(\d{1,19}),"msg":\{"topic":"([\w.]+)","type":"(delta|snapshot)","ts":(\d{1,16}),"data":\{"s":"(\w+)","b":\[(.*)\],"a":\[(.*)\],"u":(\d{1,18}),"seq":(\d{1,18})\},"cts":(\d{1,16})\}\}\n\Z',re.S)
_ROW=re.compile(rb'\["(\d{1,12})\.(\d+)","(0|\d{1,12}\.\d+)"\]')
def _rows(s,dp,dq):
    """the rows of one side as (price, size) whole numbers, or None if the text is not exactly rows with dp and dq decimals"""
    if not s: return []
    out=[];used=-1
    for m in _ROW.finditer(s):
        a,b,q=m.groups()
        if len(b)!=dp or m.start()!=used+1: return None
        if q==b'0': qi=0
        else:
            i,f=q.split(b'.')
            if len(f)!=dq or (len(i)>1 and i[:1]==b'0'): return None
            qi=int(i+f)
            if qi==0: return None
        if len(a)>1 and a[:1]==b'0': return None
        out.append((int(a+b),qi));used=m.end()
        if used<len(s) and s[used:used+1]!=b',': return None
    return out if used==len(s) else None
def pack(text,**kw):
    """text: the recording (bytes). Returns the packed file. Raises if the result would not give the text back exactly."""
    lines=text.splitlines(keepends=True);first=next((m for m in map(_LINE.match,lines) if m and (m.group(6) or m.group(7))),None)
    if first is None: raise ValueError('no order book lines found')
    topic,sym=first.group(2),first.group(5);r0=_ROW.search(first.group(6) or first.group(7));dp=len(r0.group(2));dq=None
    for l in lines:                                   # the size decimals: from the first size that is not a removal
        for m in _ROW.finditer(l):
            if m.group(3)!=b'0': dq=len(m.group(3).split(b'.')[1]);break
        if dq is not None: break
    T=[];ts=[];typ=[];lag=[];U=[];SQ=[];nb=[];na=[];P=[];Q=[];other=[];opos=[]
    for i,l in enumerate(lines):
        m=_LINE.match(l);ok=bool(m) and m.group(2)==topic and m.group(5)==sym
        if ok:
            b=_rows(m.group(6),dp,dq);a=_rows(m.group(7),dp,dq);ok=b is not None and a is not None and int(m.group(1))<2**62
            ok=ok and all(b[j][0]>b[j+1][0] for j in range(len(b)-1)) and all(a[j][0]<a[j+1][0] for j in range(len(a)-1)) and all(0<x[0]<2**40 for x in b+a)
        if not ok: other.append(l);opos.append(i);continue
        T.append(int(m.group(1)));t=int(m.group(4));ts.append(t);typ.append(m.group(3)==b'snapshot');lag.append(t-int(m.group(10)));U.append(int(m.group(8)));SQ.append(int(m.group(9)))
        nb.append(len(b));na.append(len(a))
        for x in b: P.append(x[0]);Q.append(x[1])
        for x in a: P.append(x[0]);Q.append(x[1])
    T=np.array(T,np.int64);ts=np.array(ts,np.int64);P=np.array(P,np.int64);Q=np.array(Q,np.int64)
    if (np.diff(T)<0).any(): raise ValueError('receive times go backwards')      # (the format stores gaps as non-negative numbers)
    gp=int(np.gcd.reduce(P)) if len(P) else 1;gq=int(np.gcd.reduce(Q[Q>0])) if (Q>0).any() else 1
    if (P//gp>=2**30).any(): gp=1
    body=level_blocks.write(T,ts*1000,np.array(nb,np.int64),np.array(na,np.int64),P//gp,Q//gq,**kw)
    meta=dict(venue='bybit',topic=topic.decode(),symbol=sym.decode(),price_decimals=dp,size_decimals=dq,price_unit=gp,size_unit=gq,lines=len(lines),other_lines=len(other))
    xtr=level_blocks.extra_section(dict(snapshot=np.cumsum(np.array(typ,np.int64)),ts_minus_cts=np.cumsum(np.array(lag,np.int64)),u=np.array(U,np.int64),seq=np.array(SQ,np.int64)))
    out=body+xtr+level_blocks._section(b'META',json.dumps(meta,sort_keys=True).encode())+level_blocks.lines_section(opos,other)
    if unpack(out)!=text: raise ValueError('internal error: the packed file does not give the recording back')
    return out
def meta(buf): return json.loads(level_blocks.sections(buf)[b'META'])
def unpack(buf,*a,**k):
    """The recording's text, byte for byte. A damaged file raises ValueError."""
    try: return _unpack(buf,*a,**k)
    except ValueError: raise
    except Exception as e: raise ValueError('damaged file (%s)'%type(e).__name__) from e
def _unpack(buf):
    """The recording's text, byte for byte."""
    sec=level_blocks.sections(buf);mt=json.loads(sec[b'META']);g=level_blocks.read(buf,flat=False);x=level_blocks.read_extra(buf)
    dp,dq,gp,gq=mt['price_decimals'],mt['size_decimals'],mt['price_unit'],mt['size_unit'];pp,qq=10**dp,10**dq
    P=(g['price'].astype(np.int64)*gp).tolist();Q=(g['size']*gq).tolist()
    rows=[('["%d.%0*d","0"]'%(p//pp,dp,p%pp)) if q==0 else ('["%d.%0*d","%d.%0*d"]'%(p//pp,dp,p%pp,q//qq,dq,q%qq)) for p,q in zip(P,Q)]
    T=g['recv_ns'].tolist();ts=(g['exch_us']//1000).tolist();nb=g['n_bids'].tolist();na=g['n_asks'].tolist()
    snap=np.diff(x['snapshot'],prepend=0).tolist();lag=np.diff(x['ts_minus_cts'],prepend=0).tolist();U=x['u'].tolist();SQ=x['seq'].tolist()
    opos,other=level_blocks.read_lines(buf)
    head='{"recv_ns":%d,"msg":{"topic":"'+mt['topic']+'","type":"%s","ts":%d,"data":{"s":"'+mt['symbol']+'","b":[%s],"a":[%s],"u":%d,"seq":%d},"cts":%d}}\n'
    out=[];j=0;oi=0;m=0;M=len(T);total=mt['lines']
    for i in range(total):
        if oi<len(opos) and opos[oi]==i: out.append(other[oi]);oi+=1;continue
        a=j+nb[m];b=a+na[m];out.append((head%(T[m],'snapshot' if snap[m] else 'delta',ts[m],','.join(rows[j:a]),','.join(rows[a:b]),U[m],SQ[m],ts[m]-lag[m])).encode());j=b;m+=1
    if m!=M or oi!=len(opos): raise ValueError('damaged file')
    return b''.join(out)
