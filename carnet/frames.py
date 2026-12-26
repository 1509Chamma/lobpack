"""DataFrame layer: write a pandas or Polars table of order book data to one file, read it back as numpy, pandas or Polars.

Two standard layouts are recognised and stored with the order-book codecs; any other table is stored column by column.

levels   one row per price-level update:
         ts_recv (int ns), ts_exch (int ns), msg (int: rows of one feed message share it, consecutive), side (1 bid, -1 ask),
         price, size (integers, or decimals such as 60397.91 that are exact in some number of decimal places)
         Rows of a message must share ts_recv and ts_exch. Stored with the price-level codec (stable).
snapshots the same columns, where every message is a whole snapshot of the book (every level of the top D, or of the whole
         book), bids best first then asks best first. Stored as the levels layout, except that each ten-minute block may hold the
         changes between consecutive snapshots instead, whichever is smaller (carnet/snapshots.py). Chosen only when asked for.
itch     one row per Nasdaq ITCH order event, columns as bench/itch/itch.c writes them:
         ts, ref, new_ref, shares, price, type (ASCII A F E C X D U), side. Stored with the book-aware per-order codec
         (EXPERIMENTAL: format may change).
other    any table of integer, boolean or float columns, each column stored by itself (stable, lossless, not order-book aware).

Any extra columns next to a recognised layout are kept too. Every value comes back exactly as written, with its dtype.
Text columns are not supported yet.
"""
import inspect, json, struct, os
import numpy as np
from . import level_blocks, snapshots
from .columns import enc, dec

LEVELS = ('ts_recv', 'ts_exch', 'msg', 'side', 'price', 'size')
ITCH = ('ts', 'ref', 'new_ref', 'shares', 'price', 'type', 'side')
SCHEMA = 'frame1'

class NoSuchColumn(KeyError):
    """Raised by `read` when `columns` names a column the file does not have; a `KeyError`."""

# ------------------------------------------------------------------------------------------------ helpers
def _columns(df):
    """pandas or Polars DataFrame, or a dict of arrays -> {name: numpy array}"""
    if isinstance(df, dict): return {k: np.asarray(v) for k, v in df.items()}
    if hasattr(df, 'get_column'): return {c: df.get_column(c).to_numpy() for c in df.columns}          # Polars
    if hasattr(df, 'columns') and hasattr(df, '__getitem__'): return {c: df[c].to_numpy() for c in df.columns}  # pandas
    raise TypeError('expected a pandas or Polars DataFrame or a dict of arrays')

_threads = level_blocks._threads
from concurrent.futures import ThreadPoolExecutor

# Fewest rows for which a levels read decodes its blocks on several threads: below it starting the pool costs more than the decode
# (two cores, synthetic files of three blocks: 2 threads lose up to 100k rows, break even near 200k, win by 1.17x at 500k). Real
# files decode more slowly per row than the synthetic ones, so their true break-even is at fewer rows.
LEVELS_THREADS_MIN_ROWS = 500_000

# The file description (column names, dtypes, scales). From 0.25 it is written as compact JSON compressed with zstd in a
# section tagged MTZ1; files from 0.23 and 0.24 hold plain JSON in a section tagged META, and both are read.
def _meta_section(meta):
    import zstandard as _zs
    raw = json.dumps(meta, separators=(',', ':')).encode()
    return b'MTZ1', _zs.ZstdCompressor(level=19, write_checksum=False).compress(raw)      # the section has its own XXH64

_META_CACHE = {}
def _meta_of(secs):
    """the description dict, or None if the file has none (a fresh copy each call: callers may change it)"""
    if b'MTZ1' in secs:
        z = bytes(secs[b'MTZ1']); hit = _META_CACHE.get(z)        # the same description bytes give the same dict
        if hit is not None: return json.loads(hit)
        import zstandard as _zs
        try:
            n = _zs.frame_content_size(z)
        except _zs.ZstdError:
            raise ValueError('damaged file description')
        if not 0 <= n <= 1 << 20: raise ValueError('damaged file description')
        try:
            raw = _zs.ZstdDecompressor().decompress(z, max_output_size=1 << 20); m = json.loads(raw)
        except (_zs.ZstdError, ValueError, UnicodeDecodeError):
            raise ValueError('damaged file description')
        if len(_META_CACHE) > 256: _META_CACHE.clear()
        _META_CACHE[z] = raw; return m
    if b'META' in secs: return json.loads(secs[b'META'])
    return None

def meta(src):
    """The description of a file written by `write`.

    Parameters
    ----------
    src : str, os.PathLike or bytes
        A path, or the bytes of a file.

    Returns
    -------
    dict
        The layout (``'levels'``, ``'itch'`` or ``'columns'``), the rows, the columns in order with their dtypes, and, if a
        table was stored as ``'columns'`` because it broke a rule of its layout, the reason under ``'note'``.

    Raises
    ------
    ValueError
        If the file was not written by `write`.
    """
    buf = src if isinstance(src, (bytes, bytearray, memoryview)) else open(src, 'rb').read()
    m = _meta_of(level_blocks.sections(buf))
    if m is None: raise ValueError('not a DataFrame file (written by carnet.write): no description section')
    return m

def _as_ints(v):
    """(integers, decimals, kind) for a numeric column, exactly: floats are scaled by 10**d for the smallest d (<= 12) that
    makes every value a whole number and gives the same float back; otherwise their 64-bit patterns are stored."""
    v = np.asarray(v)
    if v.dtype == bool: return v.astype(np.int64), 0, 'bool'
    if v.dtype.kind in 'iu':
        if v.dtype == np.uint64 and len(v) and v.max() >= 2**63: return v.view(np.int64), 0, 'u64bits'
        return v.astype(np.int64, copy=False), 0, 'int'
    if v.dtype.kind == 'f':
        x = v.astype(np.float64)
        if np.isfinite(x).all() and (np.abs(x) < 1e15).all():
            for d in range(13):
                q = np.round(x * 10.0 ** d)
                if np.abs(q).max(initial=0) < 2**53 and np.array_equal(q / 10.0 ** d, x) and np.array_equal(np.signbit(q), np.signbit(x)): return q.astype(np.int64), d, 'dec'
        return x.view(np.int64), 0, 'f64bits'
    raise TypeError('column of dtype %s is not supported (only integers, booleans and floats)' % v.dtype)

def _from_ints(q, d, kind, dtype):
    if kind == 'bool': return q.astype(bool)
    if kind == 'u64bits': return q.view(np.uint64)
    if kind == 'f64bits': return q.view(np.float64).astype(dtype)
    if kind == 'dec': return (q / 10.0 ** d).astype(dtype)
    return q.astype(dtype, copy=False)

def _zz(x): x = np.asarray(x, np.int64); return ((x << 1) ^ (x >> 63)).astype(np.uint64)
def _uz(u): u = np.asarray(u, np.uint64); return (u >> np.uint64(1)).astype(np.int64) ^ -(u & np.uint64(1)).astype(np.int64)

def _int_col(v):
    """one whole-number column: the smaller of its values and its differences, zigzag coded, then the whole-number coder"""
    v = np.asarray(v, np.int64)
    a = enc(_zz(v)); b = enc(_zz(np.diff(v, prepend=np.int64(0)))) if len(v) else a
    return (b'\0' + a) if len(a) <= len(b) else (b'\1' + b)

def _int_col_back(b, o):
    mode = b[o]; v, o = dec(b, o + 1); x = _uz(v)
    return (np.cumsum(x) if mode == 1 else x), o

def _pack_generic(cols):
    """{name: int64 array} -> bytes: a header with each column's name and byte length (so a reader can skip columns), then the columns"""
    names = list(cols); bodies = [_int_col(cols[k]) for k in names]
    head = struct.pack('<H', len(names)) + b''.join(struct.pack('<H', len(k.encode())) + k.encode() + struct.pack('<Q', len(x)) for k, x in zip(names, bodies))
    return head + b''.join(bodies)

def _unpack_generic(b, want=None):
    k = struct.unpack_from('<H', b, 0)[0]; o = 2; names = []
    for _ in range(k):
        ln = struct.unpack_from('<H', b, o)[0]; names.append((b[o + 2:o + 2 + ln].decode(), struct.unpack_from('<Q', b, o + 2 + ln)[0])); o += 10 + ln
    out = {}
    for nm, size in names:
        if o + size > len(b): raise ValueError('damaged section')
        if want is None or nm in want:
            v, o2 = _int_col_back(b, o)
            if o2 != o + size: raise ValueError('damaged section')
            out[nm] = v
        o += size
    return out

def _container(sections):
    head = level_blocks.FILE_MARKER + struct.pack('<I', 0); out = head + struct.pack('<Q', level_blocks._xxh(head))
    return out + b''.join(level_blocks._section(t, p) for t, p in sections)

# ------------------------------------------------------------------------------------------------ levels
def _levels_ok(c):
    n = len(c['price'])
    if n == 0: return 'empty table'
    msg = c['msg'].astype(np.int64)
    if (np.diff(msg) < 0).any(): return 'msg must not decrease'
    new = np.r_[True, msg[1:] != msg[:-1]]; st = np.flatnonzero(new); grp = np.cumsum(new) - 1
    for k in ('ts_recv', 'ts_exch'):
        if (c[k][st][grp] != c[k]).any(): return 'rows of one message must share %s' % k
    R = c['ts_recv'][st]
    if (np.diff(R) < 0).any() or R.min() < 0 or R.max() >= 2**62: return 'ts_recv must not decrease and must be in [0, 2**62)'
    if not np.isin(c['side'], (1, -1)).all(): return 'side must be 1 (bid) or -1 (ask)'
    return None

def _write_levels(c, extra, snap=False):
    # temporaries are dropped as soon as they are used: this runs on whole tables, so each one is a full column
    msg = c['msg'].astype(np.int64, copy=False); new = np.r_[True, msg[1:] != msg[:-1]]; st = np.flatnonzero(new); del new
    cnt = np.diff(np.r_[st, len(msg)]).astype(np.int64)
    P, pd_, pk = _as_ints(c['price']); Q, qd, qk = _as_ints(c['size'])
    if pk not in ('int', 'dec') or qk not in ('int', 'dec'): return None, 'price and size must be integers or exact decimals'
    if P.min() <= 0 or Q.min() < 0: return None, 'prices must be positive and sizes not negative'
    gp = int(np.gcd.reduce(P)); gq = int(np.gcd.reduce(Q[Q > 0])) if (Q > 0).any() else 1
    Pu = P // gp if gp != 1 else P; Qu = Q // gq if gq != 1 else Q
    if Pu.max() >= 2**30 or Qu.max() >= 2**56: return None, 'prices or sizes too large for the level codec'
    isb = c['side'] == 1
    R = c['ts_recv'][st].astype(np.int64); EX = c['ts_exch'][st].astype(np.int64)
    # rows already in book order (each message: bids best first, then asks best first) need neither sort below; strictly ordered
    # sides cannot hold the same price twice, so the duplicate check is implied too. One linear pass decides (the two
    # sorts were about a fifth of the write time).
    if len(Pu) > 1:
        same = msg[1:] == msg[:-1]; b0, b1 = isb[:-1], isb[1:]; d = Pu[1:] - Pu[:-1]
        inorder = bool((~same | (b0 & b1 & (d < 0)) | (b0 & ~b1) | (~b0 & ~b1 & (d > 0))).all()); del same, b0, b1, d
    else: inorder = True
    if snap and not inorder: return None, 'each snapshot must list its bids best first, then its asks best first, each price once'
    if inorder:
        nb = np.bincount(np.repeat(np.arange(len(cnt)), cnt), isb, len(cnt)).astype(np.int64); na = cnt - nb
        Ps, qs, ident, order = Pu, Qu, True, None; del isb
    else:
        key = np.repeat(np.arange(len(cnt), dtype=np.int64) * 2, cnt); key += isb; key <<= 31; key |= Pu      # one number per (message, side, price); Pu < 2**30
        key.sort()
        dup = len(key) > 1 and bool((key[1:] == key[:-1]).any()); del key
        if dup: return None, 'a message lists the same side and price twice'
        nb, na, Ps, qs, order = level_blocks.sort_feed(cnt, isb, Pu, Qu); del isb, Pu, Qu
        pos = np.arange(len(P)); pos -= np.repeat(st, cnt); ident = bool(np.array_equal(order, pos)); del pos
    if snap: body = snapshots.write(R, EX // 1000, nb, na, Ps, qs)
    else: body = level_blocks.write(R, EX // 1000, nb, na, Ps, qs, order=None if ident else order, _ordered=True)      # in book order: checked or sorted above
    xc = {}
    if (EX % 1000).any(): xc['exch_rem'] = np.cumsum(EX % 1000)
    first = int(msg[st][0]); ids = msg[st]
    if not np.array_equal(ids, first + np.arange(len(ids))): xc['msg_id'] = ids
    if xc: body += level_blocks.extra_section(xc)
    meta = dict(layout='snapshots' if snap else 'levels', price_decimals=pd_, size_decimals=qd, price_unit=gp, size_unit=gq, first_msg=first,
                exch_rem='exch_rem' in xc, msg_ids='msg_id' in xc, dtypes={k: str(c[k].dtype) for k in LEVELS})
    return body, meta

def _levels_threads(rows):
    """threads for decoding a levels file of `rows` rows: the allowed number from `_threads()` once the file is big enough to pay for them, else 1"""
    return _threads() if rows >= LEVELS_THREADS_MIN_ROWS else 1

def _read_levels(buf, meta, want=None, secs=None, win=None):
    """decode the codec once, then build only the columns asked for (want=None: all), with as few copies as possible.
    win=(start, end, m0): only the blocks starting in [start, end), whose first message is message m0 of the file (write's read-back
    check); out['_msgs'] then says how many messages they hold. The blocks are decoded side by side on up to `_threads()` threads for a file of
    `LEVELS_THREADS_MIN_ROWS` rows or more; the columns are the same for any number of them."""
    need = set(LEVELS) if want is None else set(want) & set(LEVELS)
    if secs is None: secs = level_blocks.sections(buf)
    dtypes = meta['dtypes']; out = {}
    start, end, first_message = win if win else (None, None, 0)
    blocks = dict(start=start, end=end, threads=_levels_threads(meta['rows']), _secs=secs)      # which blocks to decode, and how: the same for every reader below
    if meta['layout'] == 'snapshots':      # whole snapshots, some blocks stored as changes: rebuilt per block (carnet/snapshots.py)
        decoded = snapshots.read(buf, limit=meta['rows'], **blocks)
        n_bids = decoded['n_bids'].astype(np.int64); n_asks = decoded['n_asks'].astype(np.int64); rows_in_message = n_bids + n_asks
        per_row = lambda v: np.repeat(v, rows_in_message)
        recv_ns = per_row(decoded['recv_ns']); exch_us = decoded['exch_us']; exch_us_per_row = None
        if 'side' in need: side = np.repeat(np.tile(np.array([1, -1], np.int8), len(rows_in_message)), np.c_[n_bids, n_asks].ravel())
    elif b'ORD1' in secs and need & {'side', 'price', 'size'}:      # rows in the order the feed listed them: one pass for the messages, one for the rows
        messages = level_blocks.read(buf, flat=False, **blocks); decoded = level_blocks.read(buf, feed_order=True, **blocks)
        rows_in_message = messages['n_bids'].astype(np.int64) + messages['n_asks'].astype(np.int64)
        per_row = lambda v: np.repeat(v, rows_in_message)
        recv_ns = per_row(messages['recv_ns']); exch_us = messages['exch_us']; exch_us_per_row = None
        side = np.where(decoded['side'].astype(bool, copy=False), 1, -1)
    else:      # the C reader writes the per-row times and sides itself, in the same pass as the per-message columns
        decoded = level_blocks.read(buf, flat=True, counts=True, **blocks)
        rows_in_message = decoded['n_bids'].astype(np.int64) + decoded['n_asks'].astype(np.int64)
        per_row = lambda v: np.repeat(v, rows_in_message)
        recv_ns = decoded['recv_ns']; exch_us = decoded['msg_exch_us']; exch_us_per_row = decoded['exch_us']
        if 'side' in need: side = decoded['side'].view(np.int8); side *= 2; side -= 1      # 1 bid, 0 ask -> +1, -1, in place
    messages_here = slice(first_message, first_message + len(rows_in_message))
    extras = (level_blocks.read_extra(buf, _secs=secs) or {}) if need & {'ts_exch', 'msg'} else {}
    if 'ts_recv' in need: out['ts_recv'] = recv_ns.astype(dtypes['ts_recv'], copy=False)
    if 'ts_exch' in need:
        if meta['exch_rem'] or exch_us_per_row is None:
            exch_ns = exch_us.astype(np.int64) * 1000
            if meta['exch_rem']: exch_ns += np.diff(extras['exch_rem'], prepend=0)[messages_here]
            exch_ns = per_row(exch_ns)
        else: exch_ns = exch_us_per_row; exch_ns *= 1000
        out['ts_exch'] = exch_ns.astype(dtypes['ts_exch'], copy=False)
    if 'msg' in need:
        ids = extras['msg_id'][messages_here] if meta['msg_ids'] else meta['first_msg'] + np.arange(messages_here.start, messages_here.stop)
        out['msg'] = per_row(ids).astype(dtypes['msg'], copy=False)
    if 'side' in need: out['side'] = side.astype(dtypes['side'], copy=False)
    for name in ('price', 'size'):      # stored as whole numbers of a unit, such as 25 cents
        if name in need:
            units = decoded[name].astype(np.int64, copy=False); unit = meta[name + '_unit']; decimals = meta[name + '_decimals']
            out[name] = _from_ints(units * unit if unit != 1 else units, decimals, 'dec' if decimals else 'int', dtypes[name])
    if win: out['_msgs'] = len(rows_in_message)
    return out

# ------------------------------------------------------------------------------------------------ itch (experimental)
def _ordc():
    from .experimental import ordc
    return ordc, ordc

def _write_itch(c, coder=None, index=False):
    if index: return _write_itch_indexed(c, coder)
    body, meta, ck = _write_itch_body(c, coder)
    if ck: meta['_secs'] = [(b'ORCK', ck)]      # the replay checkpoint, read only by readers with two threads
    return body, meta

def _write_itch_indexed(c, coder):
    """layout version 3: paged streams and a seek table (section ORDC) and replay checkpoints (section ORSK), for read(start=, end=)"""
    if coder not in (None, 'pcodec'): raise ValueError('index=True needs the pcodec stream coder (coder=None or coder="pcodec")')
    try:
        import pcodec  # noqa: F401  (only checks that it is installed)
    except ImportError:
        raise ImportError('index=True needs the pcodec package: pip install pcodec') from None
    from .experimental import ordc, ordc_seek
    e = np.zeros(len(c['ts']), ordc.EV)
    for k in ITCH: e[k] = c[k]
    hd, s = ordc.transform(e); del e
    body, ck = ordc_seek.encode(hd, s, _threads()); del s
    meta = dict(layout='itch', version=ordc_seek.VERSION, coder='pcodec', experimental=True, dtypes={k: str(c[k].dtype) for k in ITCH})
    if ck: meta['_secs'] = [(b'ORSK', ck)]
    return body, meta

# What files written before the project was called Carnet say for coder='builtin'
OLD_NAMES_OF_BUILTIN = ('obf', 'lobpack')

def _write_itch_body(c, coder):
    """coder 'pcodec' (version 2, default when the pcodec package is installed: 5 to 6% smaller and slightly faster to read)
    or 'builtin' (version 1: the whole-number coder of this package, no extra dependency)"""
    if coder in OLD_NAMES_OF_BUILTIN: coder = 'builtin'
    ordc, ordc_c = _ordc(); e = np.zeros(len(c['ts']), ordc.EV)
    for k in ITCH: e[k] = c[k]
    hd, s = ordc_c.transform(e); del e
    pool = ThreadPoolExecutor(2) if _threads() > 1 and hd['n'] > 100_000 else None      # the checkpoint and the streams are
    try:                                                                                # coded on two threads (Pcodec and our C code release the GIL)
        fck = pool.submit(ordc_c.checkpoint, hd, s) if pool else None
        if coder is None:                                       # pcodec when installed; on small tables (its per-stream overhead) the smaller of the two
            try:
                import pcodec  # noqa: F401  (only checks that it is installed)
                coder = 'pcodec' if hd['n'] > 15_000 else None      # was 100,000; from 17,000 events up pcodec was 3.8-5.8% smaller on every dev stock
            except ImportError: coder = 'builtin'
        if coder is None:      # the whole-number coder only if it is more than 1% smaller: pcodec files read faster at these sizes
            cand = [_write_itch_streams(ordc, hd, s, c, k) for k in ('pcodec', 'builtin')]
            out = cand[1] if len(cand[1][0]) < 0.99 * len(cand[0][0]) else cand[0]
        else: out = _write_itch_streams(ordc, hd, s, c, coder, pool)
        ck = fck.result() if fck else ordc_c.checkpoint(hd, s)       # b'' for short tables
    finally:
        if pool: pool.shutdown()
    return out + (ck,)

def _write_itch_streams(ordc, hd, s, c, coder, pool=None):
    head = struct.pack('<QQQ', hd['n'], hd['g'], hd['first'])
    if coder == 'pcodec':
        from pcodec import standalone, ChunkConfig
        one = lambda k: standalone.simple_compress(np.ascontiguousarray(s[k]).astype(np.int64), ChunkConfig(compression_level=8)) if len(s[k]) else b''
        parts = list(pool.map(one, ordc.STREAMS)) if pool else [one(k) for k in ordc.STREAMS]
        payload = head + b''.join(struct.pack('<QQ', len(s[k]), len(p)) + p for k, p in zip(ordc.STREAMS, parts))
    else:
        payload = head + b''.join(enc(s[k]) for k in ordc.STREAMS)
    return payload, dict(layout='itch', version=2 if coder == 'pcodec' else 1, coder=coder, experimental=True, dtypes={k: str(c[k].dtype) for k in ITCH})

ITCH_VERSIONS = (1, 2, 3)      # layout versions of the per-order codec this reader knows

def _itch_version(meta):
    v = meta.get('version', 1)
    if v not in ITCH_VERSIONS:
        raise ValueError('this file uses version %r of the per-order layout; this carnet reads versions %s: upgrade carnet'
                         % (v, ', '.join(map(str, ITCH_VERSIONS))))
    return v

def _read_itch(payload, meta, ck=None, seek=None, check=False, checksum=None):
    """checksum: the section's checksum check, if not run yet (it raises ValueError for a damaged section)"""
    if _itch_version(meta) == 3:
        from .experimental import ordc_seek
        e = ordc_seek.read_all(payload, seek, _threads(), check, checksum)
        return {k: e[k].astype(meta['dtypes'][k], copy=False) for k in ITCH}
    if checksum is not None: checksum()
    payload = bytes(payload)      # the version 1 and 2 readers take bytes
    ordc, ordc_c = _ordc(); n, g, first = struct.unpack_from('<QQQ', payload, 0); o = 24; s = {}
    if meta.get('coder', 'builtin') == 'pcodec':
        try:
            from pcodec import standalone
        except ImportError:
            raise ImportError('this file was written with the pcodec stream coder: pip install pcodec') from None
        parts = []
        for k in ordc.STREAMS:
            cnt, ln = struct.unpack_from('<QQ', payload, o); o += 16
            if o + ln > len(payload) or cnt > n or (ln == 0) != (cnt == 0): raise ValueError('damaged section')
            parts.append((k, cnt, o, ln)); o += ln
        if o != len(payload): raise ValueError('damaged section')
        def one(part):
            k, cnt, at, ln = part
            v = np.asarray(standalone.simple_decompress(bytes(payload[at:at + ln]))) if ln else np.zeros(0, np.int64)
            if len(v) != cnt: raise ValueError('damaged section')
            return k, (v.view(np.uint64) if v.dtype == np.int64 else v.astype(np.uint64))      # no copy
        w = min(len(parts), _threads(), 4)
        if w > 1 and len(payload) > 1 << 22:          # big files only (thread start-up costs more than it saves below ~4 MB): Pcodec releases the GIL, so the streams decode in parallel, largest first
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(w) as ex: s = dict(ex.map(one, sorted(parts, key=lambda q: -q[3])))
        else: s = dict(map(one, parts))
    else:
        e = None if (ck and _threads() > 1) else ordc_c.read_v1(payload, n)            # one C call for the whole section; None where a piece needs the Python path
        if e is not None: return {k: e[k].astype(meta['dtypes'][k], copy=False) for k in ITCH}
        for k in ordc.STREAMS: s[k], o = ordc_c.dec(payload, o)
    if ck and _threads() > 1: e = ordc_c.inverse_cols_parallel(dict(n=n, g=g, first=first), s, ck)      # two threads from the checkpoint
    else: e = ordc_c.inverse_cols(dict(n=n, g=g, first=first), s)      # one array per column, written by the C replay
    del s
    return {k: e[k].astype(meta['dtypes'][k], copy=False) for k in ITCH}

# ------------------------------------------------------------------------------------------------ part of a file
def _rows_of(rows, n):
    """(first, stop) of read(rows=...) as a clipped half-open range of row numbers"""
    if rows is None: return 0, n
    try: a, b = rows
    except (TypeError, ValueError): raise TypeError('rows must be a pair (first, stop)') from None
    a = 0 if a is None else int(a); b = n if b is None else int(b)
    if a < 0 or b < 0: raise ValueError('rows must not be negative')
    return min(a, n), max(min(a, n), min(b, n))

TIME_COLUMN = {'itch': 'ts', 'levels': 'ts_recv', 'snapshots': 'ts_recv'}
SEEK_KINDS = 'iu'      # time columns a seek table can search (signed or unsigned whole numbers); others are read whole and cut

def _read_part(buf, columns, start, end, rows):
    """read() with start/end/rows: the indexed itch path when the file has one, else a whole read cut afterwards"""
    secs = level_blocks.sections(buf); meta = _meta_of(secs)
    known = meta is not None and isinstance(meta, dict) and meta.get('schema') == SCHEMA and meta.get('layout') in (*TIME_COLUMN, 'columns')
    if not known: return _read(buf, columns)      # gives the usual error
    tcol = TIME_COLUMN.get(meta['layout'])
    if tcol is None and (start is not None or end is not None): raise ValueError('start and end need a time column; this file has none (use rows=)')
    if meta['layout'] == 'itch' and _itch_version(meta) == 3: return _read_indexed(buf, secs, meta, columns, start, end, rows)
    return _read_cut(buf, meta, columns, start, end, rows, tcol)

def _read_cut(buf, meta, columns, start, end, rows, tcol):
    """a whole read, then the rows asked for: what every partial read must equal"""
    want = None if columns is None else list(columns)
    full = _read(buf, None if want is None else list(dict.fromkeys(want + ([tcol] if tcol else []))))      # still checks the names
    n = len(next(iter(full.values()))) if full else meta['rows']; a, b = _rows_of(rows, n); keep = np.arange(a, b)
    if start is not None or end is not None:
        t = full[tcol][a:b]; m = np.ones(len(t), bool)
        if start is not None: m &= t >= start
        if end is not None: m &= t < end
        keep = keep[m]
    names = meta['order'] if want is None else [k for k in meta['order'] if k in set(want)]
    return {k: full[k][keep] if len(keep) != n else full[k] for k in names}

def _read_indexed(buf, secs, meta, columns, start, end, rows):
    """an itch file with a seek table: the event range first, then only the pages and replay it needs"""
    from .experimental import ordc_seek
    want = None if columns is None else set(columns)
    if want is not None and want - set(meta['order']): raise NoSuchColumn('no such column: %s' % ', '.join(sorted(want - set(meta['order']))))
    a, b = _rows_of(rows, meta['rows']); pg, ck = ordc_seek.open_index(secs[b'ORDC'], secs.get(b'ORSK'))
    if pg.head['n'] != meta['rows']: raise ValueError('damaged file: the description and the per-order section disagree on the row count')
    kind = np.dtype(meta['dtypes']['ts']).kind; timed = start is not None or end is not None
    if timed and kind not in SEEK_KINDS: return _read_cut(buf, meta, columns, start, end, rows, 'ts')      # not whole-number times
    tr = ordc_seek.event_range(pg, start, end, signed=kind == 'i') if timed else (0, meta['rows'])
    if tr is None: return _read_cut(buf, meta, columns, start, end, rows, 'ts')      # times go backwards somewhere: not one run of rows
    a, b = max(a, tr[0]), min(b, tr[1]); b = max(a, b); out = {}
    if want is None or want & set(ITCH):
        e = ordc_seek.read_range(pg, ck, a, b)
        out.update({k: e[k].astype(meta['dtypes'][k], copy=False) for k in ITCH})
    if b'COLS' in secs:
        ext = set(meta['extra']) if want is None else want & set(meta['extra'])
        if ext:
            g = _unpack_generic(secs[b'COLS'], ext)
            for k in ext: d, kd, dt = meta['extra'][k]; out[k] = _from_ints(g[k][a:b], d, kd, dt)
    names = meta['order'] if want is None else [k for k in meta['order'] if k in want]
    return {k: out[k] for k in names}

# ------------------------------------------------------------------------------------------------ public API
def write(df, path=None, layout='auto', coder=None, index=False):
    """Store a pandas or Polars DataFrame, or a dict of numpy arrays, as a carnet file.

    The file is read back and compared with `df`, column by column, before this returns: if anything differed, an error is
    raised and nothing is written. A path is written under a temporary name first and then renamed into place.

    Parameters
    ----------
    df : pandas.DataFrame, polars.DataFrame or dict of array-like
        The table. Every column must hold integers, booleans or floats; text columns are not supported yet.
    path : str or os.PathLike, optional
        Where to write the file. Leave it out to only get the bytes back.
    layout : {'auto', 'levels', 'snapshots', 'itch', 'columns'}, default 'auto'
        How to store the table. ``'auto'`` picks ``'levels'`` when the table has the columns ``ts_recv``, ``ts_exch``,
        ``msg``, ``side``, ``price`` and ``size``, ``'itch'`` when it has ``ts``, ``ref``, ``new_ref``, ``shares``,
        ``price``, ``type`` and ``side``, and ``'columns'`` otherwise. A table with the ``'levels'`` columns that breaks
        one of that layout's rules is stored as ``'columns'``, and the file's description records why. The ``'itch'``
        layout has no such fallback: an event type it does not know raises `ValueError`.
        ``'snapshots'`` is for sampled books, where every message is a whole snapshot of the book (every level of the top D,
        or of the whole book), bids best first, then asks best first, each price once: each ten-minute block stores the
        changes between consecutive snapshots wherever that is smaller (`carnet.snapshots`). ``'auto'`` never picks it, and
        a table that is not whole snapshots in that order is stored as ``'levels'``, with the reason in the description.
    coder : {None, 'pcodec', 'builtin'}, optional
        ``'itch'`` layout only (experimental): the coder for the event streams. By default Pcodec is used when it is
        installed and the package's own coder otherwise; ``'builtin'`` makes a file that reads without Pcodec.
    index : bool, default False
        ``'itch'`` layout only, needs Pcodec (experimental): also store a seek table and replay checkpoints, so that
        ``read(start=, end=, rows=)`` decodes only the part of the file it returns. The file is larger (docs/USAGE.md).

    Returns
    -------
    bytes
        The whole file.

    Raises
    ------
    ValueError
        If the columns differ in length, `layout` is not one of the names above, `index` is set for a layout other than ``'itch'``, or an ``'itch'`` table holds an event type other than ``A``, ``F``, ``E``,
        ``C``, ``X``, ``D`` or ``U``.
    TypeError
        If `df` is not a table, or a column is not numeric.

    See Also
    --------
    read, read_pandas, read_polars : Read the file back.

    Examples
    --------
    >>> import pandas as pd, carnet
    >>> book = pd.DataFrame({"ts_recv": [10, 10, 20], "ts_exch": [9, 9, 19], "msg": [0, 0, 1],
    ...                      "side": [1, -1, 1], "price": [100.25, 100.30, 100.25], "size": [1.5, 2.0, 0.0]})
    >>> data = carnet.write(book, "book.carnet")
    >>> carnet.read_pandas("book.carnet").equals(book)
    True
    """
    c = _columns(df); names = list(c); n = len(next(iter(c.values()))) if c else 0
    if any(len(v) != n for v in c.values()): raise ValueError('columns differ in length')
    if layout == 'auto': layout = 'levels' if set(LEVELS) <= set(c) else 'itch' if set(ITCH) <= set(c) else 'columns'
    why = None; body = None
    if layout not in ('auto', 'levels', 'snapshots', 'itch', 'columns'): raise ValueError('unknown layout %r' % layout)
    if layout == 'snapshots':
        why = _levels_ok(c)
        if not why: body, meta = _write_levels(c, None, snap=True)
        if body is None and why is None: why = meta; layout = 'levels'      # not whole snapshots in book order: stored as level updates
    if layout == 'levels':
        note = why; why = _levels_ok(c)
        if not why: body, meta = _write_levels(c, None)
        if body is None and why is None: why = meta
        if body is not None and note: meta['note'] = 'stored as levels: ' + note
    elif layout == 'itch': body, meta = _write_itch(c, coder, index)
    if index and layout != 'itch': raise ValueError('index=True applies to the itch layout only (levels files are always indexed by block)')
    if body is None:
        if layout != 'columns' and why: meta_note = 'stored column by column: ' + why
        else: meta_note = None
        meta = dict(layout='columns', note=meta_note); core = ()
    else: core = ITCH if meta['layout'] == 'itch' else LEVELS
    rest = [k for k in names if k not in core]
    ints, kinds = {}, {}
    for k in rest:
        q, d, kd = _as_ints(c[k]); ints[k] = q; kinds[k] = [d, kd, str(c[k].dtype)]
    meta.update(schema=SCHEMA, rows=n, order=names, extra=kinds)
    secs = [(b'COLS', _pack_generic(ints))] if ints else []
    extra = meta.pop('_secs', []); ms = _meta_section(meta)      # ORCK or ORSK: the codec's checkpoints
    if meta['layout'] in ('levels', 'snapshots'): out = body + b''.join(level_blocks._section(t, p) for t, p in secs) + level_blocks._section(*ms)
    elif meta['layout'] == 'itch': out = _container([(b'ORDC', body)] + extra + secs + [ms])
    else: out = _container(secs + [ms])
    _check_back(out, c, names, meta['layout'], dict(extra).get(b'ORSK'))
    if path is not None:
        tmp = str(path) + '.part'
        with open(tmp, 'wb') as f: f.write(out)
        os.replace(tmp, path)
    return out

def _check_back(out, c, names, layout, checkpoints=None):
    """Read the new file back and compare it with what was given. A levels file is checked one block (ten minutes) at a time,
    through the same code as read(), so the check never holds a whole decoded table (a third less peak memory). checkpoints:
    section ORSK of an indexed itch file, whose every checkpoint is then checked during the read (no second pass over the file)."""
    def same(k, a, b):
        if a.dtype != b.dtype or not (np.array_equal(a, b, equal_nan=True) if a.dtype.kind == 'f' else np.array_equal(a, b)):
            raise RuntimeError('internal error: column %r does not read back exactly; nothing written' % k)
    if layout not in ('levels', 'snapshots'):
        if checkpoints:
            try:      # a whole read that replays from every checkpoint and checks each one against the replay before it
                back = _read(out, None, check=True)
            except ValueError:
                raise RuntimeError('internal error: a replay checkpoint does not read back exactly; nothing written') from None
        else: back = read(out)
        for k in names: same(k, np.asarray(c[k]), back[k])
        return
    secs = level_blocks.sections(out); meta = _meta_of(secs); starts = [t for t, _, _, _ in level_blocks._index(out, True)[0]]
    core = [k for k in names if k in LEVELS]; r0 = m0 = 0
    for i, t in enumerate(starts):
        b = _read_levels(out, meta, None, secs, (t, starts[i + 1] if i + 1 < len(starts) else None, m0)); m0 += b.pop('_msgs')
        r = len(b['price'])
        for k in core: same(k, np.asarray(c[k])[r0:r0 + r], b[k])
        r0 += r; del b
    if r0 != len(next(iter(c.values()))): raise RuntimeError('internal error: the file does not read back exactly; nothing written')
    rest = [k for k in names if k not in LEVELS]
    if rest:
        back = read(out, rest)
        for k in rest: same(k, np.asarray(c[k]), back[k])

def read(src, columns=None, start=None, end=None, rows=None):
    """Read a file written by `write` into numpy arrays.

    Parameters
    ----------
    src : str, os.PathLike or bytes
        A path, or the bytes of a file.
    columns : list of str, optional
        Only these columns. Columns stored by themselves are then not decoded at all; the order-book codec's own columns are
        decoded together, but only those asked for are returned.
    start, end : int, optional
        Only the rows whose time t (``ts`` in the itch layout, ``ts_recv`` in the levels and snapshots layouts) has
        start <= t < end.
    rows : (int or None, int or None), optional
        Only rows first to stop - 1, numbered from 0. With `start` or `end` too: the rows of this range whose time is in range.

    Returns
    -------
    dict of str to numpy.ndarray
        One array per column, in the order they were written, each with the dtype it was written with. A part of a file is
        always what slicing a whole read gives: an itch file written with ``index=True`` decodes only the pages around the
        range, other files are read whole and then cut.

    Raises
    ------
    ValueError
        If the file is damaged or was not written by `write`, or `start` or `end` is given for a file without a time column.
    KeyError
        If `columns` names a column the file does not have.

    See Also
    --------
    read_pandas, read_polars : The same, as a DataFrame.
    schema : The columns and dtypes, without decoding any data.

    Examples
    --------
    >>> cols = carnet.read("book.carnet", columns=["price", "size"])
    >>> cols["price"]
    array([100.25, 100.3 , 100.25])
    """
    buf = src if isinstance(src, (bytes, bytearray, memoryview)) else open(src, 'rb').read()
    try:
        if start is not None or end is not None or rows is not None: return _read_part(buf, columns, start, end, rows)
        return _read(buf, columns)
    except (ValueError, NoSuchColumn, ImportError):
        raise
    except Exception as e:                                      # anything else from the decoders means the bytes are wrong
        raise ValueError('damaged file (%s: %s)' % (type(e).__name__, e)) from e

def _read(buf, columns, check=False):
    """check: also check every replay checkpoint of an itch file with an index against the replay (write's read-back check)"""
    secs, later = level_blocks.sections_later(buf, True, (b'ORDC',))      # an index file's reader checks the streams' checksum beside decoding
    try:
        return _read_secs(buf, secs, later, columns, check)
    finally:
        for f in later.values(): f()      # checks no reader took (a read of other columns only); its error comes first

def _read_secs(buf, secs, later, columns, check):
    meta = _meta_of(secs)
    if meta is None: raise ValueError('not a DataFrame file (written by carnet.write): no description section')
    if not isinstance(meta, dict) or meta.get('schema') != SCHEMA: raise ValueError('not a DataFrame file (written by carnet.write)')
    if meta.get('layout') not in ('levels', 'snapshots', 'itch', 'columns'):
        raise ValueError('this file uses the layout %r, which this version of carnet does not know: a newer carnet reads it' % meta.get('layout'))
    want = None if columns is None else set(columns)
    if want is not None and want - set(meta['order']): raise NoSuchColumn('no such column: %s' % ', '.join(sorted(want - set(meta['order']))))
    out = {}
    core = LEVELS if meta['layout'] in ('levels', 'snapshots') else ITCH if meta['layout'] == 'itch' else ()
    if core and (want is None or want & set(core)):          # the codec decodes its columns together
        out.update(_read_levels(buf, meta, want, secs) if core is LEVELS else _read_itch(secs[b'ORDC'], meta, secs.get(b'ORCK'), secs.get(b'ORSK'), check, later.pop(b'ORDC', None)))
    if b'COLS' in secs:
        ext = set(meta['extra']) if want is None else want & set(meta['extra'])
        if ext:
            g = _unpack_generic(secs[b'COLS'], ext)
            for k in ext: d, kd, dt = meta['extra'][k]; out[k] = _from_ints(g[k], d, kd, dt)
    names = meta['order'] if want is None else [k for k in meta['order'] if k in want]
    return {k: out[k] for k in names}

def read_pandas(src, columns=None):
    """Read a file written by `write` into a pandas DataFrame.

    Parameters
    ----------
    src : str, os.PathLike or bytes
        A path, or the bytes of a file.
    columns : list of str, optional
        Only these columns (see `read`).

    Returns
    -------
    pandas.DataFrame
        The table as written: same columns, same order, same dtypes, every value exact.

    Raises
    ------
    ValueError
        If the file is damaged or was not written by `write`.
    KeyError
        If `columns` names a column the file does not have.
    """
    import pandas as pd
    return pd.DataFrame(read(src, columns))

def read_polars(src, columns=None):
    """Read a file written by `write` into a Polars DataFrame.

    Parameters
    ----------
    src : str, os.PathLike or bytes
        A path, or the bytes of a file.
    columns : list of str, optional
        Only these columns (see `read`).

    Returns
    -------
    polars.DataFrame
        The table as written: same columns, same order, same dtypes, every value exact.

    Raises
    ------
    ValueError
        If the file is damaged or was not written by `write`.
    KeyError
        If `columns` names a column the file does not have.

    See Also
    --------
    scan_polars : A lazy query that decodes only the columns it uses.
    """
    import polars as pl
    return pl.DataFrame(read(src, columns))


def schema(src):
    """The columns of a file written by `write` and their dtypes, without decoding any data.

    No column is decoded, but a path is read into memory whole and its sections are checked, so the time and memory this
    takes grow with the size of the file.

    Parameters
    ----------
    src : str, os.PathLike or bytes
        A path, or the bytes of a file.

    Returns
    -------
    dict of str to str
        Column name to numpy dtype string, in the order the columns were written.

    Raises
    ------
    ValueError
        If the file was not written by `write`.

    Examples
    --------
    >>> carnet.schema("book.carnet")
    {'ts_recv': 'int64', 'ts_exch': 'int64', 'msg': 'int64', 'side': 'int64', 'price': 'float64', 'size': 'float64'}
    """
    buf = src if isinstance(src, (bytes, bytearray, memoryview)) else open(src, 'rb').read()
    meta = _meta_of(level_blocks.sections(buf))
    if meta is None: raise ValueError('not a DataFrame file (written by carnet.write): no description section')
    dt = dict(meta.get('dtypes', {}))
    for k, (d, kd, t) in meta['extra'].items(): dt[k] = t
    return {k: dt[k] for k in meta['order']}

def scan_polars(path):
    """A Polars LazyFrame over a file written by `write` (experimental).

    Only the columns a query uses are decoded, including columns used only in a filter: columns stored by themselves are
    skipped entirely, and the order-book codec's own columns are decoded together. Rows are handed to Polars in batches.
    This uses Polars' IO plugin interface, which Polars marks as unstable, so it may change with Polars.

    Parameters
    ----------
    path : str or os.PathLike
        The file. It is read into memory once, when this is called.

    Returns
    -------
    polars.LazyFrame

    Examples
    --------
    >>> import polars as pl
    >>> lf = carnet.scan_polars("book.carnet")
    >>> lf.filter(pl.col("side") == 1).select("price", "size").collect()  # doctest: +SKIP
    """
    import polars as pl
    if tuple(int(v) for v in pl.__version__.split('.')[:2]) < (1, 25):      # before 1.25 Polars itself gets .slice() and .tail() over such a source wrong
        raise ImportError('scan_polars needs Polars 1.25 or newer (this is %s): pip install -U polars' % pl.__version__)
    from polars.io.plugins import register_io_source
    buf = open(path, 'rb').read(); sch = schema(buf)
    pl_schema = {k: pl.Series(k, np.zeros(0, v)).dtype for k, v in sch.items()}
    def source(with_columns, predicate, n_rows, batch_size):
        cols = list(sch) if with_columns is None else list(with_columns)
        if predicate is not None:                               # the predicate may use columns that are not selected
            need = set(predicate.meta.root_names()); cols_read = cols + [c for c in sch if c in need and c not in cols]
        else: cols_read = cols
        data = read(buf, cols_read, rows=None if n_rows is None else (0, n_rows)); n = len(next(iter(data.values()))) if data else 0      # n_rows counts rows before the filter
        step = batch_size or 1_000_000
        for i in range(0, n, step):
            df = pl.DataFrame({k: v[i:i + step] for k, v in data.items()})
            if predicate is not None: df = df.filter(predicate)
            yield df.select(cols)
    label = dict(explain_name='carnet', explain_detail=str(path)) if 'explain_name' in inspect.signature(register_io_source).parameters else {}      # newer Polars only
    return register_io_source(source, schema=pl_schema, **label)
