"""EXPERIMENTAL random access for the per-order layout: paged streams, a seek table and replay checkpoints.

Layout version 3 of section ORDC stores each of the 16 streams as Pcodec "wrapped" data: chunks on a grid of ``CHUNK_EVENTS``
events, cut into pages at every ``PAGE_EVENTS`` events. A seek table in the same section gives, for every page, the time of
its first event, how many values of each stream it holds and the byte length of each stream's page, so any page can be found
and decoded by itself. Section ORSK holds the replay state (the live orders) every K events, K picked by book depth, so a
read of events [i, j) decodes only the pages from the checkpoint before i up to j and replays from that checkpoint. Checkpoints
are stored as a chain: each one a delta against the one before, with a full one every ``CK_FULL_EVERY``, so rebuilding one
decodes a full checkpoint and at most ``CK_FULL_EVERY - 1`` deltas.
See docs/SPEC.md (sections 10g and 10h) and docs/decisions/0008 and 0009.
"""
import ctypes as ct
import math
import struct
import threading
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from ..columns import enc
from . import ordc
from .ordc import dec      # the same format as columns.dec, with the loops in C

PAGE_EVENTS = 1 << 14             # a page holds the values of 2^14 events (bench/results/r87_random_access.txt: free inside the chunk grid)
CHUNK_EVENTS = 1 << 18            # Pcodec fits its bins once per chunk; finer chunks cost up to 0.5 bits/event on deep books
PAGES_PER_CHUNK = CHUNK_EVENTS // PAGE_EVENTS
CK_GRID = 1 << 15                 # the finest checkpoint spacing; every spacing below is a multiple of it
CK_SPACING = ((1_000, 1 << 15), (16_000, 1 << 16))      # (mean live orders below, checkpoint every so many events)
CK_SPACING_DEEP = 1 << 17         # books of 16,000 live orders or more
PCODEC_LEVEL = 8                  # as the version 2 coder
VERSION = 3                       # the layout version this module writes and reads (the "version" of the file description)
CK_VERSION = 2                    # the ORSK version written: full and delta checkpoints (version 1, full only, still reads)
CK_VERSIONS = (1, 2)              # ORSK versions this module reads
CK_FULL_EVERY = 32                # a full checkpoint at least every so many (bench/results/r93_orders_delta.txt)
KIND_FULL, KIND_DELTA = 0, 1      # a checkpoint's kind in the ORSK version 2 table
D_GONE_BITMAP = 1                 # delta flag bits: removed base orders as a bitmap over the base,
D_GONE_GAPS = 2                   # ... or as gaps between their positions (whichever is smaller),
D_CHANGED = 4                     # survivors whose shares changed,
D_NEW = 8                         # orders added since the base
D_ALL = D_GONE_BITMAP | D_GONE_GAPS | D_CHANGED | D_NEW
V3_MARKER = (1 << 64) - 1         # at byte 24 of ORDC: readers of versions 1 and 2 take it as a stream length and reject the section
THREADS_MIN_EVENTS = ordc.CK_MIN  # whole-file reads use two threads from this many events, as for section ORCK
WHOLE_READ_THREADS = 2            # a whole read uses at most this many threads, also where it decodes whole streams (_chained)
PARTS = 12                        # a whole read on two threads is cut into about this many parts (see _parts),
TAIL_CHECKPOINTS = 4              # and at every one of its last checkpoints (see _edges)
GAP = ordc.STREAMS.index('gap')   # one value per event: page b of this stream is events [b * PAGE_EVENTS, (b + 1) * PAGE_EVENTS)
TYPE = ordc.STREAMS.index('type') # one value per event too
NS = ordc.NS
_COLS = ordc._COLS
_HEAD = struct.Struct('<QQQQ')    # n, g, first, marker
_GRID = struct.Struct('<IIBI')    # page events, chunk events, times sorted, Pcodec header bytes
_CKHEAD = struct.Struct('<BII')   # version, spacing, checkpoint count
_U32 = struct.Struct('<I')
_PC = None                        # pcodec.standalone once imported (_standalone)

ordc.L.ordc_marks.restype = ct.c_int64
ordc.L.ordc_marks.argtypes = [ct.c_int64, ct.c_uint64, ct.c_uint64, ct.c_void_p, ct.c_void_p, ct.c_int64, ct.c_int64, ct.c_void_p, ct.c_void_p,
                              ct.c_void_p, ct.c_int64]
ordc.L.ordc_range.restype = ct.c_int64
ordc.L.ordc_range.argtypes = [ct.c_int64, ct.c_uint64, ct.c_uint64, ct.c_void_p, ct.c_void_p, ct.c_int64, ct.c_int64, ct.c_int64,
                              ct.c_void_p, ct.c_void_p, ct.c_void_p] + [ct.c_void_p] * 7


# ------------------------------------------------------------------------------------------------ small helpers
def _zz(v):
    """zigzag of int64 values (wrapping), as uint64"""
    v = np.asarray(v).view(np.int64) if np.asarray(v).dtype == np.uint64 else np.asarray(v, np.int64)
    return ((v << 1) ^ (v >> 63)).view(np.uint64)


def _uz(u):
    """inverse of _zz, as int64"""
    u = np.asarray(u, np.uint64)
    return (u >> np.uint64(1)).view(np.int64) ^ -(u & np.uint64(1)).view(np.int64)


def _never_decrease(ts):
    """whether event times never decrease read both as unsigned and as signed 64-bit integers (the seek table's "times
    sorted" flag): then they all sit on one side of 2^63, and a seek gives the same rows whichever way the column is typed"""
    if len(ts) < 2: return True
    s = ts.view(np.int64)
    return bool((ts[1:] >= ts[:-1]).all() and (s[1:] >= s[:-1]).all())


def _seek_key(t, signed):
    """(dtype, bound) for seeking time t, or (dtype, None) with ``before`` or ``after`` when t lies outside the dtype's range:
    a whole-number bound behaves like ceil(t) against whole-number times"""
    kt = np.int64 if signed else np.uint64; lim = np.iinfo(kt)
    if not isinstance(t, (int, np.integer)): t = math.ceil(t)
    t = int(t)
    if t <= int(lim.min): return kt, 'before'
    if t > int(lim.max): return kt, 'after'
    return kt, kt(t)


def _pointers(arrays):
    """a uint64 array of the data addresses of a list of arrays (the C side takes a table of stream pointers)"""
    return np.array([a.ctypes.data for a in arrays], np.uint64)


def _n_pages(n):
    return (n + PAGE_EVENTS - 1) // PAGE_EVENTS


def _spacing(mean_live):
    """checkpoint spacing in events for a book of this mean depth (bench/results/r87_random_access.txt, default rule)"""
    for below, k in CK_SPACING:
        if mean_live < below:
            return k
    return CK_SPACING_DEEP


# ------------------------------------------------------------------------------------------------ replay states
class _State:
    """the replay state after some event: stream positions, running sums and the live orders in arrival order"""
    __slots__ = ('pos', 'ts', 'prev_ref', 'prev_match', 'last_px', 'ref', 'shares', 'price')

    def __init__(self, pos, ts, prev_ref, prev_match, last_px, ref, shares, price):
        self.pos, self.ts, self.prev_ref, self.prev_match, self.last_px = pos, ts, prev_ref, prev_match, last_px
        self.ref, self.shares, self.price = ref, shares, price

    @classmethod
    def from_c(cls, ck):
        """copy a state that the C replay filled (its arrays are freed by the caller)"""
        n = ck.L
        take = lambda p, t: np.ctypeslib.as_array(ct.cast(p, ct.POINTER(t)), (n,)).copy() if n else np.zeros(0, np.dtype(t))
        return cls(np.array(ck.pos, np.int64), ck.ts, ck.prev_ref, ck.prev_match, np.array(ck.last_px, np.uint64),
                   take(ck.ref, ct.c_uint64), take(ck.shares, ct.c_int32), take(ck.price, ct.c_uint32))

    def to_c(self, base=None):
        """the C struct for this state, with stream positions counted from base (a window's first values); keeps its arrays alive"""
        ck = ordc._CK(); pos = self.pos if base is None else self.pos - base
        for k in range(NS):
            ck.pos[k] = int(pos[k])
        for i in np.flatnonzero(self.last_px):
            ck.last_px[int(i)] = int(self.last_px[i])
        ck.ts, ck.prev_ref, ck.prev_match, ck.L = int(self.ts), int(self.prev_ref), int(self.prev_match), len(self.ref)
        keep = (np.ascontiguousarray(self.ref, np.uint64), np.ascontiguousarray(self.shares, np.int32),
                np.ascontiguousarray(self.price, np.uint32))
        ck.ref, ck.shares, ck.price = (a.ctypes.data for a in keep)
        ck._keep = keep
        return ck


def _replay(head, streams, i0, i1, o0=None, start=None, expect=None, out=None, want_state=False):
    """Replay events [i0, i1) with the C codec.

    Parameters
    ----------
    head : dict
        n, g and first of the section.
    streams : list of 16 uint64 arrays
        The streams, or a window of them whose first values are those of event i0's page.
    i0, i1 : int
        The events to replay.
    o0 : int, optional
        Event i goes to row i - o0 of `out`, and events before o0 are not written (default i0). Pass i1 to write nothing.
    start, expect : ctypes structs, optional
        The state before event i0 (None: the empty book, i0 = 0) and the state the replay must end in.
    out : dict of arrays, optional
        The seven columns, at least i1 - o0 rows each.
    want_state : bool
        Return the state after event i1 - 1.

    Returns
    -------
    _State or None

    Raises
    ------
    ValueError
        Damaged streams, or a checkpoint that does not match them.
    """
    o0 = i0 if o0 is None else o0
    cnt = np.array([len(x) for x in streams], np.int64); ptr = _pointers(streams)
    cols = [out[k].ctypes.data for k in _COLS] if out is not None else [0] * 7
    got = ordc._CK() if want_state else None
    rc = ordc.L.ordc_range(head['n'], head['g'], head['first'], ptr.ctypes.data, cnt.ctypes.data, i0, i1, o0,
                           ct.addressof(start) if start is not None else None, ct.addressof(got) if got is not None else None,
                           ct.addressof(expect) if expect is not None else None, *cols)
    try:
        if rc < 0:
            raise ValueError('damaged streams or checkpoint')
        return _State.from_c(got) if got is not None else None
    finally:
        if got is not None:
            ordc.L.ordc_ck_free(ct.addressof(got))


def _page_states(head, streams):
    """One replay of the whole table (one C call), noting the stream positions and live orders at every page boundary.

    Returns
    -------
    pos : int64 array (pages + 1, 16)
        Stream positions at every page boundary, then the stream lengths.
    live : int64 array
        Live orders at every boundary after the first.
    states : dict
        Event number -> _State at every multiple of CK_GRID below the last page.
    """
    n = head['n']; nb = _n_pages(n); pos = np.zeros((nb + 1, NS), np.int64); live = np.zeros(max(nb - 1, 0), np.int64)
    pos[nb] = [len(x) for x in streams]; nck = max(nb - 1, 0) * PAGE_EVENTS // CK_GRID; cks = (ordc._CK * max(nck, 1))()
    cnt = np.array([len(x) for x in streams], np.int64); ptr = _pointers(streams)
    try:
        rc = ordc.L.ordc_marks(n, head['g'], head['first'], ptr.ctypes.data, cnt.ctypes.data, PAGE_EVENTS, CK_GRID,
                               pos.ctypes.data, live.ctypes.data, ct.addressof(cks), nck)
        if rc < 0:
            raise ValueError('bad event')
        pos[nb] = cnt
        return pos, live, {(j + 1) * CK_GRID: _State.from_c(cks[j]) for j in range(nck)}
    finally:
        for j in range(nck):
            ordc.L.ordc_ck_free(ct.addressof(cks[j]))


# ------------------------------------------------------------------------------------------------ writing
def _chunk_pages(values, counts, fc):
    """one chunk of one stream: (meta bytes, [page bytes]) for its non-empty pages (Pcodec refuses empty pages)"""
    from pcodec import ChunkConfig, PagingSpec
    sizes = [int(c) for c in counts if c]
    cfg = ChunkConfig(compression_level=PCODEC_LEVEL, paging_spec=PagingSpec.exact_page_sizes(sizes))
    cc = fc.chunk_compressor(values.view(np.int64), cfg)
    return cc.write_meta(), [cc.write_page(i) for i in range(len(sizes))]


def _encode_stream(values, pos_k, fc):
    """One stream as chunks of pages.

    Returns
    -------
    body : bytes
    page_bytes : int64 array, one per page (0 for a page without values, and possibly for one whose values are all alike)
    meta_bytes : int64 array, one per chunk (0 for a chunk without values)
    """
    nb = len(pos_k) - 1; nch = (nb + PAGES_PER_CHUNK - 1) // PAGES_PER_CHUNK
    page_bytes = np.zeros(nb, np.int64); meta_bytes = np.zeros(nch, np.int64); parts = []
    for ch in range(nch):
        b0, b1 = ch * PAGES_PER_CHUNK, min((ch + 1) * PAGES_PER_CHUNK, nb)
        counts = np.diff(pos_k[b0:b1 + 1])
        if not counts.any():
            continue
        meta, pages = _chunk_pages(np.ascontiguousarray(values[pos_k[b0]:pos_k[b1]]), counts, fc)
        meta_bytes[ch] = len(meta); page_bytes[b0 + np.flatnonzero(counts)] = [len(p) for p in pages]
        parts += [meta] + pages
    return b''.join(parts), page_bytes, meta_bytes


def _seek_table(page_ts, pos, page_bytes, meta_bytes):
    """The seek table, as one whole-number column (one decoder call to read it): the page times as zigzag differences, then
    for each stream its values per page, then for each stream its page byte lengths, then for each stream its chunk meta byte
    lengths."""
    t = np.asarray(page_ts, np.uint64).view(np.int64)
    parts = [_zz(np.diff(t, prepend=np.int64(0))), np.diff(pos, axis=0).T.reshape(-1).astype(np.uint64),
             np.asarray(page_bytes, np.int64).reshape(-1).astype(np.uint64), np.asarray(meta_bytes, np.int64).reshape(-1).astype(np.uint64)]
    return enc(np.concatenate(parts))


def _standalone():
    """pcodec.standalone, imported once (pcodec is optional; a chain of deltas decodes several columns per checkpoint)"""
    global _PC
    if _PC is None:
        from pcodec import standalone
        _PC = standalone
    return _PC


def _blob(col):
    """one column of a checkpoint body: u32 byte length and a Pcodec standalone blob of its values as i64 (none if empty).
    Pcodec, not the package's own coder: 17-30 times faster to write at -5% to +5% of its size per order."""
    from pcodec import standalone, ChunkConfig
    b = standalone.simple_compress(np.ascontiguousarray(col).view(np.int64), ChunkConfig(compression_level=PCODEC_LEVEL)) if len(col) else b''
    return _U32.pack(len(b)) + b


def _unblob(body, o, n=None):
    """Read one column written by _blob.

    Parameters
    ----------
    body : bytes
    o : int
        Where the column's length word starts.
    n : int, optional
        The number of values it must hold.

    Returns
    -------
    values : uint64 array
    o : int
        Where the next column starts.
    """
    try:
        ln = _U32.unpack_from(body, o)[0]; o += 4
        if o + ln > len(body):
            raise ValueError('damaged checkpoint')
        v = _standalone().simple_decompress(body[o:o + ln]) if ln else np.zeros(0, np.int64)
    except (struct.error, RuntimeError) as e:
        raise ValueError('damaged checkpoint (%s)' % e) from None
    if v.dtype != np.int64 or (n is not None and len(v) != n):
        raise ValueError('damaged checkpoint')
    return v.view(np.uint64), o + ln


def _order_columns(ref, shares, price, first_ref=0):
    """live orders as three whole-number columns: reference gaps (zigzag, the first from first_ref), shares, price gaps in
    price units (zigzag, the first from 0)"""
    gaps = lambda v, b0: _zz(np.diff(v, prepend=np.array(b0, np.uint64).view(np.int64)))
    return [gaps(ref.view(np.int64), first_ref), shares.astype(np.int64).view(np.uint64), gaps(price.astype(np.int64), 0)]


def _orders_back(cols, first_ref=0):
    """inverse of _order_columns: (ref uint64, shares int32, price uint32)"""
    dr, dsh, dpx = cols
    return ((np.uint64(first_ref) + np.cumsum(_uz(dr)).view(np.uint64)).astype(np.uint64), dsh.view(np.int64).astype(np.int32),
            np.cumsum(_uz(dpx)).astype(np.uint32))


def _full_body(st):
    """a full checkpoint body: the live orders as the three columns of _order_columns"""
    return b''.join(_blob(c) for c in _order_columns(st.ref, st.shares, st.price))


def _full_back(body, n):
    """the live orders (ref, shares, price) of a full body, checked to hold n orders"""
    cols, o = [], 0
    for _ in range(3):
        v, o = _unblob(body, o, n); cols.append(v)
    if o != len(body):
        raise ValueError('damaged checkpoint')
    return _orders_back(cols)


def _first_ref(ref):
    """where the reference gaps of a delta's new orders start: the base's last live reference, or 0 for an empty book"""
    return int(ref[-1]) if len(ref) else 0


def _positions(gaps, size):
    """increasing positions below size from their gaps minus one (the first from -1), as int64; rejects damage"""
    if len(gaps) and int(gaps.max()) >= size:
        raise ValueError('damaged checkpoint: position out of range')
    at = np.cumsum(gaps.astype(np.int64) + 1) - 1
    if len(at) and at[-1] >= size:
        raise ValueError('damaged checkpoint: position out of range')
    return at


def _gaps(at):
    """inverse of _positions"""
    return (np.diff(at, prepend=-1) - 1).astype(np.uint64)


def _delta_body(base, st):
    """A delta checkpoint body: st coded against base, the checkpoint before it.

    The live orders after a stretch of events are the base's orders that survived it, in the base's order and at their prices,
    then the orders added since, in arrival order (decision 0004's ranks need nothing else). A delta stores which base orders
    went (a bitmap over them or the gaps between their positions, whichever is smaller), the survivors whose shares changed and
    by how much, and the new orders as a full body does.

    Returns
    -------
    bytes or None
        None if st is not of that form (the writer then stores a full checkpoint).
    """
    ref, sh, px = base.ref, base.shares, base.price
    keep = np.isin(ref, st.ref); nk = int(keep.sum())
    if not (np.array_equal(st.ref[:nk], ref[keep]) and np.array_equal(st.price[:nk], px[keep])):
        return None
    gone = np.flatnonzero(~keep); flags = 0; out = []
    if len(gone):
        bitmap = np.packbits(~keep, bitorder='little').tobytes(); gaps = _blob(_gaps(gone))
        flags |= D_GONE_BITMAP if len(bitmap) <= len(gaps) else D_GONE_GAPS
        out.append(bitmap if flags & D_GONE_BITMAP else gaps)
    moved = np.flatnonzero(sh[keep] != st.shares[:nk])
    if len(moved):
        flags |= D_CHANGED
        out += [_blob(_gaps(moved)), _blob(_zz(st.shares[:nk][moved].astype(np.int64) - sh[keep][moved].astype(np.int64)))]
    if len(st.ref) > nk:
        flags |= D_NEW
        out += [_blob(c) for c in _order_columns(st.ref[nk:], st.shares[nk:], st.price[nk:], _first_ref(ref))]
    return bytes([flags]) + b''.join(out)


def _gone(body, o, flags, nb):
    """which of nb base orders a delta keeps: (bool mask or None for all, offset after the removed-order part)"""
    if flags & D_GONE_BITMAP:
        nby = (nb + 7) // 8
        if o + nby > len(body):
            raise ValueError('damaged checkpoint')
        bits = np.unpackbits(np.frombuffer(body, np.uint8, nby, o), bitorder='little')
        if bits[nb:].any():
            raise ValueError('damaged checkpoint: bits past the base orders')
        return bits[:nb] == 0, o + nby
    if flags & D_GONE_GAPS:
        g, o = _unblob(body, o); keep = np.ones(nb, bool); keep[_positions(g, nb)] = False
        return keep, o
    return None, o


class _Chain:
    """The live orders along a chain of checkpoints, as positions into a pool of every order the chain has seen, so that a delta
    moves positions and shares but copies no references or prices (on AAPL, about 40,000 live orders, rebuilding a checkpoint
    from a full one and 11 deltas took 2.5 ms this way against 3.3 ms applying each delta to whole arrays; see
    bench/results/r93_orders_delta.txt)."""

    def __init__(self, ref, shares, price):
        self.refs, self.prices, self.pooled = [ref], [price], len(ref)
        self.at = np.arange(len(ref)); self.shares = shares.astype(np.int64); self.last = _first_ref(ref)

    def apply(self, body, n):
        """Apply one delta body (section 10h) that must leave n live orders. Raises ValueError on damage."""
        if not body or body[0] & ~D_ALL or body[0] & D_GONE_BITMAP and body[0] & D_GONE_GAPS:
            raise ValueError('damaged checkpoint')
        flags = body[0]; keep, o = _gone(body, 1, flags, len(self.at))
        if keep is not None:
            self.at, self.shares = self.at[keep], self.shares[keep]
        if flags & D_CHANGED:
            g, o = _unblob(body, o); d, o = _unblob(body, o, len(g)); self.shares[_positions(g, len(self.at))] += _uz(d)
            if self.shares.min() < -(1 << 31) or self.shares.max() >= 1 << 31:
                raise ValueError('damaged checkpoint: shares out of range')
        fresh = n - len(self.at)
        if fresh < 0 or (fresh > 0) != bool(flags & D_NEW):
            raise ValueError('damaged checkpoint: live order count does not match')
        if fresh:
            cols = []
            for _ in range(3):
                v, o = _unblob(body, o, fresh); cols.append(v)
            ref, shares, price = _orders_back(cols, self.last)
            self.refs.append(ref); self.prices.append(price); self.last = int(ref[-1])
            self.at = np.concatenate([self.at, np.arange(self.pooled, self.pooled + fresh)]); self.pooled += fresh
            self.shares = np.concatenate([self.shares, shares])
        elif keep is not None:
            self.last = self._ref_at(self.at[-1]) if len(self.at) else 0
        if o != len(body):
            raise ValueError('damaged checkpoint')

    def _ref_at(self, i):
        for r in self.refs:
            if i < len(r):
                return int(r[i])
            i -= len(r)
        raise IndexError(i)

    def orders(self):
        """the live orders (ref uint64, shares int32, price uint32)"""
        if len(self.refs) > 1:
            self.refs, self.prices = [np.concatenate(self.refs)], [np.concatenate(self.prices)]
        return self.refs[0][self.at], self.shares.astype(np.int32), self.prices[0][self.at]


def _delta_back(base, body, n):
    """Apply a delta body to the base's live orders.

    Parameters
    ----------
    base : tuple of arrays
        The live orders (ref, shares, price) of the checkpoint before.
    body : bytes
    n : int
        The number of live orders the result must have (from the checkpoint table).

    Returns
    -------
    tuple of arrays
        The live orders (ref, shares, price).
    """
    ch = _Chain(*base); ch.apply(body, n)
    return ch.orders()


def _same_orders(a, b):
    return all(np.array_equal(x, y) for x, y in zip(a, b))


def _checkpoint_bodies(states):
    """The body and kind of every checkpoint: a delta against the one before where that is possible and decodes back exactly,
    with a full checkpoint first and then whenever CK_FULL_EVERY checkpoints have passed since the last full one."""
    bodies, kinds, since = [], [], CK_FULL_EVERY
    for j, st in enumerate(states):
        d = _delta_body(states[j - 1], st) if j and since < CK_FULL_EVERY else None
        if d is not None and not _same_orders(_delta_back((states[j - 1].ref, states[j - 1].shares, states[j - 1].price), d, len(st.ref)),
                                              (st.ref, st.shares, st.price)):
            d = None      # never expected (the replay keeps survivors in order); a full checkpoint is always right
        if d is None:
            bodies.append(_full_body(st)); kinds.append(KIND_FULL); since = 1
        else:
            bodies.append(d); kinds.append(KIND_DELTA); since += 1
    return bodies, kinds


def _checkpoint_section(spacing, states):
    """section ORSK (version 2): the spacing, a table of the fixed fields and kind of every checkpoint, then the bodies"""
    ev = sorted(states); m = len(ev); sts = [states[i] for i in ev]
    bodies, kinds = _checkpoint_bodies(sts)
    sides = sorted(set(int(s) for st in sts for s in np.flatnonzero(st.last_px)))
    head = _CKHEAD.pack(CK_VERSION, spacing, m) + struct.pack('<H', len(sides)) + bytes(sides)
    diffs = lambda v: _zz(np.diff(np.array(v, np.uint64).view(np.int64), prepend=np.int64(0)))
    cols = [diffs([st.ts for st in sts]), diffs([st.prev_ref for st in sts]), diffs([st.prev_match for st in sts]),
            np.array([len(st.ref) for st in sts], np.uint64), np.array([len(b) for b in bodies], np.uint64), np.array(kinds, np.uint64)]
    cols += [diffs([st.last_px[s] for st in sts]) for s in sides]
    table = enc(np.concatenate(cols)) if m else b''
    return head + struct.pack('<Q', len(table)) + table + b''.join(bodies)


def encode(head, s, threads=1):
    """Code a transformed table (ordc.transform) as layout version 3 and its checkpoints.

    Parameters
    ----------
    head : dict
        n, g, first from ordc.transform.
    s : dict
        The 16 streams from ordc.transform.
    threads : int
        Streams are coded on up to this many threads (Pcodec releases the GIL).

    Returns
    -------
    payload : bytes
        Section ORDC, layout version 3.
    checkpoints : bytes
        Section ORSK, or b'' if the table is too short for a checkpoint.
    """
    from pcodec import wrapped
    n = head['n']; streams = [np.ascontiguousarray(s[k], np.uint64) for k in ordc.STREAMS]
    fc = wrapped.FileCompressor(); hdr = fc.write_header(); one = lambda k, pos_k: _encode_stream(streams[k], pos_k, fc)
    per_event = np.minimum(np.arange(_n_pages(n) + 1, dtype=np.int64) * PAGE_EVENTS, n)      # pages of the type and gap streams
    if threads > 1 and n > 100_000:
        # The type and gap streams hold one value per event, so their pages are known before the replay that finds the other
        # streams' pages; they are the slowest to code, so they start first and run beside that replay (the C replay and Pcodec
        # release the GIL), then the checkpoints and the other streams, largest first.
        with ThreadPoolExecutor(min(threads, 4)) as ex:
            early = {k: ex.submit(one, k, per_event) for k in (GAP, TYPE)}
            pos, live, states = _page_states(head, streams)
            fck = ex.submit(_checkpoints, live, states)
            rest = {k: ex.submit(one, k, pos[:, k]) for k in sorted(set(range(NS)) - set(early), key=lambda k: -len(streams[k]))}
            coded = [(early.get(k) or rest[k]).result() for k in range(NS)]; ck = fck.result()
    else:
        pos, live, states = _page_states(head, streams)
        coded = [one(k, pos[:, k]) for k in range(NS)]; ck = _checkpoints(live, states)
    ts = np.uint64(head['first']) + np.cumsum(_uz(streams[GAP])).view(np.uint64) if n else np.zeros(0, np.uint64)
    page_ts = ts[::PAGE_EVENTS]; ts_sorted = _never_decrease(ts); del ts      # the times themselves: gaps wrap around 2^64
    table = _seek_table(page_ts, pos, [c[1] for c in coded], [c[2] for c in coded])
    payload = (_HEAD.pack(n, head['g'], head['first'], V3_MARKER) + _GRID.pack(PAGE_EVENTS, CHUNK_EVENTS, ts_sorted, len(hdr)) + hdr
               + struct.pack('<Q', len(table)) + table + b''.join(c[0] for c in coded))
    return payload, ck


def _checkpoints(live, states):
    """section ORSK for the states at the spacing the book's mean depth calls for, or b'' (no page boundary, or no state)"""
    if not len(live):
        return b''
    k = _spacing(float(live.mean())); keep = {i: st for i, st in states.items() if i % k == 0}
    return _checkpoint_section(k, keep) if keep else b''


# ------------------------------------------------------------------------------------------------ reading
class Paged:
    """A parsed layout version 3 section: the seek table and where every chunk meta and page lies. Decodes nothing."""

    def __init__(self, payload):
        b = memoryview(payload)
        try:
            self._parse(b)
        except struct.error:
            raise ValueError('damaged section') from None

    def _parse(self, b):
        n, g, first, marker = _HEAD.unpack_from(b, 0)
        if marker != V3_MARKER or n > 1 << 40:
            raise ValueError('damaged section')
        pe, ce, srt, hl = _GRID.unpack_from(b, _HEAD.size); o = _HEAD.size + _GRID.size
        if pe != PAGE_EVENTS or ce != CHUNK_EVENTS or srt > 1 or o + hl + 8 > len(b):
            raise ValueError('damaged section: unknown page grid')
        self.b, self.head, self.sorted = b, dict(n=n, g=g, first=first), bool(srt)
        self.hdr = bytes(b[o:o + hl]); o += hl
        tl = struct.unpack_from('<Q', b, o)[0]; o += 8
        if o + tl > len(b):
            raise ValueError('damaged section')
        self._parse_table(bytes(b[o:o + tl])); self._locate(o + tl)

    def _parse_table(self, t):
        n = self.head['n']; nb = _n_pages(n); nch = (nb + PAGES_PER_CHUNK - 1) // PAGES_PER_CHUNK
        v, o = dec(t, 0)
        if o != len(t) or len(v) != nb * (1 + 2 * NS) + NS * nch:
            raise ValueError('damaged seek table')
        self.page_ts = np.cumsum(_uz(v[:nb])).view(np.uint64); rest = v[nb:]
        if len(rest) and rest.max() >= 1 << 62:
            raise ValueError('damaged seek table')
        rest = rest.astype(np.int64); counts = rest[:NS * nb].reshape(NS, nb).T
        self.page_bytes = rest[NS * nb:2 * NS * nb].reshape(NS, nb); self.meta_bytes = rest[2 * NS * nb:].reshape(NS, nch)
        per_event = np.full(nb, PAGE_EVENTS, np.int64)
        if nb:
            per_event[-1] = n - (nb - 1) * PAGE_EVENTS
        if not (np.array_equal(counts[:, 0], per_event) and np.array_equal(counts[:, GAP], per_event)):
            raise ValueError('damaged seek table: page sizes do not match the event count')
        if ((counts == 0) & (self.page_bytes.T > 0)).any():      # a page of values may take 0 bytes (Pcodec: all values alike)
            raise ValueError('damaged seek table')
        has = np.zeros((NS, nch), bool)
        for k in range(NS):
            has[k] = np.add.reduceat(counts[:, k], np.arange(0, nb, PAGES_PER_CHUNK)) > 0 if nb else has[k]
        if (~has & (self.meta_bytes > 0)).any():
            raise ValueError('damaged seek table')
        self.pos = np.vstack([np.zeros((1, NS), np.int64), np.cumsum(counts, axis=0)])

    def _locate(self, o):
        """byte offsets: per stream, chunk by chunk, the chunk meta then its non-empty pages"""
        nb = self.page_bytes.shape[1]; nch = self.meta_bytes.shape[1]; pad = nch * PAGES_PER_CHUNK - nb
        lens = np.concatenate([self.meta_bytes[:, :, None], np.pad(self.page_bytes, ((0, 0), (0, pad))).reshape(NS, nch, PAGES_PER_CHUNK)], axis=2)
        flat = lens.reshape(-1); ends = o + np.cumsum(flat)
        if (ends[-1] if len(ends) else o) != len(self.b):
            raise ValueError('damaged section: stream bytes do not match the seek table')
        self.off = (ends - flat).reshape(NS, nch, PAGES_PER_CHUNK + 1)

    def window(self, b0, b1):
        """values of every stream for pages [b0, b1), as 16 uint64 arrays"""
        from pcodec import wrapped
        fd, _ = wrapped.FileDecompressor.new(self.hdr)
        return [self._stream_window(fd, k, b0, b1) for k in range(NS)]

    def all_streams(self, threads=1):
        """every stream whole; on several threads for big sections (Pcodec releases the GIL)"""
        from pcodec import wrapped
        nb = self.page_bytes.shape[1]; fd, _ = wrapped.FileDecompressor.new(self.hdr)
        one = lambda k: self._stream_window(fd, k, 0, nb)
        w = min(NS, threads, 4)
        if w > 1 and len(self.b) > 1 << 22:      # as version 2: below ~4 MB thread start-up costs more than it saves
            with ThreadPoolExecutor(w) as ex:
                got = dict(ex.map(lambda k: (k, one(k)), sorted(range(NS), key=lambda k: -int(self.page_bytes[k].sum()))))
            return [got[k] for k in range(NS)]
        return [one(k) for k in range(NS)]

    def _stream_window(self, fd, k, b0, b1):
        # plain Python ints for the loop: numpy scalar indexing here cost more than the page decoding itself (QQQ, whole file)
        pos = self.pos[b0:b1 + 1, k].tolist(); p0 = pos[0]; out = np.empty(pos[-1] - p0, np.int64)
        poff = self.off[k, :, 1:].reshape(-1)[b0:b1].tolist(); plen = self.page_bytes[k, b0:b1].tolist()
        moff = self.off[k, :, 0].tolist(); mlen = self.meta_bytes[k].tolist(); buf = self.b; ch_open = -1; cd = None
        try:
            for j in range(b1 - b0):
                m = pos[j + 1] - pos[j]
                if not m:
                    continue
                ch = (b0 + j) // PAGES_PER_CHUNK
                if ch != ch_open:
                    cd, _ = fd.chunk_decompressor(bytes(buf[moff[ch]:moff[ch] + mlen[ch]]), 'i64'); ch_open = ch
                done, _ = cd.read_page_into(bytes(buf[poff[j]:poff[j] + plen[j]]), m, out[pos[j] - p0:pos[j + 1] - p0])
                if done.n_processed != m:
                    raise ValueError('damaged page')
        except (RuntimeError, TypeError) as e:
            raise ValueError('damaged page (%s)' % e) from None
        return out.view(np.uint64)

    def first_at_or_after(self, t, signed=False):
        """the first event whose time is t or later (n if none), the times read as int64 if signed else as uint64; needs times
        that never decrease (self.sorted)"""
        n = self.head['n']; kt, key = _seek_key(t, signed)
        if key == 'before':
            return 0
        if key == 'after':
            return n
        b = int(np.searchsorted(self.page_ts.view(kt), key, side='left')) - 1
        if b < 0:
            return 0
        from pcodec import wrapped
        g = self._stream_window(wrapped.FileDecompressor.new(self.hdr)[0], GAP, b, b + 1)      # one page of one stream
        ts = (self.page_ts[b] + np.r_[np.uint64(0), np.cumsum(_uz(g[1:])).view(np.uint64)]).view(kt)
        return min(b * PAGE_EVENTS + int(np.searchsorted(ts, key, side='left')), n)


class Checkpoints:
    """A parsed section ORSK: the spacing and, per checkpoint, its fixed fields, its kind and where its body lies. Decodes no body."""

    def __init__(self, payload, paged):
        b = bytes(payload)
        try:
            self._parse(b, paged)
        except struct.error:
            raise ValueError('damaged checkpoints') from None

    def _parse(self, b, paged):
        ver, k, m = _CKHEAD.unpack_from(b, 0); o = _CKHEAD.size
        if ver not in CK_VERSIONS:
            raise ValueError('checkpoint section version %d is not known to this lobpack: upgrade it, or read the whole file' % ver)
        n = paged.head['n']
        if k <= 0 or k % PAGE_EVENTS or m * k >= max(n, 1) and m:
            raise ValueError('damaged checkpoints')
        ns = struct.unpack_from('<H', b, o)[0]; o += 2; self.sides = list(b[o:o + ns]); o += ns
        tl = struct.unpack_from('<Q', b, o)[0]; o += 8
        if len(self.sides) != ns or o + tl > len(b) or ns > 256:
            raise ValueError('damaged checkpoints')
        fixed = 5 + (ver >= 2)      # version 2 adds each checkpoint's kind
        v, q = dec(b[o:o + tl], 0) if m else (np.zeros(0, np.uint64), 0)
        if q != tl or len(v) != m * (fixed + ns):
            raise ValueError('damaged checkpoints')
        col = v.reshape(fixed + ns, m); undiff = lambda c: np.cumsum(_uz(c)).view(np.uint64)
        self.ts, self.prev_ref, self.prev_match = undiff(col[0]), undiff(col[1]), undiff(col[2])
        if m and max(col[3].max(), col[4].max()) >= 1 << 62:
            raise ValueError('damaged checkpoints')
        self.live, blen = col[3].astype(np.int64), col[4].astype(np.int64); self.last_px = [undiff(c) for c in col[fixed:]]
        self.kind = col[5].astype(np.int64) if ver >= 2 else np.full(m, KIND_FULL, np.int64)
        if m and (self.kind[0] != KIND_FULL or not np.isin(self.kind, (KIND_FULL, KIND_DELTA)).all()):
            raise ValueError('damaged checkpoints: unknown kind, or a first checkpoint that is not full')
        if o + tl + int(blen.sum()) != len(b) or (self.live > n).any():
            raise ValueError('damaged checkpoints')
        self.b, self.spacing, self.paged, self.version = b, k, paged, ver
        self.at = o + tl + np.r_[0, np.cumsum(blen)].astype(np.int64)
        self.full = np.maximum.accumulate(np.where(self.kind == KIND_FULL, np.arange(m), 0)) if m else self.kind

    def __len__(self):
        return len(self.live)

    def event(self, j):
        """the event the j-th checkpoint stands before"""
        return (j + 1) * self.spacing

    def _body(self, j):
        return self.b[self.at[j]:self.at[j + 1]]

    def _chain(self, j, chain=None):
        """the chain after checkpoint j: a new one from its body if it is full, else chain (at checkpoint j - 1) with its delta"""
        if self.kind[j] == KIND_FULL:
            return _Chain(*_full_back(self._body(j), int(self.live[j])))
        chain.apply(self._body(j), int(self.live[j]))
        return chain

    def _state(self, j, orders):
        """checkpoint j as a _State, with its fixed fields from the table and stream positions from the seek table"""
        lp = np.zeros(256, np.uint64)
        for s, v in zip(self.sides, self.last_px):
            lp[s] = v[j]
        return _State(self.paged.pos[self.event(j) // PAGE_EVENTS], self.ts[j], self.prev_ref[j], self.prev_match[j], lp, *orders)

    def state(self, j):
        """the j-th checkpoint as a _State: the full checkpoint at or before it, then every delta up to it (at most CK_FULL_EVERY - 1
        in files this module writes)"""
        chain = None
        for c in range(int(self.full[j]), j + 1):
            chain = self._chain(c, chain)
        return self._state(j, chain.orders())

    def states(self):
        """every checkpoint as a _State, in order, each delta applied once"""
        chain = None
        for j in range(len(self)):
            chain = self._chain(j, chain); yield self._state(j, chain.orders())

    def states_at(self, js):
        """checkpoints js (increasing) as _States, applying each delta of the chains they need once"""
        want = set(js); need = {int(self.full[j]) for j in js}; out, chain = [], None
        for j in range(max(js) + 1 if js else 0):
            if int(self.full[j]) not in need:
                continue      # a chain none of js lies on
            chain = self._chain(j, chain)
            if j in want:
                out.append(self._state(j, chain.orders()))
        return out

    def before(self, i):
        """index of the last checkpoint at or before event i, or -1 (replay from the start)"""
        return min(i // self.spacing, len(self)) - 1


def _columns(rows):
    return {k: np.empty(rows, ordc.EV.fields[k][0]) for k in ordc.EV.names}


def open_index(payload, ckb=None):
    """(Paged, Checkpoints or None) for sections ORDC (version 3) and ORSK"""
    pg = Paged(payload)
    return pg, (Checkpoints(ckb, pg) if ckb else None)


def _edges(ck, n, parts):
    """Where a whole read on two threads cuts [0, n): pieces of about equal length (every chunk, or about `parts` pieces when there
    are more than twice as many chunks) starting at checkpoints on chunk boundaries where there are enough of those (a chunk's
    metadata is then read once), and every one of the last TAIL_CHECKPOINTS checkpoints, so that the parts left to replay once
    the decoding thread is done are short (bench/results/r96_indexed_reads.txt).
    Returns (edges, js): edges[0] = 0, edges[-1] = n and edges[s] = ck.event(js[s - 1]) in between."""
    m = len(ck); every = list(range(m)); aligned = [j for j in every if ck.event(j) % CHUNK_EVENTS == 0]
    pool = aligned if 2 * len(aligned) >= min(parts - 1, m) else every; at = np.array([ck.event(j) for j in pool])
    if len(pool) <= 2 * parts:
        js = set(pool)      # parts of equal length, a chunk each (QQQ, AAPL)
    else:
        js = {pool[int(np.argmin(np.abs(at - n * s / parts)))] for s in range(1, parts)}
    js = sorted(js | set(range(max(m - TAIL_CHECKPOINTS, 0), m)))
    return [0] + [ck.event(j) for j in js] + [n], js


def _chained(pg, out, expect, threads=1):
    """One replay of every event, from decoded whole streams (on up to `threads` threads), cut at the events of expect, where the
    replay must be in exactly the state expect[e]; the state is carried from one part to the next."""
    head = pg.head; n = head['n']; streams = pg.all_streams(threads); edges = sorted(set(expect) | {0, n}); prev = None
    for s in range(len(edges) - 1):
        b0, b1 = edges[s] // PAGE_EVENTS, _n_pages(edges[s + 1]); base = pg.pos[b0]; e = expect.get(edges[s + 1]); more = s + 2 < len(edges)
        prev = _replay(head, [x[pg.pos[b0, k]:pg.pos[b1, k]] for k, x in enumerate(streams)], edges[s], edges[s + 1], o0=0,
                       start=prev.to_c(base=base) if prev is not None else None, expect=e.to_c(base=base) if e is not None else None,
                       out=out, want_state=more)
        if more:
            prev.pos = prev.pos + base      # positions in the whole streams, not in this part's window


def _same_state(a, b):
    """two _States equal in every field (positions in the whole streams)"""
    return (np.array_equal(a.pos, b.pos) and int(a.ts) == int(b.ts) and int(a.prev_ref) == int(b.prev_ref) and int(a.prev_match) == int(b.prev_match)
            and np.array_equal(a.last_px, b.last_px) and all(np.array_equal(x, y) for x, y in ((a.ref, b.ref), (a.shares, b.shares), (a.price, b.price))))


def _parts(pg, out, edges, ck, js, check=False, checksum=None):
    """A whole read on two threads, in parts: events [edges[s], edges[s + 1]), every edge but the last a page boundary and edge s
    (0 < s) the event of checkpoint js[s - 1].

    One thread decodes the pages of every part in order, while the other replays the parts as they become ready, from the front,
    carrying the replay state from one part to the next. Once every page is decoded, the decoding thread replays parts from the
    back, each from its checkpoint, until the two meet. A part replayed from a checkpoint must end in exactly the next checkpoint
    (or at the streams' ends), and the front's state must equal the checkpoint where they meet, so the result is checked as
    strictly as one replay from event 0; with check=True the front's state is also compared with every checkpoint it passes (the
    write's read-back check). Only the checkpoints from where the front was when decoding ended are rebuilt (less work than all of
    them, and not beside the decoding of the first part).

    Pcodec and the C replay release the GIL, but most pages decode in 1-20 us between two holds of the GIL, so two threads decoding
    pages at once mostly wait for each other (QQQ: no faster than one thread for all streams but type and gap); keeping all page
    decoding on one thread avoids that (bench/results/r96_indexed_reads.txt). The replaying thread runs checksum (the section's
    checksum check) while it waits for the first part's pages; its error comes first.
    """
    head = pg.head; m = len(edges) - 1; wins = [None] * m; ready = [threading.Event() for _ in range(m)]
    lock = threading.Lock(); ends = [0, m]; stored = {}      # parts [0, ends[0]) taken by the front, [ends[1], m) by the back
    if check:
        stored.update(zip(range(1, m), ck.states_at(js)))
    def bad():
        raise ValueError('damaged streams or checkpoint: the replay does not reach a checkpoint exactly')
    def front():
        if checksum is not None:
            checksum()
        prev = None
        while True:
            with lock:
                if ends[0] >= ends[1]:
                    break
                s = ends[0]; ends[0] += 1
            ready[s].wait()
            if wins[s] is None:      # its pages failed to decode: the decoding thread raises
                return
            b0 = edges[s] // PAGE_EVENTS; base = pg.pos[b0]
            prev = _replay(head, wins[s], edges[s], edges[s + 1], o0=0, start=prev.to_c(base=base) if prev is not None else None,
                           out=out, want_state=s + 1 < m); wins[s] = None
            if prev is not None:
                prev.pos = prev.pos + base      # positions in the whole streams, not in this part's window
                if check and not _same_state(prev, stored[s + 1]):
                    bad()
        with lock:
            meet = ends[1]
        if 0 < meet < m and not _same_state(prev, stored[meet]):      # the back started from that checkpoint
            bad()
    def back():
        try:
            for s in range(m):
                wins[s] = pg.window(edges[s] // PAGE_EVENTS, _n_pages(edges[s + 1])); ready[s].set()
        finally:
            for e in ready:
                e.set()
        with lock:
            first = max(ends[0], 1)
        need = [e for e in range(first, m) if e not in stored]
        stored.update(zip(need, ck.states_at([js[e - 1] for e in need])))
        while True:
            with lock:
                if ends[1] - 1 < max(ends[0], 1):
                    return
                ends[1] -= 1; s = ends[1]
            b0 = edges[s] // PAGE_EVENTS; base = pg.pos[b0]
            _replay(head, wins[s], edges[s], edges[s + 1], o0=0, start=stored[s].to_c(base=base),
                    expect=stored[s + 1].to_c(base=base) if s + 1 < m else None, out=out); wins[s] = None
    with ThreadPoolExecutor(2) as ex:
        fb, ff = ex.submit(back), ex.submit(front)
        try:
            ff.result()      # the checksum's error, or the front's
        finally:
            fb.result() if ff.exception() is None else fb.exception()      # wait for the back either way; its error after the front's


def read_all(payload, ckb=None, threads=1, check=False, checksum=None):
    """Every event of a layout version 3 section, as seven columns.

    On one thread, one replay (_chained). With two threads or more and checkpoints, two threads read it in parts that start at
    checkpoints (_parts), checked as strictly as one replay from event 0. With check=True (the write's read-back check) every
    checkpoint is also checked against the replay. checksum, if given, checks the section's bytes (it raises ValueError) and is
    always run, its error first: on two threads beside the decoding, otherwise before it.
    """
    if checksum is not None and threads < 2:
        checksum(); checksum = None
    try:
        pg = Paged(payload); n = pg.head['n']; out = _columns(n)
        ck = Checkpoints(ckb, pg) if ckb and (check or threads > 1 and n >= THREADS_MIN_EVENTS) else None
        if ck is not None and len(ck) and threads > 1:
            edges, js = ([0] + [ck.event(j) for j in range(len(ck))] + [n], list(range(len(ck)))) if check else _edges(ck, n, PARTS)
            _parts(pg, out, edges, ck, js, check, checksum)
            return out
        if checksum is not None:
            checksum()
        _chained(pg, out, {ck.event(j): st for j, st in enumerate(ck.states())} if check and ck is not None else {},
                 min(threads, WHOLE_READ_THREADS))
        return out
    except ValueError:
        if checksum is not None:
            checksum()      # a section that fails its checksum is reported as that, whatever else went wrong
        raise


def event_range(pg, start=None, end=None, signed=False):
    """the events [i, j) whose times t satisfy start <= t < end (times read as int64 if signed, else as uint64), or None if
    the section's times are not sorted"""
    n = pg.head['n']
    if not pg.sorted:
        return None
    i = 0 if start is None else pg.first_at_or_after(start, signed)
    j = n if end is None else pg.first_at_or_after(end, signed)
    return i, max(i, j)


def read_range(pg, ck, i, j):
    """Events [i, j) of a layout version 3 section, decoding only the pages from the nearest checkpoint at or before i to j.

    Parameters
    ----------
    pg : Paged
        Section ORDC, parsed.
    ck : Checkpoints or None
        Section ORSK, parsed (without it the replay starts at event 0).
    i, j : int
        0 <= i <= j <= n.

    Returns
    -------
    dict of seven numpy arrays, j - i rows each
    """
    head = pg.head; out = _columns(j - i)
    if not 0 <= i <= j <= head['n']:
        raise ValueError('event range out of bounds')
    if i == j:
        return out
    c = ck.before(i) if ck is not None else -1
    c0 = ck.event(c) if c >= 0 else 0; b0 = c0 // PAGE_EVENTS
    st = ck.state(c).to_c(base=pg.pos[b0]) if c >= 0 else None
    streams = pg.window(b0, _n_pages(j))
    _replay(head, streams, c0, j, o0=i, start=st, out=out)
    return out


def verify(payload, ckb, threads=1):
    """Replay every segment between checkpoints from the checkpoint read back from the file, and check that it ends in exactly the
    next one. Raises ValueError otherwise. (write() does this as part of its whole read: read_all(check=True).)"""
    if ckb:
        read_all(payload, ckb, threads, check=True)
