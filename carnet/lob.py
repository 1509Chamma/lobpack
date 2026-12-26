"""carnet.lob: one interface for limit order book recordings, and the two codecs behind it.

A venue is a subclass of LevelFeed (the feed sends price levels: "the size at price p is now q") or OrderFeed (the feed sends
single orders: "order X was added, changed or deleted"). The subclass only says how one line of its recording becomes a message
and back again. Storage, the check that every line comes back exactly, the starting book, loading as arrays and the command line
are shared, so adding a venue means writing those few methods and nothing else.

    from carnet import lob
    data = lob.pack(text)            # the venue is recognised from the first lines
    text = lob.unpack(data)          # the same bytes back
    arrays = lob.load(data)          # numbers for analysis, without making text

The contract a venue must meet (see Feed below): sniff, configure, parse and render. parse may be as loose as it likes: during
pack every line is parsed and rendered again, and a line whose rendering differs from the original is kept as plain text. So a
mistake in an adapter costs space, never data.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass
import json, struct, bisect, numpy as np
from . import level_blocks
from .columns import enc, dec, hb, unhb, zz, uz, mtf_enc, mtf_dec

SCHEMA = 'lob1'

# ------------------------------------------------------------------------------------------------ what a line can become
@dataclass
class Record:
    """A structured line that is not a book message, such as a heartbeat.

    `parse` returns one for a line of a kind listed in the feed's `records`; its fields are then stored as whole numbers
    instead of text.

    Attributes
    ----------
    kind : str
        The line's kind, one of the keys of the feed's `records`.
    values : tuple of int
        The line's whole numbers, one per field that `records` names for the kind, in that order.
    """
    kind: str
    values: tuple

@dataclass
class LevelMessage:
    """One message of a price-level feed: what `LevelFeed.parse` returns and `LevelFeed.render` takes.

    Attributes
    ----------
    recv_ns : int
        When the message was received, in nanoseconds.
    exch_ns : int
        The exchange's timestamp for the message, in nanoseconds.
    rows : list of tuple
        ``(is_bid, price, size)`` for each level the message changes, in the order the feed lists them. Prices and sizes
        are whole numbers in units of the last decimal the feed writes; a size of 0 removes the level.
    extra : tuple of int, default ()
        The feed's own whole numbers for the message, one per name in the feed's `msg_fields`.
    """
    recv_ns: int
    exch_ns: int
    rows: list
    extra: tuple = ()

ADD, DELETE, MODIFY, ENTRY = 0, 1, 2, 3        # ENTRY: an order listed in a snapshot

@dataclass
class OrderEvent:
    """One event of a per-order feed: an order added, deleted or modified, or listed in a snapshot.

    Attributes
    ----------
    is_bid : bool
        True for a buy order.
    kind : int
        ``carnet.ADD`` (0), ``DELETE`` (1), ``MODIFY`` (2) or ``ENTRY`` (3, an order listed in a snapshot).
    order_id : bytes
        The order's id as the feed writes it; the venue turns it into fixed-size bytes for storage.
    price, qty : int
        Whole numbers in units of the feed's last decimal.
    ts_ns : int
        The event's timestamp in nanoseconds.
    """
    is_bid: bool
    kind: int
    order_id: bytes          # as the feed writes it (the adapter turns it into fixed-size bytes for storage)
    price: int
    qty: int
    ts_ns: int

@dataclass
class OrderMessage:
    """One message of a per-order feed: what `OrderFeed.parse` returns and `OrderFeed.render` takes.

    Attributes
    ----------
    recv_ns : int
        When the message was received, in nanoseconds.
    ts_ns : int
        The exchange's timestamp for the message, in nanoseconds.
    snapshot : bool
        True if the message replaces the whole book; its events are then ``ENTRY`` events listing every order.
    checksum : int or None
        The feed's own check value for the message, or None if it has none.
    events : list of OrderEvent
        The message's events, in the order the feed lists them.
    """
    recv_ns: int
    ts_ns: int
    snapshot: bool
    checksum: object
    events: list

# ------------------------------------------------------------------------------------------------ the abstract interface
class Feed(ABC):
    """One venue's recording format: the base of `LevelFeed` and `OrderFeed`. Subclass one of those, not this.

    A venue says how one line of its recording becomes a message and back again; storing it, checking that every line comes
    back exactly, loading as arrays and the command line are shared. An instance is made from the dict that `configure`
    returns, both when packing and when unpacking, and keeps it as ``self.meta``.

    Attributes
    ----------
    name : str
        A short, unique name for the venue, stored in every file it packs (``'coinbase'``, say).
    records : dict of str to tuple of str
        Structured lines that are not book messages, such as heartbeats: ``{kind: (field, ...)}``. `parse` returns a
        `Record` for them, and their fields are stored as whole numbers instead of text.
    """
    name = None
    model = None
    records = {}

    def __init__(self, meta):
        self.meta = meta

    @classmethod
    @abstractmethod
    def sniff(cls, head):
        """True if the first part of a recording (bytes) looks like this venue."""

    @classmethod
    @abstractmethod
    def configure(cls, lines):
        """What this recording needs to be written back, from its lines: a JSON-able dict that must hold 'symbol',
        'price_decimals' and 'size_decimals'. None if no line fits."""

    @abstractmethod
    def parse(self, line):
        """One line (bytes, with its newline) -> a LevelMessage / OrderMessage, a Record, or None to keep the line as text."""

    @abstractmethod
    def render(self, item):
        """The inverse of parse: the line again, as bytes with its newline."""

class LevelFeed(Feed):
    r"""A venue whose feed sends price levels: "the size at price p is now q".

    Implement `sniff`, `configure`, `parse` and `render`; `parse` returns a `LevelMessage`. Coinbase ``level2`` and Bybit
    ``orderbook`` are built in this way (``carnet/venues/``).

    Attributes
    ----------
    msg_fields : tuple of str
        Names of the feed's own whole numbers per message, such as sequence numbers, in the order of `LevelMessage.extra`.
    refs : bool
        Let a price name an earlier row. This makes files smaller where orders come and go at the same prices, as on
        Coinbase.

    Examples
    --------
    A complete venue for a made-up feed whose lines look like ``TOY,1000,990,B:100:1;S:101:7``:

    >>> import re, carnet
    >>> @carnet.register
    ... class Toy(carnet.LevelFeed):
    ...     name = "toy-doc"
    ...     @classmethod
    ...     def sniff(cls, head): return head[:4] == b"TOY,"
    ...     @classmethod
    ...     def configure(cls, lines): return dict(symbol="TOY", price_decimals=0, size_decimals=0)
    ...     def parse(self, line):
    ...         m = re.match(rb"TOY,(\d+),(\d+),(.*)\n\Z", line)
    ...         if not m: return None
    ...         rows = [(r[:1] == b"B", int(r.split(b":")[1]), int(r.split(b":")[2])) for r in m.group(3).split(b";")]
    ...         return carnet.LevelMessage(int(m.group(1)), int(m.group(2)), rows)
    ...     def render(self, msg):
    ...         rows = b";".join(b"%s:%d:%d" % (b"B" if b else b"S", p, q) for b, p, q in msg.rows)
    ...         return b"TOY,%d,%d,%s\n" % (msg.recv_ns, msg.exch_ns, rows)
    """
    model = 'levels'
    msg_fields = ()
    refs = False

class OrderFeed(Feed):
    """A venue whose feed sends single orders: "order X was added, changed or deleted".

    Implement `sniff`, `configure`, `parse`, `render`, `id_to_bytes` and `id_from_bytes`; `parse` returns an
    `OrderMessage`. The writer and the reader both keep the book (an `OrderBook`), so a venue can also give `checksum` to have
    the feed's own check values recomputed instead of stored. Kraken ``level3`` is built in this way.

    Attributes
    ----------
    id_size : int
        How many bytes an order id takes in storage.
    """
    model = 'orders'
    id_size = None

    @abstractmethod
    def id_to_bytes(self, order_id):
        """The id as exactly id_size bytes, or None if it does not fit (the line is then kept as text)."""

    @abstractmethod
    def id_from_bytes(self, raw):
        """The inverse of id_to_bytes."""

    def depth(self):
        """How many price levels a side the feed keeps (the book is cut to this after every message), or None."""
        return self.meta.get('depth')

    def order_token(self, price, qty):
        """Optional: bytes kept with each order in the book, for checksum() to join cheaply."""
        return None

    def checksum(self, book):
        """Optional: the feed's per-message check value recomputed from the book (an OrderBook), or None if the feed has none
        or it cannot be recomputed. Where it matches, the value is not stored."""
        return None

    def modify_keeps_place(self, old_ts, new_ts):
        """Optional: whether a modify keeps the order's place in its queue (default: only if its timestamp is unchanged)."""
        return old_ts == new_ts

REGISTRY = {}
def register(cls):
    """Class decorator that makes a venue known to `pack`, `unpack`, `load` and the command line.

    Parameters
    ----------
    cls : type
        A subclass of `LevelFeed` or `OrderFeed` with a `name` no other registered venue uses.

    Returns
    -------
    type
        `cls` itself, so this can be used as a decorator.

    Raises
    ------
    ValueError
        If the class has no name, or a venue of that name is already registered.
    """
    if not cls.name or cls.name in REGISTRY: raise ValueError('a venue needs a unique name')
    REGISTRY[cls.name] = cls
    return cls

def detect(text):
    head = text[:200000]
    for cls in REGISTRY.values():
        if cls.sniff(head): return cls
    return None

def _ensure_venues():
    from . import venues        # noqa: F401  (registers the built-in venues)

# ------------------------------------------------------------------------------------------------ shared pieces
def _classify(feed, lines, want):
    """Parse every line; keep it as a message or record only if rendering it gives the line back. Returns per line None (text),
    a message of type `want`, or a Record of a known kind."""
    out = []
    for line in lines:
        try:
            it = feed.parse(line)
            if it is not None and not ((isinstance(it, want)) or (isinstance(it, Record) and it.kind in feed.records
                    and len(it.values) == len(feed.records[it.kind]) and all(isinstance(v, int) and abs(v) < 2**62 for v in it.values))):
                it = None
            if it is not None and feed.render(it) != line: it = None
        except Exception:
            it = None
        out.append(it)
    return out

def _col(cols, name, v):
    """store a column as it is or as its running total, whichever packs smaller (the section codes differences of what it is given)"""
    v = np.asarray(v, np.int64); a = level_blocks._pack_cols({name: v}, (name,))
    if len(v) and np.abs(v).max() < 2**40:
        c = np.cumsum(v); b = level_blocks._pack_cols({name: c}, (name,))
        if len(b) < len(a): cols[name + '~'] = c; return
    cols[name] = v

def _cols_back(x):
    """the columns as they were given to _col"""
    return {(k[:-1] if k.endswith('~') else k): (np.diff(v, prepend=0) if k.endswith('~') else v) for k, v in x.items()}

def _records_columns(feed, items):
    cols = {}
    for kind, fields in feed.records.items():
        pos = [i for i, it in enumerate(items) if isinstance(it, Record) and it.kind == kind]
        if not pos: continue
        vals = [items[i].values for i in pos]
        cols['rec.%s.line' % kind] = np.array(pos, np.int64)
        for j, f in enumerate(fields): _col(cols, 'rec.%s.%s' % (kind, f), [v[j] for v in vals])
    return cols

def _records_back(feed, cols):
    """{line number: Record}"""
    at = {}
    for kind, fields in feed.records.items():
        pos = cols.get('rec.%s.line' % kind)
        if pos is None: continue
        vs = [cols['rec.%s.%s' % (kind, f)].tolist() for f in fields]
        for k, ln in enumerate(pos.tolist()): at[ln] = Record(kind, tuple(int(v[k]) for v in vs))
    return at

def _finish(body, meta, cols, text_pos, text_lines):
    out = body
    if cols: out += level_blocks.extra_section(cols)
    out += level_blocks._section(b'META', json.dumps(meta, sort_keys=True).encode()) + level_blocks.lines_section(text_pos, text_lines)
    return out

def _empty_container():
    head = level_blocks.FILE_MARKER + struct.pack('<I', 0)
    return head + struct.pack('<Q', level_blocks._xxh(head))

# ------------------------------------------------------------------------------------------------ price-level codec
def _pack_levels(feed, lines):
    items = _classify(feed, lines, LevelMessage)
    last = None
    for i, it in enumerate(items):                       # what the block format cannot hold is kept as text
        if not isinstance(it, LevelMessage): continue
        ok = (len(it.extra) == len(feed.msg_fields) and all(isinstance(v, int) and abs(v) < 2**62 for v in it.extra)
              and 0 <= it.recv_ns < 2**62 and 0 <= it.exch_ns < 2**62 and (last is None or it.recv_ns >= last))
        if ok:
            seen = set()
            for b, p, q in it.rows:
                if p <= 0 or p >= 2**40 or q < 0 or q >= 2**56 or (b, p) in seen: ok = False; break
                seen.add((b, p))
        if ok: last = it.recv_ns
        else: items[i] = None
    msgs = [it for it in items if isinstance(it, LevelMessage)]
    if not msgs: raise ValueError('no book messages that this format can hold')
    cnt = np.array([len(m.rows) for m in msgs], np.int64)
    S = np.array([b for m in msgs for b, _, _ in m.rows], bool); P = np.array([p for m in msgs for _, p, _ in m.rows], np.int64)
    Q = np.array([q for m in msgs for _, _, q in m.rows], np.int64)
    gp = int(np.gcd.reduce(P)) if len(P) else 1; gq = int(np.gcd.reduce(Q[Q > 0])) if (Q > 0).any() else 1
    if len(P) and (P // gp).max() >= 2**30: raise ValueError('prices span too many ticks for this format')
    R = np.array([m.recv_ns for m in msgs], np.int64); EX = np.array([m.exch_ns for m in msgs], np.int64)
    nb, na, Ps, qs, order = level_blocks.sort_feed(cnt, S, P // gp, Q // gq)
    start = np.r_[0, np.cumsum(cnt)][:-1]; ident = bool((order == np.arange(len(P)) - np.repeat(start, cnt)).all())
    body = level_blocks.write(R, EX // 1000, nb, na, Ps, qs, refs=feed.refs, order=None if ident else order)
    cols = {}
    if (EX % 1000).any(): _col(cols, 'exch_ns_rem', EX % 1000)
    for j, f in enumerate(feed.msg_fields): _col(cols, 'msg.' + f, [m.extra[j] for m in msgs])
    cols.update(_records_columns(feed, items))
    text_pos = [i for i, it in enumerate(items) if it is None]
    meta = dict(feed.meta, schema=SCHEMA, venue=feed.name, model='levels', lines=len(lines), text_lines=len(text_pos), price_unit=gp, size_unit=gq)
    return _finish(body, meta, cols, text_pos, [lines[i] for i in text_pos])

def _levels_arrays(buf, meta):
    g = level_blocks.read(buf, flat=False); secs = level_blocks.sections(buf)
    cnt = g['n_bids'].astype(np.int64) + g['n_asks']
    if b'ORD1' in secs:
        f = level_blocks.read(buf, feed_order=True); side = f['side'].astype(bool); P = f['price'].astype(np.int64); Q = f['size']
    else:
        msg = np.repeat(np.arange(len(cnt)), cnt); side = (np.arange(len(msg)) - np.r_[0, np.cumsum(cnt)][:-1][msg]) < g['n_bids'][msg]
        P = g['price'].astype(np.int64); Q = g['size']
    x = _cols_back(level_blocks.read_extra(buf) or {})
    EX = g['exch_us'] * 1000 + (x['exch_ns_rem'] if 'exch_ns_rem' in x else 0)
    return g, cnt, side, P * meta['price_unit'], Q * meta['size_unit'], EX, x

def _unpack_levels(buf, feed):
    meta = feed.meta; g, cnt, side, P, Q, EX, x = _levels_arrays(buf, meta)
    R = g['recv_ns'].tolist(); EX = EX.tolist(); cnt = cnt.tolist(); side = side.tolist(); P = P.tolist(); Q = Q.tolist()
    extra = [x['msg.' + f].tolist() for f in feed.msg_fields]
    recs = _records_back(feed, x); tpos, tlines = level_blocks.read_lines(buf); text = dict(zip(tpos, tlines))
    out = []; m = 0; j = 0
    for i in range(meta['lines']):
        if i in text: out.append(text[i]); continue
        r = recs.get(i)
        if r is not None: out.append(feed.render(r)); continue
        if m >= len(R): raise ValueError('damaged file')
        k = j + cnt[m]
        out.append(feed.render(LevelMessage(R[m], EX[m], list(zip(side[j:k], P[j:k], Q[j:k])), tuple(e[m] for e in extra))))
        j = k; m += 1
    if m != len(R): raise ValueError('damaged file')
    return b''.join(out)

# ------------------------------------------------------------------------------------------------ the order book of a per-order feed
class _Side:
    def __init__(s, sign): s.sign = sign; s.keys = []; s.lv = {}
    def add(s, oid, p, q, tok, where):
        k = s.sign * p; L = s.lv.get(k)
        if L is None: L = s.lv[k] = []; bisect.insort(s.keys, k)
        L.append([oid, tok, p, q]); where[oid] = (s, k)
    def remove(s, oid, k):
        L = s.lv[k]
        for i, e in enumerate(L):
            if e[0] == oid: del L[i]; break
        if not L: del s.lv[k]; s.keys.pop(bisect.bisect_left(s.keys, k))
    def truncate(s, depth, where):
        while len(s.keys) > depth:
            for e in s.lv.pop(s.keys.pop()): where.pop(e[0], None)

class OrderBook:
    """The book a per-order feed describes, kept by the reader and the writer alike.

    An `OrderFeed`'s `checksum` receives one, to recompute the feed's check value from the book.

    Parameters
    ----------
    feed : OrderFeed
        The venue; its `depth`, `order_token` and `modify_keeps_place` decide how the book is kept.
    """
    def __init__(b, feed): b.feed = feed; b.dep = feed.depth(); b.reset()

    def reset(b):
        """Empty the book."""
        b.bid = _Side(-1); b.ask = _Side(1); b.where = {}; b.ts = {}

    def levels(b, is_bid, n):
        """The `n` best price levels of one side.

        Parameters
        ----------
        is_bid : bool
            True for the bids, False for the asks.
        n : int
            How many levels.

        Returns
        -------
        list of list
            Best level first (bids from the highest price, asks from the lowest); each level is a list of
            ``[order_id, token, price, qty]`` in queue order, where ``token`` is what the feed's `order_token` returned.
        """
        s = b.bid if is_bid else b.ask
        return [s.lv[k] for k in s.keys[:n]]
    def apply(b, is_bid, kind, oid, p, q, ts):
        """Apply one event to the book.

        Parameters
        ----------
        is_bid : bool
            True for a buy order.
        kind : int
            ``ADD``, ``DELETE``, ``MODIFY`` or ``ENTRY``. A modify that the feed's `modify_keeps_place` allows at the same
            price changes the quantity in place; any other modify moves the order to the back of its new level, and a modify of
            an order not in the book is ignored.
        oid : bytes
            The order's id.
        p, q : int
            Price and quantity, in units of the feed's last decimal.
        ts : int
            The event's timestamp in nanoseconds.
        """
        side = b.bid if is_bid else b.ask; w = b.where.get(oid)
        if kind == DELETE:
            if w: del b.where[oid]; w[0].remove(oid, w[1])
        elif kind == MODIFY and w and w[1] == w[0].sign * p and b.feed.modify_keeps_place(b.ts.get(oid), ts):
            for e in w[0].lv[w[1]]:
                if e[0] == oid: e[1] = b.feed.order_token(p, q); e[3] = q; break
        elif kind != MODIFY or w:
            if w: del b.where[oid]; w[0].remove(oid, w[1])
            side.add(oid, p, q, b.feed.order_token(p, q), b.where); b.ts[oid] = ts
    def end_of_message(b):
        """Cut each side to the feed's `depth`, if it has one; called after every message."""
        if b.dep: b.bid.truncate(b.dep, b.where); b.ask.truncate(b.dep, b.where)
    def orders(b):
        """Every order in the book, as ``(is_bid, order_id, price, qty, ts_ns)``: bids best first, then asks best first."""
        return [(sd is b.bid, e[0], e[2], e[3], b.ts[e[0]]) for sd in (b.bid, b.ask) for k in sd.keys for e in sd.lv[k]]

# ------------------------------------------------------------------------------------------------ per-order codec
_COLS = ['times', 'shape', 'type', 'n_bids', 'n_asks', 'checksum_flag', 'checksums', 'event_code', 'new_ids', 'age', 'price', 'qty_ref', 'qty', 'old_timestamps']

def _pack_orders(feed, lines, after=None):
    items = _classify(feed, lines, OrderMessage)
    for i, it in enumerate(items):
        if isinstance(it, OrderMessage):
            ok = 0 <= it.recv_ns < 2**62 and 0 <= it.ts_ns < 2**62 and (it.checksum is None or (isinstance(it.checksum, int) and 0 <= it.checksum < 2**32))
            ok = ok and all(e.is_bid for e in it.events[:sum(1 for e in it.events if e.is_bid)])     # stored bids first: a feed mixing them keeps that line as text
            for e in it.events:
                if not ok: break
                ok = e.kind in (ADD, DELETE, MODIFY, ENTRY) and 0 <= e.price < 2**62 and 0 <= e.qty < 2**62 and 0 <= e.ts_ns < 2**62 and feed.id_to_bytes(e.order_id) is not None
            if not ok: items[i] = None
    R = []; MT = []; SH = []; TY = []; NB = []; NA = []; CF = []; CX = []; code = []; ids = []; age = []; pr = []; qt = []; tx = []
    seen = {}; nev = 0; lastp = [0, 0]; book = OrderBook(feed); synced = False; start = []
    if after is not None:
        try:
            ma = json.loads(level_blocks.sections(after)[b'META'])
            if ma.get('schema') == SCHEMA and ma.get('venue') == feed.name and all(ma.get(k) == feed.meta.get(k) for k in ('symbol', 'price_decimals', 'size_decimals', 'depth')):
                end = _unpack_orders(after, REGISTRY[ma['venue']](ma), book_only=True)
                if end is not None:
                    start = end.orders(); synced = True
                    for isbid, oid, p, q, t in start: book.apply(isbid, ENTRY, oid, p, q, t); seen[oid] = (nev, p, q, t); nev += 1
        except Exception:
            start = []; synced = False; book = OrderBook(feed); seen = {}; nev = 0
    for it in items:
        if not isinstance(it, OrderMessage): continue
        if it.snapshot: book.reset(); synced = True
        b = [e for e in it.events if e.is_bid]; a = [e for e in it.events if not e.is_bid]
        R.append(it.recv_ns); MT.append(it.ts_ns)
        sh = 0 if (not it.snapshot and len(b) == 1 and not a) else 1 if (not it.snapshot and len(a) == 1 and not b) else 2; SH.append(sh)
        if sh == 2: TY.append(int(it.snapshot)); NB.append(len(b)); NA.append(len(a))
        for e in it.events:
            isb = int(e.is_bid); o = seen.get(e.order_id); known = o is not None; c = e.kind | (known << 2)
            if known:
                age.append(nev - o[0])
                if o[1] == e.price: c |= 8
                if o[2] == e.qty: c |= 16
                tcode = 0 if e.ts_ns == it.ts_ns else 1 if e.ts_ns == o[3] else 2
            else: ids.append(feed.id_to_bytes(e.order_id)); tcode = 0 if e.ts_ns == it.ts_ns else 2
            if not c & 8: pr.append(e.price - lastp[isb])
            if not c & 16: qt.append(e.qty)
            if tcode == 2: tx.append(it.ts_ns - e.ts_ns)
            code.append(c | (tcode << 5)); lastp[isb] = e.price
            seen[e.order_id] = (nev, e.price, e.qty, o[3] if (known and e.kind == DELETE) else e.ts_ns); nev += 1
            if synced: book.apply(e.is_bid, e.kind, e.order_id, e.price, e.qty, e.ts_ns)
        if synced: book.end_of_message()
        if it.checksum is None: CF.append(2)
        elif synced and feed.checksum(book) == it.checksum: CF.append(0)
        else: CF.append(1); CX.append(it.checksum)
    R = np.array(R, np.int64); MT = np.array(MT, np.int64); lat = R - MT; best = None
    for choice, (c1, c2) in enumerate(((np.diff(R, prepend=0), lat), (np.diff(MT, prepend=0), lat), (np.diff(MT, prepend=0), np.diff(lat, prepend=0)), (np.diff(R, prepend=0), np.diff(lat, prepend=0)))):
        x = bytes([choice]) + enc(zz(c1)) + enc(zz(c2))
        if best is None or len(x) < len(best): best = x
    qref, qmiss = mtf_enc(qt)
    C = [best, hb(bytes(SH)), enc(TY), enc(NB), enc(NA), hb(bytes(CF)), struct.pack('<I', len(CX)) + np.array(CX, '<u4').tobytes(), hb(bytes(code)),
         struct.pack('<I', len(ids)) + b''.join(ids), enc(age), enc(zz(pr)), enc(qref), enc(qmiss), enc(zz(tx))]
    body = _empty_container() + level_blocks._section(b'ORD2', struct.pack('<II', len(C), feed.id_size) + b''.join(struct.pack('<I', len(c)) for c in C) + b''.join(C))
    if start:
        sb = np.array([[int(s[0]), s[2], s[3], s[4]] for s in start], np.int64)
        body += level_blocks._section(b'OBK1', struct.pack('<I', len(start)) + b''.join(feed.id_to_bytes(s[1]) for s in start)
                              + enc(sb[:, 0]) + enc(zz(np.diff(sb[:, 1], prepend=0))) + enc(sb[:, 2]) + enc(zz(sb[:, 3].max() - sb[:, 3])) + struct.pack('<q', int(sb[:, 3].max())))
    cols = _records_columns(feed, items)
    text_pos = [i for i, it in enumerate(items) if it is None]
    meta = dict(feed.meta, schema=SCHEMA, venue=feed.name, model='orders', lines=len(lines), text_lines=len(text_pos), messages=len(R), events=len(code),
                start_book_orders=len(start), checksums_stored=len(CX), bytes={k: len(c) for k, c in zip(_COLS, C)})
    return _finish(body, meta, cols, text_pos, [lines[i] for i in text_pos])

def _orders_columns(buf):
    sec = level_blocks.sections(buf); s = sec[b'ORD2']; k, idsz = struct.unpack_from('<II', s, 0)
    if k != len(_COLS) or 8 + 4 * k > len(s): raise ValueError('damaged section')
    lens = struct.unpack_from('<%dI' % k, s, 8); o = 8 + 4 * k; C = []
    for ln in lens: C.append(s[o:o + ln]); o += ln
    if o != len(s): raise ValueError('damaged section')
    ch = C[0][0]; c1, p = dec(C[0], 1); c2, _ = dec(C[0], p); c1 = uz(c1); c2 = uz(c2)
    if ch in (0, 3): R = np.cumsum(c1); lat = c2 if ch == 0 else np.cumsum(c2); MT = R - lat
    else: MT = np.cumsum(c1); lat = c2 if ch == 1 else np.cumsum(c2); R = MT + lat
    nid = struct.unpack_from('<I', C[8], 0)[0]; raw = bytes(C[8][4:])
    if len(raw) != nid * idsz: raise ValueError('damaged section')
    d = dict(R=R, MT=MT, SH=unhb(C[1], 0)[0], TY=dec(C[2], 0)[0].tolist(), NB=dec(C[3], 0)[0].tolist(), NA=dec(C[4], 0)[0].tolist(), CF=unhb(C[5], 0)[0],
             CX=np.frombuffer(C[6][4:], '<u4').tolist(), code=unhb(C[7], 0)[0], ids=[raw[i * idsz:(i + 1) * idsz] for i in range(nid)],
             age=dec(C[9], 0)[0].tolist(), pr=uz(dec(C[10], 0)[0]).tolist(), qt=mtf_dec(dec(C[11], 0)[0].tolist(), dec(C[12], 0)[0].tolist()), tx=uz(dec(C[13], 0)[0]).tolist())
    if len(d['SH']) != len(R) or len(d['CF']) != len(R): raise ValueError('damaged section')
    start = []
    if b'OBK1' in sec:
        s = sec[b'OBK1']; n = struct.unpack_from('<I', s, 0)[0]; o = 4; sid = [bytes(s[o + i * idsz:o + (i + 1) * idsz]) for i in range(n)]; o += n * idsz
        sd, o = dec(s, o); sp, o = dec(s, o); sq, o = dec(s, o); st, o = dec(s, o); t0 = struct.unpack_from('<q', s, o)[0]
        if not (len(sd) == len(sp) == len(sq) == len(st) == n): raise ValueError('damaged section')
        sp = np.cumsum(uz(sp)).tolist(); st = (t0 - uz(st)).tolist()
        start = [(bool(sd[i]), sid[i], sp[i], int(sq[i]), st[i]) for i in range(n)]
    return d, start

def _walk_orders(feed, d, start, on_message):
    """Rebuild every message (the book alongside, for checksums) and hand each to on_message(m, OrderMessage). Returns the book."""
    book = OrderBook(feed); synced = False; byidx = []; state = {}; lastp = [0, 0]
    for isbid, raw, p, q, t in start:
        oid = feed.id_from_bytes(raw); book.apply(isbid, ENTRY, oid, p, q, t); byidx.append(oid); state[oid] = (p, q, t); synced = True
    SH, TY, NB, NA, CF, CX, code, ids, age, pr, qt, tx = (d[k] for k in ('SH', 'TY', 'NB', 'NA', 'CF', 'CX', 'code', 'ids', 'age', 'pr', 'qt', 'tx'))
    R = d['R'].tolist(); MT = d['MT'].tolist(); e = ii = ia = ip = iq = ix = ic = im = 0
    for m in range(len(R)):
        mts = MT[m]; sh = SH[m]
        if sh == 2: snap, cb, ca = TY[im], NB[im], NA[im]; im += 1
        else: snap, cb, ca = 0, 1 - sh, sh
        if snap: book.reset(); synced = True
        evs = []
        for isbid, cnt in ((True, cb), (False, ca)):
            for _ in range(cnt):
                c = code[e]; kind = c & 3; tcode = c >> 5
                if c & 4:
                    j = len(byidx) - age[ia]; ia += 1
                    if j < 0: raise ValueError('damaged file')
                    oid = byidx[j]; st = state[oid]
                else: oid = feed.id_from_bytes(ids[ii]); ii += 1; st = None
                p = st[0] if c & 8 else lastp[isbid] + pr[ip]; ip += not (c & 8)
                q = st[1] if c & 16 else qt[iq]; iq += not (c & 16)
                if tcode == 0: ts = mts
                elif tcode == 1: ts = st[2]
                else: ts = mts - tx[ix]; ix += 1
                byidx.append(oid); state[oid] = (p, q, st[2] if (st is not None and kind == DELETE) else ts); lastp[isbid] = p; e += 1
                if synced: book.apply(isbid, kind, oid, p, q, ts)
                evs.append(OrderEvent(isbid, kind, oid, p, q, ts))
        if synced: book.end_of_message()
        if CF[m] == 2: ck = None
        elif CF[m] == 1: ck = CX[ic]; ic += 1
        else: ck = feed.checksum(book)
        on_message(m, OrderMessage(R[m], mts, bool(snap), ck, evs))
    if e != len(code): raise ValueError('damaged file')
    return book if synced else None

def _unpack_orders(buf, feed, book_only=False):
    d, start = _orders_columns(buf); msgs = []
    book = _walk_orders(feed, d, start, (lambda m, om: None) if book_only else (lambda m, om: msgs.append(om)))
    if book_only: return book
    meta = feed.meta; recs = _records_back(feed, _cols_back(level_blocks.read_extra(buf) or {})); tpos, tlines = level_blocks.read_lines(buf); text = dict(zip(tpos, tlines))
    out = []; m = 0
    for i in range(meta['lines']):
        if i in text: out.append(text[i]); continue
        r = recs.get(i)
        if r is not None: out.append(feed.render(r)); continue
        if m >= len(msgs): raise ValueError('damaged file')
        out.append(feed.render(msgs[m])); m += 1
    if m != len(msgs): raise ValueError('damaged file')
    return b''.join(out)

# ------------------------------------------------------------------------------------------------ what users call
def _feed_of(buf):
    meta = json.loads(level_blocks.sections(buf)[b'META'])
    if meta.get('schema') != SCHEMA: return None, meta
    _ensure_venues()
    cls = REGISTRY.get(meta.get('venue'))
    if cls is None: raise ValueError('this file was written for venue %r, which is not installed' % meta.get('venue'))
    return cls(meta), meta

def pack(text, venue=None, after=None):
    """Pack a raw feed recording into a carnet file that gives the same bytes back.

    Every line is parsed by the venue and rendered again; a line that does not come back exactly is kept as text, so nothing
    is ever lost. The packed file is unpacked and compared with `text` before this returns.

    Parameters
    ----------
    text : bytes
        The recording: JSON lines, or any line-based text a registered venue knows. Decompress ``.zst`` recordings first
        (the command line does this for you).
    venue : str, optional
        The name of a registered venue. By default the venue is recognised from the first lines.
    after : bytes, optional
        Per-order feeds only: the packed file of the recording that ends where this one starts. Its final book is written
        at the head of the new file, so the feed's checksums can be recomputed instead of stored, and the new file still
        unpacks on its own.

    Returns
    -------
    bytes
        The packed file.

    Raises
    ------
    ValueError
        If no registered venue recognises the recording, or the result would not give the text back exactly.

    See Also
    --------
    unpack : The recording again.
    load : The numbers, without making text.

    Examples
    --------
    >>> text = open("coinbase.jsonl", "rb").read()  # doctest: +SKIP
    >>> data = carnet.pack(text)  # doctest: +SKIP
    >>> carnet.unpack(data) == text  # doctest: +SKIP
    True
    """
    _ensure_venues()
    cls = REGISTRY[venue] if venue else detect(text)
    if cls is None: raise ValueError('no registered venue recognises this recording')
    lines = text.splitlines(keepends=True); meta = cls.configure(lines)
    if meta is None: raise ValueError('no line of this recording fits venue %r' % cls.name)
    feed = cls(meta)
    out = _pack_levels(feed, lines) if cls.model == 'levels' else _pack_orders(feed, lines, after)
    if unpack(out) != text: raise ValueError('internal error: the packed file does not give the recording back')
    return out

def unpack(buf):
    """The recording a file was packed from, byte for byte.

    Files packed by versions before the current recording schema are read too, by ``carnet.legacy``.

    Parameters
    ----------
    buf : bytes
        A file written by `pack`.

    Returns
    -------
    bytes
        The recording's text, exactly as it was given to `pack`.

    Raises
    ------
    ValueError
        If the file is damaged, or was written for a venue that is not installed.
    """
    try:
        feed, meta = _feed_of(buf)
        if feed is None:
            from .legacy import bybit, coinbase, kraken
            return {'bybit': bybit, 'coinbase': coinbase, 'kraken': kraken}[meta['venue']].unpack(buf)
        return _unpack_levels(buf, feed) if feed.model == 'levels' else _unpack_orders(buf, feed)
    except ValueError: raise
    except Exception as e: raise ValueError('damaged file (%s)' % type(e).__name__) from e

def meta(buf):
    """The description of a file written by `pack`, without decoding anything else.

    Parameters
    ----------
    buf : bytes
        The file's bytes.

    Returns
    -------
    dict
        Its venue, symbol and line counts, and whatever the venue's `configure` returned.

    Raises
    ------
    ValueError
        If `buf` is not a carnet file or is damaged.
    """
    return json.loads(level_blocks.sections(buf)[b'META'])

def load(buf, feed_order=False):
    """The numbers in a file written by `pack`, as numpy arrays, for analysis without making text.

    Parameters
    ----------
    buf : bytes
        A file written by `pack`.
    feed_order : bool, default False
        Price-level venues: give the rows of each message in the order the feed listed them, where the file keeps that
        order, instead of bids best first and then asks best first.

    Returns
    -------
    dict
        Every result has ``venue``, ``model``, ``symbol``, ``price_scale`` and ``size_scale`` (multiply a price or size by
        these to get the feed's own units, such as dollars and coins), ``columns`` (the venue's own per-message numbers,
        such as Bybit's ``seq``) and ``records`` (``{kind: {field: array}}``, such as Coinbase's heartbeats).

        Price-level venues (``model == 'levels'``) add, per message, ``recv_ns``, ``exch_ns``, ``n_bids`` and ``n_asks``,
        and per row ``side``, ``price`` and ``size``.

        Per-order venues (``model == 'orders'``) add, per message, ``recv_ns``, ``ts_ns``, ``is_snapshot`` and
        ``first_event``; per event ``msg``, ``is_bid``, ``kind`` (0 add, 1 delete, 2 modify, 3 snapshot entry), ``order``,
        ``price``, ``qty`` and ``ev_ts_ns``; ``ids``, the order ids by order number; and ``start_book``, the orders the
        file starts from, if any.

    Raises
    ------
    ValueError
        If the file is damaged.

    Examples
    --------
    >>> d = carnet.load(open("coinbase.carnet", "rb").read())  # doctest: +SKIP
    >>> dollars = d["price"] * d["price_scale"]  # doctest: +SKIP
    """
    try: return _load(buf, feed_order)
    except ValueError: raise
    except Exception as e: raise ValueError('damaged file (%s)' % type(e).__name__) from e

def _load(buf, feed_order):
    feed, meta = _feed_of(buf)
    if feed is None: raise ValueError('a file from before the Feed interface: unpack it and pack it again to load it as arrays')
    out = dict(venue=meta['venue'], model=meta['model'], symbol=meta['symbol'], price_scale=10.0 ** -meta['price_decimals'], size_scale=10.0 ** -meta['size_decimals'])
    x = _cols_back(level_blocks.read_extra(buf) or {})
    out['records'] = {k: {f: x['rec.%s.%s' % (k, f)] for f in ('line',) + tuple(fs)} for k, fs in feed.records.items() if 'rec.%s.line' % k in x}
    if feed.model == 'levels':
        if feed_order:
            g, cnt, side, P, Q, EX, _ = _levels_arrays(buf, meta)
        else:
            g = level_blocks.read(buf, flat=False); cnt = g['n_bids'].astype(np.int64) + g['n_asks']; msg = np.repeat(np.arange(len(cnt)), cnt)
            side = (np.arange(len(msg)) - np.r_[0, np.cumsum(cnt)][:-1][msg]) < g['n_bids'][msg]
            P = g['price'].astype(np.int64) * meta['price_unit']; Q = g['size'] * meta['size_unit']; EX = g['exch_us'] * 1000 + (x['exch_ns_rem'] if 'exch_ns_rem' in x else 0)
        out.update(recv_ns=g['recv_ns'], exch_ns=EX, n_bids=g['n_bids'], n_asks=g['n_asks'], side=np.asarray(side, bool), price=P, size=Q,
                   columns={f: x['msg.' + f] for f in feed.msg_fields})
        return out
    d, start = _orders_columns(buf); M = len(d['R'])
    ev = {k: [] for k in ('msg', 'is_bid', 'kind', 'order', 'price', 'qty', 'ev_ts_ns')}; first = np.empty(M, np.int64); snap = np.zeros(M, bool); num = {}; ids = []
    for _, raw, _, _, _ in start:
        oid = feed.id_from_bytes(raw); num[oid] = len(ids); ids.append(oid)
    def on(m, om):
        first[m] = len(ev['msg']); snap[m] = om.snapshot
        for e in om.events:
            o = num.get(e.order_id)
            if o is None: o = num[e.order_id] = len(ids); ids.append(e.order_id)
            ev['msg'].append(m); ev['is_bid'].append(e.is_bid); ev['kind'].append(e.kind); ev['order'].append(o); ev['price'].append(e.price); ev['qty'].append(e.qty); ev['ev_ts_ns'].append(e.ts_ns)
    class _NoBook(type(feed)):
        def checksum(self, book): return None
    _walk_orders(_NoBook(meta), d, start, on)
    dt = dict(msg=np.int64, is_bid=bool, kind=np.int8, order=np.int64, price=np.int64, qty=np.int64, ev_ts_ns=np.int64)
    out.update(recv_ns=d['R'], ts_ns=d['MT'], is_snapshot=snap, first_event=first, ids=ids, **{k: np.array(v, dt[k]) for k, v in ev.items()})
    out['start_book'] = None if not start else dict(is_bid=np.array([s[0] for s in start], bool), order=np.arange(len(start)), price=np.array([s[2] for s in start], np.int64),
                                                   qty=np.array([s[3] for s in start], np.int64), ts_ns=np.array([s[4] for s in start], np.int64))
    return out

def span(text, cls=None):
    """(venue name, symbol, first and last receive time in ns) of a recording, from its first and last messages; used to chain hours."""
    _ensure_venues(); cls = cls or detect(text)
    if cls is None: return None, None, None, None
    lines = text.splitlines(keepends=True); meta = cls.configure(lines[:20000]) or cls.configure(lines)
    if meta is None: return cls.name, None, None, None
    feed = cls(meta); want = LevelMessage if cls.model == 'levels' else OrderMessage; first = last = None
    for l in lines:
        try: it = feed.parse(l)
        except Exception: it = None
        if isinstance(it, want): first = it.recv_ns; break
    for l in reversed(lines):
        try: it = feed.parse(l)
        except Exception: it = None
        if isinstance(it, want): last = it.recv_ns; break
    return cls.name, meta.get('symbol'), first, last
