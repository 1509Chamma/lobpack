"""EXPERIMENTAL random access for the per-order layout: paged streams, a seek table and replay checkpoints.

Layout version 3 of section ORDC stores each of the 16 streams as Pcodec "wrapped" data: chunks on a grid of ``CHUNK_EVENTS``
events, cut into pages at every ``PAGE_EVENTS`` events. A seek table in the same section gives, for every page, the time of
its first event, how many values of each stream it holds and the byte length of each stream's page, so any page can be found
and decoded by itself. Section ORSK holds the full replay state (the live orders) every K events, K picked by book depth, so a
read of events [i, j) decodes only the pages from the checkpoint before i up to j and replays from that checkpoint.
See docs/SPEC.md (sections 10g and 10h) and docs/decisions/0008-paged-per-order-streams.md.
"""
import ctypes as ct
import math
import struct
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
CK_VERSION = 1                    # ORSK body version 1: full checkpoints only (chained deltas will be version 2)
V3_MARKER = (1 << 64) - 1         # at byte 24 of ORDC: readers of versions 1 and 2 take it as a stream length and reject the section
THREADS_MIN_EVENTS = ordc.CK_MIN  # whole-file reads use two threads from this many events, as for section ORCK
GAP = ordc.STREAMS.index('gap')   # one value per event: page b of this stream is events [b * PAGE_EVENTS, (b + 1) * PAGE_EVENTS)
NS = ordc.NS
_COLS = ordc._COLS
_HEAD = struct.Struct('<QQQQ')    # n, g, first, marker
_GRID = struct.Struct('<IIBI')    # page events, chunk events, times sorted, Pcodec header bytes
_CKHEAD = struct.Struct('<BII')   # version, spacing, checkpoint count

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
    """One replay of the whole table, stopping at every page boundary.

    Returns
    -------
    pos : int64 array (pages + 1, 16)
        Stream positions at every page boundary, then the stream lengths.
    live : int64 array
        Live orders at every boundary after the first.
    states : dict
        Event number -> _State at every multiple of CK_GRID.
    """
    n = head['n']; nb = _n_pages(n); pos = np.zeros((nb + 1, NS), np.int64); live = np.zeros(max(nb - 1, 0), np.int64)
    pos[nb] = [len(x) for x in streams]; states = {}; prev = None
    for b in range(1, nb):
        i = b * PAGE_EVENTS
        st = _replay(head, streams, i - PAGE_EVENTS, i, o0=i, start=prev.to_c() if prev is not None else None, want_state=True)
        pos[b] = st.pos; live[b - 1] = len(st.ref)
        if i % CK_GRID == 0:
            states[i] = st
        prev = st
    return pos, live, states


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


def _checkpoint_section(spacing, states):
    """section ORSK: the spacing, a table of the fixed fields of every checkpoint, then the full bodies"""
    ev = sorted(states); m = len(ev)
    bodies = [_full_body(states[i]) for i in ev]
    sides = sorted(set(int(s) for i in ev for s in np.flatnonzero(states[i].last_px)))
    head = _CKHEAD.pack(CK_VERSION, spacing, m) + struct.pack('<H', len(sides)) + bytes(sides)
    diffs = lambda v: _zz(np.diff(np.array(v, np.uint64).view(np.int64), prepend=np.int64(0)))
    cols = [diffs([states[i].ts for i in ev]), diffs([states[i].prev_ref for i in ev]), diffs([states[i].prev_match for i in ev]),
            np.array([len(states[i].ref) for i in ev], np.uint64), np.array([len(b) for b in bodies], np.uint64)]
    cols += [diffs([states[i].last_px[s] for i in ev]) for s in sides]
    table = enc(np.concatenate(cols)) if m else b''
    return head + struct.pack('<Q', len(table)) + table + b''.join(bodies)


def _body_columns(st):
    """the live orders as three whole-number columns: reference gaps (zigzag), shares, price gaps in price units (zigzag)"""
    gaps = lambda v: _zz(np.diff(v, prepend=np.int64(0)))
    return [gaps(st.ref.view(np.int64)), st.shares.astype(np.int64).view(np.uint64), gaps(st.price.astype(np.int64))]


def _full_body(st):
    """A full checkpoint body: the three columns of _body_columns, each as u32 byte length and a Pcodec standalone blob (none for
    an empty book). Pcodec, not the package's own coder: 17-30 times faster to write at -5% to +5% of its size per order."""
    from pcodec import standalone, ChunkConfig
    blobs = [standalone.simple_compress(c.view(np.int64), ChunkConfig(compression_level=PCODEC_LEVEL)) if len(c) else b''
             for c in _body_columns(st)]
    return b''.join(struct.pack('<I', len(b)) + b for b in blobs)


def _body_back(body, n):
    """the three columns of a full body, checked to hold n values each"""
    from pcodec import standalone
    cols, o = [], 0
    try:
        for _ in range(3):
            ln = struct.unpack_from('<I', body, o)[0]; o += 4
            if o + ln > len(body):
                raise ValueError('damaged checkpoint')
            v = np.asarray(standalone.simple_decompress(bytes(body[o:o + ln]))) if ln else np.zeros(0, np.int64); o += ln
            if len(v) != n or v.dtype != np.int64:
                raise ValueError('damaged checkpoint')
            cols.append(v.view(np.uint64))
    except (struct.error, RuntimeError) as e:
        raise ValueError('damaged checkpoint (%s)' % e) from None
    if o != len(body):
        raise ValueError('damaged checkpoint')
    return cols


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
    pos, live, states = _page_states(head, streams)
    ts = np.uint64(head['first']) + np.cumsum(_uz(streams[GAP])).view(np.uint64) if n else np.zeros(0, np.uint64)
    page_ts = ts[::PAGE_EVENTS]; ts_sorted = _never_decrease(ts); del ts      # the times themselves: gaps wrap around 2^64
    fc = wrapped.FileCompressor(); hdr = fc.write_header()
    one = lambda k: _encode_stream(streams[k], pos[:, k], fc)
    if threads > 1 and n > 100_000:
        with ThreadPoolExecutor(min(threads, 4)) as ex:
            coded = list(ex.map(one, range(NS)))
    else:
        coded = [one(k) for k in range(NS)]
    table = _seek_table(page_ts, pos, [c[1] for c in coded], [c[2] for c in coded])
    payload = (_HEAD.pack(n, head['g'], head['first'], V3_MARKER) + _GRID.pack(PAGE_EVENTS, CHUNK_EVENTS, ts_sorted, len(hdr)) + hdr
               + struct.pack('<Q', len(table)) + table + b''.join(c[0] for c in coded))
    if not len(live):
        return payload, b''
    k = _spacing(float(live.mean())); keep = {i: st for i, st in states.items() if i % k == 0}
    return payload, (_checkpoint_section(k, keep) if keep else b'')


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
    """A parsed section ORSK: the spacing and, per checkpoint, its fixed fields and where its body lies. Decodes no body."""

    def __init__(self, payload, paged):
        b = bytes(payload)
        try:
            self._parse(b, paged)
        except struct.error:
            raise ValueError('damaged checkpoints') from None

    def _parse(self, b, paged):
        ver, k, m = _CKHEAD.unpack_from(b, 0); o = _CKHEAD.size
        if ver != CK_VERSION:
            raise ValueError('checkpoint section version %d is not known to this lobpack: upgrade it, or read the whole file' % ver)
        n = paged.head['n']
        if k <= 0 or k % PAGE_EVENTS or m * k >= max(n, 1) and m:
            raise ValueError('damaged checkpoints')
        ns = struct.unpack_from('<H', b, o)[0]; o += 2; self.sides = list(b[o:o + ns]); o += ns
        tl = struct.unpack_from('<Q', b, o)[0]; o += 8
        if len(self.sides) != ns or o + tl > len(b) or ns > 256:
            raise ValueError('damaged checkpoints')
        v, q = dec(b[o:o + tl], 0) if m else (np.zeros(0, np.uint64), 0)
        if q != tl or len(v) != m * (5 + ns):
            raise ValueError('damaged checkpoints')
        col = v.reshape(5 + ns, m); undiff = lambda c: np.cumsum(_uz(c)).view(np.uint64)
        self.ts, self.prev_ref, self.prev_match = undiff(col[0]), undiff(col[1]), undiff(col[2])
        if m and max(col[3].max(), col[4].max()) >= 1 << 62:
            raise ValueError('damaged checkpoints')
        self.live, blen = col[3].astype(np.int64), col[4].astype(np.int64); self.last_px = [undiff(c) for c in col[5:]]
        if o + tl + int(blen.sum()) != len(b) or (self.live > n).any():
            raise ValueError('damaged checkpoints')
        self.b, self.spacing, self.paged = b, k, paged
        self.at = o + tl + np.r_[0, np.cumsum(blen)].astype(np.int64)

    def __len__(self):
        return len(self.live)

    def event(self, j):
        """the event the j-th checkpoint stands before"""
        return (j + 1) * self.spacing

    def state(self, j):
        """the j-th checkpoint as a _State, stream positions from the seek table"""
        dr, dsh, dpx = _body_back(self.b[self.at[j]:self.at[j + 1]], int(self.live[j]))
        lp = np.zeros(256, np.uint64)
        for s, v in zip(self.sides, self.last_px):
            lp[s] = v[j]
        pos = self.paged.pos[self.event(j) // PAGE_EVENTS]
        return _State(pos, self.ts[j], self.prev_ref[j], self.prev_match[j], lp, np.cumsum(_uz(dr)).view(np.uint64),
                      dsh.astype(np.int32), np.cumsum(_uz(dpx)).astype(np.uint32))

    def before(self, i):
        """index of the last checkpoint at or before event i, or -1 (replay from the start)"""
        return min(i // self.spacing, len(self)) - 1


def _columns(rows):
    return {k: np.empty(rows, ordc.EV.fields[k][0]) for k in ordc.EV.names}


def open_index(payload, ckb=None):
    """(Paged, Checkpoints or None) for sections ORDC (version 3) and ORSK"""
    pg = Paged(payload)
    return pg, (Checkpoints(ckb, pg) if ckb else None)


def read_all(payload, ckb=None, threads=1):
    """Every event of a layout version 3 section, as seven columns.

    With two threads and a checkpoint, the file is split at the checkpoint nearest the middle and each thread decodes the pages
    of its half and replays it, so page decoding overlaps too. The first half must end in exactly the checkpoint's state, or the
    section is reported as damaged.
    """
    pg = Paged(payload); head = pg.head; n = head['n']; out = _columns(n)
    ck = Checkpoints(ckb, pg) if ckb and threads > 1 and n >= THREADS_MIN_EVENTS else None
    if ck is None or not len(ck):
        _replay(head, pg.all_streams(threads), 0, n, out=out)
        return out
    j = min(max(int(round(n / 2 / ck.spacing)) - 1, 0), len(ck) - 1); mid = ck.event(j); bm = mid // PAGE_EVENTS; st = ck.state(j)
    first = lambda: _replay(head, pg.window(0, bm), 0, mid, out=out, expect=st.to_c())
    second = lambda: _replay(head, pg.window(bm, _n_pages(n)), mid, n, o0=0, start=st.to_c(base=pg.pos[bm]), out=out)
    with ThreadPoolExecutor(2) as ex:      # Pcodec and ctypes release the GIL, so the halves run at once
        a = ex.submit(first); b = ex.submit(second)
        a.result(); b.result()
    return out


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
    next one (the write's read-back check; the events themselves are checked by a whole read). Raises ValueError otherwise."""
    if not ckb:
        return
    pg = Paged(payload); head = pg.head; n = head['n']; ck = Checkpoints(ckb, pg); streams = pg.all_streams(threads)
    states = [None] + [ck.state(j).to_c() for j in range(len(ck))]
    edges = [0] + [ck.event(j) for j in range(len(ck))] + [n]
    seg = lambda s: _replay(head, streams, edges[s], edges[s + 1], o0=edges[s + 1], start=states[s],
                            expect=states[s + 1] if s + 1 < len(states) else None)
    with ThreadPoolExecutor(max(1, min(threads, 2))) as ex:
        list(ex.map(seg, range(len(edges) - 1)))
