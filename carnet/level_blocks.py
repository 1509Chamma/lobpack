"""The price-level blocks of a Carnet file: writing and reading them. Exact. Prices are integer ticks, sizes integers; inside a message bids best-first, then asks best-first."""
import ctypes as ct, numpy as np, zstandard as zs, struct, os
from concurrent.futures import ThreadPoolExecutor
from . import block_times
FILE_MARKER=b'OBF6'       # the first four bytes of every file, from the project's first name; readers recognise existing files by them
# Choosing the slower coding options of each block in write(). Measured on the eight development hours: price references in
# bench/results/r88_block_refs.txt, the 'size before' kind in the per-block encoding study it cites (bench/results/r86_encoding_choice.txt).
FEATURE_GAIN=0.97         # a slower feature (the 'size before' kind, price references) is kept in a block only if it makes it more than 3% smaller
                          # than the best option without it: each costs the reader about 1 to 2 ns a row, so it has to earn it
GROUP_BLOCKS=6            # one sampled prefix settles, for a group of this many blocks, which options are worth a full encode
HEAD_MIN_MESSAGES=2000    # a group's first block needs this many messages for its prefix to be a fair sample (else every option is encoded)
PREFIX_SHARE=10           # the sampled prefix is the first 1/PREFIX_SHARE of the block's messages
UNDO_ONLY_BELOW=0.955     # prefix size ratio 'size before' / plain below which only 'size before' is encoded in full, and above which only
PLAIN_ONLY_ABOVE=1.03     # plain: on a prefix the slot kinds look worse than on the whole block (their tables start empty), so 'size before
                          # only' is safe and 'plain only' needs a wide margin
REFS_TRY_BELOW=0.995      # prefix size ratio with / without price references below which they are encoded in full: on the 48 development
                          # blocks the prefix ratio was at most 0.015 above the whole block's, and the hours that need them sit at 0.93-0.97
REFS_PER_BLOCK='auto'     # write(refs=REFS_PER_BLOCK): choose price references per block (opt-in, size over speed)
BLOCK_FLAGS_AT=4+6*8+4      # offset of the u32 flags in a block header: "OBB6", six i64 fields, the stream count (docs/SPEC.md section 3)
REFS_USED_FLAG=1<<16        # block flag: some prices refer to one seen shortly before
SNAPSHOT_CHANGES=1<<17      # block flag: the block stores changes between snapshots (docs/SPEC.md section 3b)
STORED,HUFFMAN,ONE_VALUE=0,2,3      # how a stream of a block is stored: as it is, Huffman coded, or as the one byte it repeats
def _lib():
    from . import _cpu      # on x86-64 the baseline or the x86-64-v3 copy, whichever this processor runs (see _cpu.py)
    lib=_cpu.load(os.path.dirname(os.path.abspath(__file__)),'_liblevel_blocks')
    if lib is None: raise ImportError('the C part of carnet is not built: run "pip install ." in the project folder, or gcc -O3 -shared -fPIC -o liblevel_blocks.so level_blocks.c next to level_blocks.py')
    return lib
L=_lib();L.cenc3.restype=ct.c_int64;L.enc6.restype=ct.c_int64;L.packw.restype=ct.c_int64;L.huf_enc.restype=ct.c_int64;L.cenc1.restype=ct.c_int64;L.carnet_block.restype=ct.c_int64;L.carnet_block.argtypes=[ct.c_void_p,ct.c_int64]+[ct.c_void_p]*5;L.carnet_scan.restype=ct.c_int64;L.carnet_scan.argtypes=[ct.c_void_p,ct.c_int64]+[ct.c_void_p]*9;L.carnet_scan_changes.restype=ct.c_int64;L.carnet_scan_changes.argtypes=[ct.c_void_p,ct.c_int64]+[ct.c_void_p]*9;L.carnet_msgs.restype=ct.c_int64;L.carnet_msgs.argtypes=[ct.c_void_p];L.carnet_rows.restype=ct.c_int64;L.carnet_rows.argtypes=[ct.c_void_p];L.carnet_xxh.restype=ct.c_uint64;L.carnet_xxh.argtypes=[ct.c_void_p,ct.c_int64];L.huf_dec_pub.restype=ct.c_int64;L.huf_dec_n.restype=ct.c_int64;L.perm_enc.restype=ct.c_int64;L.perm_dec.restype=ct.c_int64
p_=lambda x:x.ctypes.data_as(ct.c_void_p);l_=ct.c_int64
NAMES=['nb','nb_x','na','na_x','gap_high','delay_high','time_escapes','time_record','pos_first','pos','size_sym','dollar_corr','samedollar_corr','escapes','dictionary','samedollar_row','ref_bin','bits_first','bits_pos','bits_size','bits_ref']
def _c1(v): v=np.ascontiguousarray(v,np.uint64);s=np.zeros(len(v),np.uint8);b=np.zeros(len(v)*9+64,np.uint8);n=L.cenc1(p_(v),l_(len(v)),p_(s),p_(b));return [s.tobytes(),b[:n].tobytes()]
def _c3(v): v=np.ascontiguousarray(v,np.uint64);a,c,s=(np.zeros(len(v),np.uint8) for _ in range(3));b=np.zeros(len(v)*9+64,np.uint8);n=L.cenc3(p_(v),l_(len(v)),p_(a),p_(c),p_(s),p_(b));return [a.tobytes(),c.tobytes(),s.tobytes(),b[:n].tobytes()]
def _encode_rows(n_bids, n_asks, price, size, digits, refs, slot):
    """The 13 streams that hold the prices and sizes, from the C encoder, and whether it used price references."""
    n = len(price)
    per_message = [np.ascontiguousarray(x, np.uint32) for x in (n_bids, n_asks)]
    per_row = [np.ascontiguousarray(x, np.int64) for x in (price, size)]
    symbols = [np.zeros(2 * n + 600, np.uint8) for _ in range(9)]
    bits = [np.zeros(9 * n + 64, np.uint8) for _ in range(4)]
    symbol_lengths, bit_lengths = (l_ * 9)(), (l_ * 4)()
    options = (1 if refs else 0) | (2 if slot else 0) | (4 if slot == 'undo' else 0)
    pointers = lambda buffers: (ct.c_void_p * len(buffers))(*[x.ctypes.data for x in buffers])
    refs_used = L.enc6(12 if digits else 4, options, l_(len(n_bids)), *map(p_, per_message), *map(p_, per_row), pointers(symbols), symbol_lengths,
                       pointers(bits), bit_lengths)
    if refs_used < 0: raise MemoryError('carnet: out of memory while encoding a block')
    return [x[:k].tobytes() for x, k in zip(symbols + bits, [*symbol_lengths, *bit_lengths])], bool(refs_used)


def _pack_bits(values, width):
    """Whole numbers of ``width`` bits each, one after the other without gaps."""
    packed = np.zeros(8 * len(values) + 64, np.uint8)
    n = L.packw(p_(np.ascontiguousarray(values, np.uint64)), l_(len(values)), width, p_(packed))
    return packed[:n].tobytes()


def _compress_stream(raw):
    """A stream as it is stored: (coding, bytes). It is stored as it is if Huffman coding does not make it smaller."""
    if not raw: return STORED, raw
    out = np.zeros(2 * len(raw) + 700, np.uint8)
    n = L.huf_enc(p_(np.frombuffer(raw, np.uint8)), l_(len(raw)), p_(out))
    if n == -1: return ONE_VALUE, bytes(out[:1])
    return (HUFFMAN, out[:n].tobytes()) if 0 < n < len(raw) else (STORED, raw)


def encode_block(recv_ns, exch_us, n_bids, n_asks, price, size, level=19, digits=None, refs=False, slot=False, step=None):
    """Encode some messages as one block, which can be read without the others (docs/SPEC.md section 3).

    Parameters
    ----------
    recv_ns, exch_us, n_bids, n_asks : array of int, one per message
    price, size : array of int, one per row
        The rows of each message, bids best first, then asks best first.
    level : int
        Not used any more; kept for older callers.
    digits : int, optional
        Given if the sizes were rounded to so many digits, which changes how the C encoder models them.
    refs : bool
        Let a price refer to one seen shortly before.
    slot : {False, True, 'undo'}
        How a size may refer to the one stored last at its price.
    step : bool, optional
        See ``steps`` in `carnet.block_times.encode`.

    Returns
    -------
    block : bytes
    sizes : dict
        The bytes each stream takes, by the names in ``NAMES``.
    """
    row_streams, refs_used = _encode_rows(n_bids, n_asks, price, size, digits, refs, slot)
    times = block_times.encode(recv_ns, exch_us, step)
    streams = [*_c1(n_bids), *_c1(n_asks), times.gap_high, times.delay_high, times.escapes, _pack_bits(times.low_bits, times.low_bits_width), *row_streams]
    stored = [_compress_stream(raw) for raw in streams]
    header = struct.pack('<4sqqqqqqII', b'OBB6', len(recv_ns), len(price), times.first_us, times.smallest_gap, times.smallest_delay, times.unit,
                         len(stored), times.flags | (REFS_USED_FLAG if refs_used else 0))
    stream_heads = b''.join(struct.pack('<BII', coding, len(data), len(raw)) for (coding, data), raw in zip(stored, streams))
    return header + stream_heads + b''.join(data for _, data in stored), {name: len(data) for name, (_, data) in zip(NAMES, stored)}


def round_sizes(q,d):
    q=np.asarray(q,np.int64);e=np.maximum(np.floor(np.log10(np.maximum(q,1))).astype(int)-d+1,0);u=10**e;return np.where(q>0,(q+u//2)//u*u,0)
class _Done:
    """A finished result, so that code written for futures also runs without a thread pool."""
    def __init__(s,v): s.v=v
    def result(s): return s.v
def _threads():
    """threads the writers and readers may use: CARNET_THREADS if set (1 = single-threaded), else every core"""
    try: return max(1,int(os.environ['CARNET_THREADS']))
    except (KeyError,ValueError): return os.cpu_count() or 1
def _refs_per_block(refs):
    """True if write(refs=...) asks for price references to be chosen per block, False if it forces them on or off."""
    if not isinstance(refs,str): return False
    if refs!=REFS_PER_BLOCK: raise ValueError('refs must be False, True or %r'%REFS_PER_BLOCK)
    return True
class _BlockEncoder:
    """The blocks of one write(): encodes a whole block, or the sampled prefix of one, with a given size kind and reference setting.
    Blocks are independent and the C encoder releases the GIL, so encodes run in parallel when threads allow; the bytes do not change."""
    def __init__(s,T,ex,nb,na,P,q,cut,J,level,digits,step):
        s.cols=(T,ex,nb,na,P,q);s.cut=cut;s.J=J;s.level=level;s.digits=digits;s.step=step
        s.pool=ThreadPoolExecutor(_threads()) if _threads()>1 else None
    def _encode(s,a,e,sl,rf):
        """messages a to e (rows J[a] to J[e]) as one block: (bytes, stream sizes)"""
        T,ex,nb,na,P,q=s.cols;m=slice(a,e);j=slice(s.J[a],s.J[e])
        return encode_block(T[m],ex[m],nb[m],na[m],P[j],q[j],s.level,s.digits,rf,sl,s.step)
    def messages(s,i):
        """the number of messages in block i"""
        return s.cut[i+1]-s.cut[i]
    def block(s,i,sl,rf):
        """block i encoded with size kind sl and price references rf: (bytes, stream sizes)"""
        return s._encode(s.cut[i],s.cut[i+1],sl,rf)
    def prefix_size(s,i,sl,rf):
        """the size in bytes of block i's sampled prefix, encoded with size kind sl and price references rf"""
        return len(s._encode(s.cut[i],s.cut[i]+s.messages(i)//PREFIX_SHARE,sl,rf)[0])
    def submit(s,f,*x):
        """f(*x), in the thread pool if there is one: something with .result()"""
        return s.pool.submit(f,*x) if s.pool else _Done(f(*x))
    def close(s):
        """waits for the encodes still running and frees the threads"""
        if s.pool: s.pool.shutdown()
def _for_group(opts,i,value):
    """sets opts of every block in the group that block i heads"""
    for b in range(i,min(i+GROUP_BLOCKS,len(opts))): opts[b]=value
def _group_heads(bk,nbk):
    """the first block of each group whose prefix is a fair sample"""
    return [i for i in range(0,nbk,GROUP_BLOCKS) if bk.messages(i)>=HEAD_MIN_MESSAGES]
def _settle_kinds(bk,heads,kinds,rf,done):
    """Sets, per group, the size kinds worth a full encode from the 'size before' / plain ratio of its head's prefix. The head's 'size before'
    encode is started meanwhile (into done): it is needed unless the group turns out 'plain only', which is rare.
    Returns the prefix sizes, {(block, kind): bytes}."""
    r=[(bk.submit(bk.prefix_size,i,False,rf),bk.submit(bk.prefix_size,i,'undo',rf)) for i in heads]
    for i in heads: done[(i,'undo',rf)]=bk.submit(bk.block,i,'undo',rf)
    for (f0,f1),i in zip(r,heads):
        ratio=f1.result()/f0.result()
        _for_group(kinds,i,('undo',) if ratio<UNDO_ONLY_BELOW else (False,) if ratio>PLAIN_ONLY_ABOVE else (False,'undo'))
    return {(i,sl):f.result() for (f0,f1),i in zip(r,heads) for sl,f in ((False,f0),('undo',f1))}
def _settle_refs(bk,heads,kinds,refsets,sizes):
    """Sets, per group, whether price references are worth a full encode: only if they make its head's prefix, in the size kind tried first,
    smaller than REFS_TRY_BELOW of its size without them. sizes: the prefix sizes _settle_kinds already has."""
    kb=[kinds[i][0] for i in heads]
    r=[(bk.submit(bk.prefix_size,i,k,True),sizes.get((i,k)) or bk.submit(bk.prefix_size,i,k,False)) for i,k in zip(heads,kb)]
    for (f2,f0),i in zip(r,heads):
        ratio=f2.result()/(f0 if isinstance(f0,int) else f0.result())
        _for_group(refsets,i,(False,True) if ratio<REFS_TRY_BELOW else (False,))
def _both_open(kinds,refsets,i):
    """True if block i still has both slower features open"""
    return len(kinds[i])==2 and len(refsets[i])==2
def _smaller(res,k,than):
    """True if the encode k is more than 3% (FEATURE_GAIN) smaller than the encode than"""
    return len(res[k][0])<FEATURE_GAIN*len(res[than][0])
def _encode_open(bk,kinds,refsets,done):
    """Every block encoded in full in each option still open: {(block, kind, refs): (bytes, stream sizes)}. 'Size before' and price references
    together are encoded only where each alone earns its keep, because they catch the same returning sizes (on every block of the
    development hours, the second gained less on top of the first than it did alone)."""
    first=[(i,sl,rf) for i in range(len(kinds)) for sl in kinds[i] for rf in refsets[i] if not (_both_open(kinds,refsets,i) and sl and rf)]
    futs={k:done.get(k) or bk.submit(bk.block,*k) for k in first}
    res={k:f.result() for k,f in futs.items()}
    late=[i for i in range(len(kinds)) if _both_open(kinds,refsets,i) and _smaller(res,(i,'undo',False),(i,False,False))
          and _smaller(res,(i,False,True),(i,False,False))]
    lf={(i,'undo',True):bk.submit(bk.block,i,'undo',True) for i in late};res.update({k:f.result() for k,f in lf.items()})
    return res
def _marginal_choice(res,i,refsets):
    """The encode kept for block i: starting from the cheapest to read, each slower feature is added only while it makes the block
    more than 3% (FEATURE_GAIN) smaller than the best option without it. Returns (bytes, stream sizes)."""
    size=lambda k:len(res[(i,)+k][0])
    cur=(False,refsets[i][0]) if (i,False,refsets[i][0]) in res else ('undo',refsets[i][0])
    while True:
        nxt=[k for k in (('undo',cur[1]) if cur[0] is False else None,(cur[0],True) if cur[1] is False else None) if k is not None and (i,)+k in res]
        ok=[k for k in nxt if size(k)<FEATURE_GAIN*size(cur)]
        if not ok: return res[(i,)+cur]
        cur=min(ok,key=size)
def _choose_blocks(bk,nbk,slot,refs):
    """Every block encoded with the options write() keeps for it: a list of (bytes, stream sizes).
    Steps: the options open per block, a sampled prefix per group to close the clear-cut ones, full encodes of the rest, then the choice."""
    per_block=_refs_per_block(refs);rf=False if per_block else bool(refs)
    kinds=[(False,) if slot is False else ('undo',) if slot is True else (False,'undo')]*nbk      # size kinds still open per block
    refsets=[(False,True) if per_block else (rf,)]*nbk                                               # price references off / on still open
    done={};heads=_group_heads(bk,nbk) if nbk>=2 and (slot is None or per_block) else []
    if heads:
        sizes=_settle_kinds(bk,heads,kinds,rf,done) if slot is None else {}
        if per_block: _settle_refs(bk,heads,kinds,refsets,sizes)
    res=_encode_open(bk,kinds,refsets,done)
    return [_marginal_choice(res,i,refsets) for i in range(nbk)]
def write(T,ex,nb,na,P,q,chunk_s=600,digits=None,level=19,stats=None,refs=False,heartbeats=None,order=None,order_max=None,slot=None,step=None,_ordered=False):
    """Encode price-level updates as a Carnet file: independent blocks of ``chunk_s`` seconds of receive time, then optional sections.

    Parameters
    ----------
    T, ex : array of int, one per message
        Receive time in nanoseconds and exchange time in microseconds.
    nb, na : array of int, one per message
        The number of bid and ask rows of each message.
    P, q : array of int, one per row
        Prices in ticks (positive, below 2^30) and sizes (0 to 2^56). Inside a message, bids strictly best first, then asks
        strictly best first.
    chunk_s : int, default 600
        Seconds of receive time per block.
    digits : int, optional
        Round sizes to this many significant digits (lossy); None keeps them exact.
    level : int, default 19
        zstd level of the streams that use it.
    stats : dict, optional
        If given, the bytes of each stream are added to it, by stream name.
    refs : {False, True, 'auto'}, default False
        Price references: a price may be given by naming an earlier row (a cancel names the row that placed the order; an order
        placed again names its first placing). Smaller files where orders come and go at the same prices, but blocks that use
        them are read row by row instead of eight rows at a time. False never uses them; True always does; ``'auto'``
        (REFS_PER_BLOCK) is a size-over-speed setting that keeps them in each block only where they make it more than 3%
        smaller (on the development hours: 5.3 and 5.6% smaller Coinbase BTC files that read 26 to 35% slower and write 60%
        slower, bench/results/r88_block_refs.txt).
    heartbeats : dict of arrays, optional
        Heartbeat lines to keep (recv_ns, time_us, sequence, last_trade_id), stored in their own section.
    order : array of int, optional
        For each row, its position in the feed's listing of its message (see sort_feed); stored so that
        ``read(feed_order=True)`` gives the feed's own order back. Needs exact sizes.
    order_max : int, optional
        Keep that order only for sides of at most this many rows (8 suits Coinbase, whose listing still follows the order of
        events there, and costs a tenth as much).
    slot : {None, False, True}, default None
        Sizes may be given as the change from the last size at the same price, or as that price's size before the last (feeds
        where a level's size keeps changing, such as a top-of-book window). None chooses per block, only where it saves more
        than 3%; True always; False never.
    step : {None, False, True}, default None
        The exchange time as its step from the previous message instead of its distance from the receive time. None chooses
        per block, whichever is smaller.

    Returns
    -------
    bytes
        The whole file. The bytes do not depend on the number of threads (CARNET_THREADS).

    Raises
    ------
    ValueError
        If the rows of a message are not in book order, a price or size is out of range, `order` is not an arrangement of
        each message, or `refs` is not False, True or 'auto'.

    Examples
    --------
    >>> import numpy as np
    >>> T = np.array([1_000_000_000, 1_000_050_000])
    >>> buf = write(T, T // 1000 - 5, np.array([1, 1]), np.array([1, 1]), np.array([99, 101, 100, 102]), np.array([5, 6, 7, 8]))
    >>> read(buf)['price'].tolist()
    [99, 101, 100, 102]
    """
    T=np.asarray(T,np.int64);ex=np.asarray(ex,np.int64);nb=np.asarray(nb,np.int64);na=np.asarray(na,np.int64);P=np.asarray(P,np.int64);q=np.asarray(q,np.int64)
    if len(P)>1 and not _ordered:      # _ordered: the caller has already checked this (carnet.write does, in one pass of its own)
        J0=np.r_[0,np.cumsum(nb+na)][:-1];st=np.zeros(len(P)+1,bool);st[J0]=True;st[J0+nb]=True;bid=np.zeros(len(P)+1,np.int8);np.add.at(bid,J0,1);np.add.at(bid,J0+nb,-1);bid=np.cumsum(bid)[:len(P)]>0
        d=np.diff(P);ok=st[1:len(P)]|np.where(bid[1:],d<0,d>0)
        if not ok.all(): raise ValueError('inside each message, bids must be strictly best-first, then asks strictly best-first')
    if (q<0).any() or (q>=2**56).any() or (P<=0).any() or (P>=2**30).any(): raise ValueError('prices must be positive ticks below 2^30 and sizes between 0 and 2^56')
    if digits: q=round_sizes(q,digits)
    c=(T-T[0])//(chunk_s*10**9);cut=np.r_[0,np.flatnonzero(np.diff(c))+1,len(T)];J=np.r_[0,np.cumsum(nb+na)];out=[]
    bk=_BlockEncoder(T,ex,nb,na,P,q,cut,J,level,digits,step)
    try: blocks=_choose_blocks(bk,len(cut)-1,slot,refs)
    finally: bk.close()
    for i,(x,st_) in enumerate(blocks):
        out.append((int(T[cut[i]]),x,int(J[cut[i+1]]-J[cut[i]])))
        if stats is not None:
            for kk,v in st_.items(): stats[kk]=stats.get(kk,0)+v
    head=FILE_MARKER+struct.pack('<I',len(out))+b''.join(struct.pack('<qqqQ',t,len(x),r,_xxh(x)) for t,x,r in out)
    tail=_section(b'HBT1',_pack_cols(heartbeats,HB_COLS)) if heartbeats is not None else b''
    if order is not None:
        if digits: raise ValueError('order needs exact sizes')
        order=np.asarray(order,np.int64);J0=J[:-1];bidrow=np.zeros(len(P),bool);rowmsg=np.repeat(np.arange(len(T)),nb+na);bidrow=(np.arange(len(P))-J0[rowmsg])<nb[rowmsg]
        grouped=bool((order[bidrow]<nb[rowmsg][bidrow]).all())          # did the feed list every message's bids before its asks?
        rel=np.where(bidrow,order,order-nb[rowmsg]) if grouped else order;parts=[]
        for i in range(len(cut)-1):
            a,b=cut[i],cut[i+1];G=np.ascontiguousarray(np.c_[nb[a:b],na[a:b]].ravel() if grouped else (nb[a:b]+na[a:b]),np.uint32);o_=np.ascontiguousarray(rel[J[a]:J[b]],np.uint32);buf_=np.zeros(8*len(o_)+64,np.uint8)
            if len(o_) and (rel[J[a]:J[b]]<0).any(): raise ValueError('order is not an arrangement of each message')
            k_=L.perm_enc(p_(G),l_(len(G)),p_(o_),p_(buf_),l_(int(order_max or 0)))
            if k_<0: raise ValueError('order is not an arrangement of each message')
            parts.append(buf_[:k_].tobytes())
        tail+=_section(b'ORD1',struct.pack('<BII',int(grouped),int(order_max or 0),len(parts))+b''.join(struct.pack('<I',len(x)) for x in parts)+b''.join(parts))
    return head+struct.pack('<Q',_xxh(head))+b''.join(x for _,x,_ in out)+tail
HB_COLS=('recv_ns','time_us','sequence','last_trade_id')
def _xxh(b): return L.carnet_xxh(bytes(b),l_(len(b)))
def _section(tag,payload): body=tag+struct.pack('<Q',len(payload))+payload;return body+struct.pack('<Q',_xxh(body))
def _pack_cols(d,names):
    """Whole-number columns of equal length: each as zigzag differences in 7-bit groups (low group first, top bit = more follow), then Huffman."""
    n=len(d[names[0]]);out=[struct.pack('<I',n)]
    for k in names:
        v=np.asarray(d[k],np.int64)
        if len(v)!=n: raise ValueError('columns differ in length')
        dv=np.diff(v,prepend=0);z=((dv<<1)^(dv>>63)).astype(np.uint64);bs=bytearray()
        for x in z.tolist():
            while x>=128: bs.append((x&127)|128);x>>=7
            bs.append(x)
        raw=bytes(bs);src=np.frombuffer(raw,np.uint8);dst=np.zeros(len(raw)*2+700,np.uint8);c=L.huf_enc(p_(src),l_(len(raw)),p_(dst)) if len(raw) else 0
        f,y=(3,bytes(dst[:1])) if c==-1 else (2,dst[:c].tobytes()) if 0<c<len(raw) else (0,raw)
        out.append(struct.pack('<BII',f,len(y),len(raw))+y)
    return b''.join(out)
def _unpack_cols(b,names):
    n=struct.unpack_from('<I',b,0)[0];o=4;out={}
    for k in names:
        f,st,rw=struct.unpack_from('<BII',b,o);o+=9;y=b[o:o+st];o+=st
        if len(y)!=st or rw>16*n+16: raise ValueError('damaged section')
        if f==0: raw=y
        elif f==3: raw=y[:1]*rw
        elif f==2:
            dst=np.zeros(rw+64,np.uint8);src=np.frombuffer(y+bytes(64),np.uint8)
            if L.huf_dec_n(p_(src),l_(len(y)),p_(dst),l_(rw))<0: raise ValueError('damaged section')
            raw=dst[:rw].tobytes()
        else: raise ValueError('damaged section')
        a=np.frombuffer(raw,np.uint8);last=np.flatnonzero(a<128)
        if len(last)!=n or (n and last[-1]!=len(a)-1): raise ValueError('damaged section')
        start=np.r_[0,last[:-1]+1];z=np.zeros(n,np.uint64)
        for sft in range(10):
            idx=start+sft;ok=idx<=last
            if not ok.any(): break
            z[ok]|=(a[idx[ok]]&127).astype(np.uint64)<<np.uint64(7*sft)
        dv=(z>>np.uint64(1)).astype(np.int64)^-(z&np.uint64(1)).astype(np.int64);out[k]=np.cumsum(dv)
    return out
def _index(buf,verify=True):
    if len(buf)<8 or buf[:4]!=FILE_MARKER: raise ValueError('not a carnet file')
    k=struct.unpack_from('<I',buf,4)[0];hl=8+32*k
    if hl+8>len(buf): raise ValueError('damaged file: block index runs past the end')
    if verify and struct.unpack_from('<Q',buf,hl)[0]!=_xxh(buf[:hl]): raise ValueError('damaged file: the block index fails its checksum')
    e=[struct.unpack_from('<qqqQ',buf,8+32*i) for i in range(k)];o=hl+8
    for i,(t,ln,r,h) in enumerate(e):
        if ln<64 or r<0 or o+ln>len(buf): raise ValueError('damaged file: block %d runs past the end'%i)
        o+=ln
    return e,hl+8,o
def sections(buf,verify=True):
    """The tagged sections after the last block, as {tag: payload}."""
    return sections_later(buf,verify)[0]
def sections_later(buf,verify=True,later=()):
    """sections(), except that the sections tagged in later are neither copied (their payload is a memoryview of buf) nor checked:
    returns ({tag: payload}, {tag: check}), where check() raises ValueError if that section fails its checksum. A reader can then
    run the check beside decoding the section, as long as it runs it before it returns anything (the decoders reject damage
    without crashing, but only the checksum tells a damaged section from a good one)."""
    e,o0,o=_index(buf,verify);out={};checks={}
    while o<len(buf):
        if o+20>len(buf): raise ValueError('damaged file: a section runs past the end')
        tag=bytes(buf[o:o+4]);ln=struct.unpack_from('<Q',buf,o+4)[0]
        if o+20+ln>len(buf): raise ValueError('damaged file: a section runs past the end')
        if tag in later:
            out[tag]=memoryview(buf)[o+12:o+12+ln]
            if verify: checks[tag]=_section_check(buf,o,ln,tag)
        else:
            if verify and struct.unpack_from('<Q',buf,o+12+ln)[0]!=_xxh(buf[o:o+12+ln]): raise ValueError('damaged file: section %r fails its checksum'%tag)
            out[tag]=bytes(buf[o+12:o+12+ln])
        o+=20+ln
    return out,checks
def _section_check(buf,o,ln,tag):
    def check():      # hashes the section where it lies in buf: no copy (ctypes releases the GIL during the hash)
        a=np.frombuffer(buf,np.uint8)
        if struct.unpack_from('<Q',buf,o+12+ln)[0]!=L.carnet_xxh(a.ctypes.data+o,l_(12+ln)): raise ValueError('damaged file: section %r fails its checksum'%tag)
    return check
def extra_section(cols):
    """A section holding named whole-number columns (one value per message, or any other length): append its bytes to what write() returned.
    Each column is stored as differences, so a column that counts up by one costs nothing; pass np.cumsum(x) for a column x that is small noise."""
    names=list(cols);head=struct.pack('<H',len(names))+b''.join(struct.pack('<B',len(k.encode()))+k.encode() for k in names)
    return _section(b'XTR1',head+b''.join(_pack_cols({k:cols[k]},(k,)) for k in names))
def read_extra(buf,verify=True,_secs=None):
    """The columns of extra_section() as a dict (None if the file has none)."""
    s=(_secs if _secs is not None else sections(buf,verify)).get(b'XTR1')
    if s is None: return None
    k=struct.unpack_from('<H',s,0)[0];o=2;names=[]
    for _ in range(k): ln=s[o];names.append(s[o+1:o+1+ln].decode());o+=1+ln
    out={}
    for nm in names:
        f,st,rw=struct.unpack_from('<BII',s,o+4);out.update(_unpack_cols(s[o:o+13+st],(nm,)));o+=13+st
    return out
def lines_section(positions,lines):
    """A section holding lines of text kept as they are (LIN1): their line numbers in the recording, and the lines in one Zstandard frame."""
    pos=_pack_cols({'pos':np.asarray(positions,np.int64)},('pos',));return _section(b'LIN1',struct.pack('<I',len(pos))+pos+zs.ZstdCompressor(level=19).compress(b''.join(lines)))
def read_lines(buf,verify=True):
    """(line numbers, lines) of lines_section(); two empty lists if the file has none."""
    s=sections(buf,verify).get(b'LIN1')
    if s is None: return [],[]
    k=struct.unpack_from('<I',s,0)[0];pos=_unpack_cols(s[4:4+k],('pos',))['pos'].tolist()
    if pos:
        try: cs=zs.frame_content_size(s[4+k:])
        except zs.ZstdError: raise ValueError('damaged section')
        if cs<0 or cs>1<<32: raise ValueError('damaged section')                 # the writer always records the size; refuse absurd ones
    lines=zs.ZstdDecompressor().decompress(s[4+k:],max_output_size=1<<32).splitlines(keepends=True) if pos else []
    if len(lines)!=len(pos): raise ValueError('damaged section')
    return pos,lines
def read_heartbeats(buf,verify=True):
    """The heartbeat lines given to write(): recv_ns, time_us, sequence, last_trade_id (None if the file has none)."""
    s=sections(buf,verify).get(b'HBT1');return None if s is None else _unpack_cols(s,HB_COLS)
def read(buf,threads=1,start=None,end=None,flat=True,verify=True,feed_order=False,counts=False,changes=False,_secs=None):
    """Decode the price-level blocks of a Carnet file.

    Parameters
    ----------
    buf : bytes-like
        The whole file.
    threads : int, default 1
        Threads that decode blocks side by side.
    start, end : int, optional
        Receive times (ns): only the blocks that overlap [start, end) are decoded. Whole blocks are returned.
    flat : bool, default True
        True: one row per update with recv_ns, exch_us, side (1 bid), price, size. False: exactly what write() was given,
        recv_ns, exch_us, n_bids, n_asks per message and price, size per update (less memory to fill, so faster).
    verify : bool, default True
        Check the checksums (XXH64 of the index and of every block read).
    feed_order : bool, default False
        Return the rows of each message as the feed listed them (needs a file written with ``order=...``); otherwise bids
        best first, then asks best first.
    counts : bool, default False
        With flat=True, also return the per-message columns msg_recv_ns, msg_exch_us, n_bids and n_asks from the same pass.
    changes : bool, default False
        A block with flag bit 17 stores changes between whole snapshots (docs/SPEC.md section 3b), which only
        `carnet.snapshots.read` (and so `carnet.read`) turns back into snapshots. Without this such a block raises
        ValueError; with it the stored change rows are returned as they are, with 'blocks': (messages, rows, flags) of each
        block read.

    Returns
    -------
    dict of ndarray
        The columns named above.

    Raises
    ------
    ValueError
        If the file is damaged (a checksum, the index or a block disagrees), a block sets a reserved flag bit, or a block
        of snapshot changes is read without ``changes=True``.
    """
    e,o,_=_index(buf,verify);k=len(e);sel=[];n=0;M=0;mv=np.frombuffer(buf,np.uint8);b0=mv.ctypes.data
    for i,(t,ln,r,hsh) in enumerate(e):
        nx=e[i+1][0] if i+1<k else 1<<62
        if (end is None or t<end) and (start is None or nx>start):
            if verify and L.carnet_xxh(b0+o,l_(ln))!=hsh: raise ValueError('damaged file: block %d fails its checksum'%i)
            if L.carnet_rows(b0+o)!=r: raise ValueError('damaged file: block %d disagrees with the index'%i)
            ms=L.carnet_msgs(b0+o);fl=struct.unpack_from('<I',buf,o+BLOCK_FLAGS_AT)[0];sel.append((o,ln,n,r,M,i,ms,fl));n+=r;M+=ms
            if fl&SNAPSHOT_CHANGES and not changes: raise ValueError('block %d stores changes between snapshots (layout "snapshots"): read the file with carnet.read'%i)
        o+=ln
    if n+M>(len(buf)+4096)*4096: raise ValueError('damaged file: the index claims more rows than the file could hold')   # a real file is nowhere near 4096 rows per byte
    q=np.empty(n,np.int64);P=np.empty(n,np.int32);want_counts=feed_order or not flat or counts
    rvm,exm=(np.empty(M,np.int64),np.empty(M,np.int64)) if want_counts else (None,None);nbm,nam=(np.empty(M,np.uint32),np.empty(M,np.uint32)) if want_counts else (None,None)
    if flat: rv,ex=np.empty(n,np.int64),np.empty(n,np.int64);sd=np.empty(n,np.uint8)
    scan=L.carnet_scan_changes if changes else L.carnet_scan      # only a caller that rebuilds snapshots may take their change rows
    def one(a):
        o,ln,r0,r,m0=a[:5];f8=lambda x,w,i0:(x.ctypes.data+w*i0) if x is not None else None
        got=scan(b0+o,ln,f8(rv,8,r0) if flat else None,f8(ex,8,r0) if flat else None,f8(sd,1,r0) if flat else None,P.ctypes.data+4*r0,q.ctypes.data+8*r0,f8(rvm,8,m0),f8(exm,8,m0),f8(nbm,4,m0),f8(nam,4,m0))
        if got!=r: raise ValueError('bad block')
    out=dict(recv_ns=rv,exch_us=ex,side=sd,price=P,size=q) if flat else dict(recv_ns=rvm,exch_us=exm,n_bids=nbm,n_asks=nam,price=P,size=q)
    if flat and counts: out.update(msg_recv_ns=rvm,msg_exch_us=exm,n_bids=nbm,n_asks=nam)      # rows and per-message columns from one pass
    if changes: out['blocks']=[(a[6],a[3],a[7]) for a in sel]
    if threads==1 or len(sel)<2:
        for a in sel: one(a)
    else:
        with ThreadPoolExecutor(threads) as p: list(p.map(one,sel))
    if feed_order:
        s=(_secs if _secs is not None else sections(buf,verify)).get(b'ORD1')
        if s is None: raise ValueError('this file does not hold the feed order')
        grouped,kmax,nbk=struct.unpack_from('<BII',s,0);lens=struct.unpack_from('<%dI'%nbk,s,9);offs=np.r_[0,np.cumsum(lens)]+9+4*nbk;src=np.empty(n,np.uint32)
        if nbk!=len(e) or offs[-1]>len(s): raise ValueError('damaged section')
        for o,ln,r0,r,m0,i,_,_ in sel:
            ms=L.carnet_msgs(b0+o);G=np.ascontiguousarray(np.c_[nbm[m0:m0+ms],nam[m0:m0+ms]].ravel() if grouped else (nbm[m0:m0+ms]+nam[m0:m0+ms]),np.uint32);part=np.frombuffer(s[offs[i]:offs[i+1]]+bytes(16),np.uint8)
            if L.perm_dec(p_(part),l_(lens[i]),p_(G),l_(len(G)),ct.c_void_p(src.ctypes.data+4*r0),l_(kmax))<0: raise ValueError('damaged section')
            src[r0:r0+r]+=r0
        for k_ in ('price','size','side'):
            if k_ in out: out[k_]=out[k_][src]
    return out
def sort_feed(counts,is_bid,price,size):
    """Rows as a feed lists them (counts = changes per message) -> n_bids, n_asks, price, size in the stored order, and `order` for write()."""
    counts=np.asarray(counts,np.int64);is_bid=np.asarray(is_bid,bool);price=np.asarray(price,np.int64);msg=np.repeat(np.arange(len(counts)),counts);start=np.r_[0,np.cumsum(counts)][:-1]
    o=np.lexsort((np.where(is_bid,-price,price),~is_bid,msg));nb=np.bincount(msg,is_bid,len(counts)).astype(np.int64)
    return nb,counts-nb,price[o],np.asarray(size)[o],o-start[msg[o]]
