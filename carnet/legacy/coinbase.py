"""Coinbase level2 recordings (JSON lines, one {"recv_ns":..,"msg":{..}} per line: l2update and heartbeat) <-> packed file, byte for byte.
pack(text) -> file bytes;  unpack(file bytes) -> the recording's text again;  level_blocks.read(file bytes) -> the book updates as arrays.
The file keeps the feed's own listing order of every message, the heartbeats, and any line of another shape as text."""
import re, json, time, calendar, numpy as np
try:
    from .. import level_blocks
except ImportError:            # run from inside the folder, not as the installed package
    import level_blocks
_T=rb'(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)\.(\d{6})Z'
_L2=re.compile(rb'\{"recv_ns":(\d{1,19}),"msg":\{"type":"l2update","product_id":"([\w-]+)","changes":\[(.*)\],"time":"'+_T+rb'"\}\}\n\Z',re.S)
_HB=re.compile(rb'\{"recv_ns":(\d{1,19}),"msg":\{"type":"heartbeat","last_trade_id":(\d{1,18}),"product_id":"([\w-]+)","sequence":(\d{1,18}),"time":"'+_T+rb'"\}\}\n\Z')
_ROW=re.compile(rb'\["(buy|sell)","(\d{1,12})\.(\d+)","(\d{1,12})\.(\d+)"\]')
def _us(g):
    y,mo,d,h,mi,s,f=(int(x) for x in g)
    if not (1970<=y<2200 and 1<=mo<=12 and 1<=d<=31 and h<24 and mi<60 and s<60): return None
    try: t=calendar.timegm((y,mo,d,h,mi,s))
    except Exception: return None
    return t*1000000+f if time.gmtime(t)[:6]==(y,mo,d,h,mi,s) else None
def _ts(us): return time.strftime('%Y-%m-%dT%H:%M:%S',time.gmtime(us//1000000))+'.%06dZ'%(us%1000000)
_RX={}
def _rows(s,dp,dq):
    """the rows of a changes list, or None if the text is not exactly rows with dp and dq decimals and no leading zeros.
    One regular expression checks the whole list and one finds the rows, both in C."""
    if not s: return []
    rx=_RX.get((dp,dq))
    if rx is None:
        one=rb'\["(buy|sell)","(0|[1-9]\d{0,11})\.(\d{%d})","(0|[1-9]\d{0,11})\.(\d{%d})"\]'%(dp,dq)
        rx=_RX[(dp,dq)]=(re.compile(rb'(?:'+one.replace(b'(',b'(?:').replace(b'(?:?:',b'(?:')+rb',)*'+one.replace(b'(',b'(?:').replace(b'(?:?:',b'(?:')),re.compile(one))
    if not rx[0].fullmatch(s): return None
    return [(sd==b'buy',int(a+b),int(c+d)) for sd,a,b,c,d in rx[1].findall(s)]
def pack(text,**kw):
    """text: the recording (bytes). Returns the packed file. Raises if the result would not give the text back exactly.
    Price references are on (refs=True: 4 to 5% smaller, about 2 ns a row slower to read); pass refs=False for the fastest reading."""
    kw.setdefault('refs',True);lines=text.splitlines(keepends=True);first=None
    for l in lines:
        m=_L2.match(l);r=_ROW.search(m.group(3)) if m else None
        if r: first=m;dp,dq=len(r.group(3)),len(r.group(5));break
    if first is None: raise ValueError('no l2update lines found')
    prod=first.group(2);T=[];ex=[];cnt=[];S=[];P=[];Q=[];hb=dict(recv_ns=[],time_us=[],sequence=[],last_trade_id=[]);hpos=[];other=[];opos=[];last=-1
    for i,l in enumerate(lines):
        m=_L2.match(l)
        if m and m.group(2)==prod:
            rows=_rows(m.group(3),dp,dq);t=_us(m.groups()[3:10]);r=int(m.group(1))
            if rows is not None and t is not None and r<2**62 and r>=last and len({(a,b) for a,b,_ in rows})==len(rows) and all(0<b<2**30 and c<2**56 for _,b,c in rows):
                T.append(r);ex.append(t);cnt.append(len(rows));last=r
                for a,b,c in rows: S.append(a);P.append(b);Q.append(c)
                continue
        m=_HB.match(l)
        if m and m.group(3)==prod:
            t=_us(m.groups()[4:11])
            if t is not None: hb['recv_ns'].append(int(m.group(1)));hb['time_us'].append(t);hb['sequence'].append(int(m.group(4)));hb['last_trade_id'].append(int(m.group(2)));hpos.append(i);continue
        other.append(l);opos.append(i)
    nb,na,Ps,qs,order=level_blocks.sort_feed(cnt,S,P,Q)
    body=level_blocks.write(np.array(T,np.int64),np.array(ex,np.int64),nb,na,Ps,qs,heartbeats={k:np.array(v,np.int64) for k,v in hb.items()},order=order,**kw)
    meta=dict(venue='coinbase',product_id=prod.decode(),price_decimals=dp,size_decimals=dq,lines=len(lines),other_lines=len(other))
    out=body+level_blocks.extra_section(dict(heartbeat_line=np.array(hpos,np.int64)))+level_blocks._section(b'META',json.dumps(meta,sort_keys=True).encode())+level_blocks.lines_section(opos,other)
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
    mt=json.loads(level_blocks.sections(buf)[b'META']);g=level_blocks.read(buf,flat=False);f=level_blocks.read(buf,feed_order=True);hb=level_blocks.read_heartbeats(buf);hpos=level_blocks.read_extra(buf)['heartbeat_line'].tolist();opos,other=level_blocks.read_lines(buf)
    dp,dq,prod=mt['price_decimals'],mt['size_decimals'],mt['product_id'];pp,qq=10**dp,10**dq
    rows=['["%s","%d.%0*d","%d.%0*d"]'%('buy' if s else 'sell',p//pp,dp,p%pp,q//qq,dq,q%qq) for s,p,q in zip(f['side'].tolist(),f['price'].tolist(),f['size'].tolist())]
    T=g['recv_ns'].tolist();ex=g['exch_us'].tolist();cnt=(g['n_bids'].astype(np.int64)+g['n_asks']).tolist()
    l2='{"recv_ns":%d,"msg":{"type":"l2update","product_id":"'+prod+'","changes":[%s],"time":"%s"}}\n';hl='{"recv_ns":%d,"msg":{"type":"heartbeat","last_trade_id":%d,"product_id":"'+prod+'","sequence":%d,"time":"%s"}}\n'
    hr,ht,hs,hi=(hb[k].tolist() for k in ('recv_ns','time_us','sequence','last_trade_id'));out=[];j=0;m=0;h=0;o=0;nh=len(hpos);no=len(opos)
    for i in range(mt['lines']):
        if h<nh and hpos[h]==i: out.append((hl%(hr[h],hi[h],hs[h],_ts(ht[h]))).encode());h+=1
        elif o<no and opos[o]==i: out.append(other[o]);o+=1
        else: k=j+cnt[m];out.append((l2%(T[m],','.join(rows[j:k]),_ts(ex[m]))).encode());j=k;m+=1
    if m!=len(T) or h!=nh or o!=no: raise ValueError('damaged file')
    return b''.join(out)
