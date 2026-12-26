"""Make the synthetic market data the tests run on.

Every sample here is made up by a seeded simulation, so the repository ships no exchange data. Each one copies the structure of
a real recording closely enough to take the same paths through the code: the same venue line formats (including heartbeats,
snapshots, subscription replies and lines that must stay text), the same mixes of new, changed and deleted levels or orders,
prices that come back, far-away prices and the recency with which orders are cancelled, executed or replaced.

Usage::

    python -m carnet.tests.make_samples OUT_DIR                  # the text and array samples, from the seed below
    python -m carnet.tests.make_samples OUT_DIR --old KL31 OBF018 OBF023 LOBPACK028 ORDERS_SEEK
                                                                 # also the files written by earlier versions

The second form rewrites the files that stand for what earlier versions wrote. It needs those versions' source trees, each
with its C library built next to its Python: the Kraken converter from before obf 0.18.0 (its kraken.py and obf6.py in one
folder, the version that wrote section KL31), obf 0.18.0, obf 0.23.0, lobpack 0.28.0 and the feat/orders-seek branch of
lobpack 0.29.0 (per-order index version 1). `OLD_FILES` lists what each one writes and how.
"""
import base64, calendar, os, sys, time, zlib
import numpy as np

SEED = 20261218                        # one seed for every sample, so the files can be made again byte for byte
EPOCH = calendar.timegm((2030, 1, 7, 10, 0, 0))   # a made-up Monday morning, in seconds since 1970
NS = 10**9

# ---- small text helpers, written here rather than borrowed from carnet so the samples check the venue code independently

def _iso(ns, digits):
    """nanoseconds since 1970 -> '2030-01-07T10:00:00.123456Z' with the given number of fraction digits"""
    s, f = divmod(ns, NS)
    return time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(s)) + '.%0*dZ' % (digits, f // 10**(9 - digits))

def _dec(i, d):
    """a whole number in units of the last decimal -> its text with d decimals"""
    a, b = divmod(int(i), 10**d)
    return '%d.%0*d' % (a, d, b)

def _geom(rng, mean):
    """a whole number from 0 up, mostly small, with the given mean"""
    return int(rng.geometric(1 / (mean + 1))) - 1

def _size(rng, median, unit):
    """a positive size, spread over three orders of magnitude, in whole units of the last decimal; a third of them are round
    numbers (0.25, 1.5, 10), as people type them"""
    q = max(1, int(rng.lognormal(np.log(median), 1.4) / unit))
    if rng.random() < 0.35:
        k = 10 ** int(np.floor(np.log10(q))) // 10 ** int(rng.integers(0, 3)); q = max(k, q // max(k, 1) * max(k, 1))
    return q

def _lag(rng, typical):
    """a delay that is mostly near `typical`, with a rare spike thirty times as long (a slow network or a backed-up gateway)"""
    return int(typical * (rng.uniform(25, 40) if rng.random() < 0.02 else rng.uniform(0.7, 1.3)))

# ---- price levels: one side of a book is a dict price -> size

class _Levels:
    """A price-level book that moves: levels near the best come and go, a few far-away prices appear, prices come back."""
    def __init__(s, rng, mid, depth, size_median, size_unit, drift=None):
        s.rng, s.size_median, s.size_unit, s.drift = rng, size_median, size_unit, drift
        s.bid = {mid - 1 - i: s.new_size() for i in range(depth)}
        s.ask = {mid + 1 + i: s.new_size() for i in range(depth)}
        s.seen = set()                                      # (is_bid, price) already sent once

    def new_size(s): return _size(s.rng, s.size_median, s.size_unit)

    def best(s, is_bid):
        side = s.bid if is_bid else s.ask
        return (max if is_bid else min)(side) if side else None

    def ranked(s, is_bid): return sorted(s.bid, reverse=True) if is_bid else sorted(s.ask)

    def change(s, is_bid, taken, p_far=0.03, p_old=0.55, p_zero=0.5, spread=12):
        """one change on one side: (price, new size), at a price not in `taken`"""
        rng = s.rng; side = s.bid if is_bid else s.ask; sign = 1 if is_bid else -1
        other = s.best(not is_bid); best = s.best(is_bid)
        for _ in range(50):
            r = rng.random()
            if r < p_far:                                   # a far-away price, some of them absurd (a bid of 0.20 for a coin)
                ref = best or other
                p = int(rng.integers(20, ref * 0.85)) if is_bid else int(ref * rng.uniform(1.15, 1.4))
            elif r < p_far + p_old and side:                # an existing level near the best
                lv = s.ranked(is_bid); p = lv[min(_geom(rng, 6), len(lv) - 1)]
            elif r < p_far + p_old + 0.2 and s.seen:        # a price sent before (orders come and go at the same prices)
                keys = [k for b, k in s.seen if b == is_bid]
                p = keys[int(rng.integers(len(keys)))] if keys else None
                if p is None: continue
            else:                                           # a new level near the best
                p = (best or other + sign) - sign * (_geom(rng, spread) - 2)
            if other is not None and sign * (p - other) >= 0: continue      # never cross the book
            if p > 0 and p not in taken: break
        else:
            return None
        q = 0 if (p in side and rng.random() < p_zero) else s.new_size()
        if q == 0 and p not in side: q = s.new_size()
        elif q and p in side and s.drift: q = max(1, side[p] + int(rng.normal(0, s.drift * side[p])))   # a size that keeps changing
        if q: side[p] = q
        else: side.pop(p, None)
        s.seen.add((is_bid, p))
        return p, q

    def message(s, n_rows, both=0.6, bid_first=True):
        """the changes of one message, in feed order: (is_bid, price, size), bids listed before asks"""
        rng = s.rng; sides = [True, False] if rng.random() < both else [bool(rng.random() < 0.5)]
        k = {b: 0 for b in sides}
        for _ in range(n_rows): k[sides[int(rng.integers(len(sides)))]] += 1
        rows = []
        for b in sorted(sides, reverse=bid_first):
            taken = set()
            for _ in range(max(k[b], 1)):
                c = s.change(b, taken)
                if c: taken.add(c[0]); rows.append((b, c[0], c[1]))
        return rows

# ---- Coinbase Exchange level2: l2update batches every 50 ms, heartbeats every second, one subscription line

def coinbase(rng, n_msgs=301, start_ns=EPOCH * NS):
    """Coinbase lines as recorded ({"recv_ns":..,"msg":{..}}): big batches of changes in feed order, half of them deletes"""
    book = _Levels(rng, mid=4_120_000, depth=400, size_median=0.08, size_unit=1e-8)
    out = []; t = start_ns; next_hb = (t // NS + 1) * NS; trade, seq = 2_000_000_000, 90_000_000_000
    for i in range(n_msgs):
        t += int(rng.integers(45, 75)) * 10**6 + (int(rng.integers(2, 6)) * NS if rng.random() < 0.01 else 0)
        hb_recv = next_hb + 70 * 10**6 + int(rng.integers(-5 * 10**6, 5 * 10**6))
        if t >= hb_recv:                                     # one heartbeat a second, received some 70 ms after it was sent
            trade += int(rng.integers(20, 60)); seq += int(rng.integers(1500, 4000))
            hb = next_hb + (1000 if rng.random() < 0.2 else 0)
            out.append('{"recv_ns":%d,"msg":{"type":"heartbeat","last_trade_id":%d,"product_id":"BTC-USD","sequence":%d,"time":"%s"}}'
                       % (hb_recv, trade, seq, _iso(hb, 6)))
            next_hb += NS
        n = int(np.clip(rng.lognormal(np.log(60), 0.7), 1, 330))
        rows = book.message(n, both=0.9)
        ch = ','.join('["%s","%s","%s"]' % ('buy' if b else 'sell', _dec(p, 2), _dec(q, 8)) for b, p, q in rows)
        exch = t - _lag(rng, 70 * 10**6) - int(rng.integers(10**6))
        out.append('{"recv_ns":%d,"msg":{"type":"l2update","product_id":"BTC-USD","changes":[%s],"time":"%s"}}' % (t, ch, _iso(exch // 1000 * 1000, 6)))
        if i == n_msgs - 18: out.append('{"recv_ns":1,"msg":{"type":"subscriptions"}}')     # a line of another shape, kept as text
    return ''.join(x + '\n' for x in out).encode()

# ---- Bybit v5 orderbook.50: small deltas every 20 ms, one snapshot, a subscription reply and a line of another shape

def bybit(rng, n_msgs=399, start_ns=EPOCH * NS + 3600 * NS):
    """Bybit lines as recorded: deltas sorted best first, deletes written "0", sizes with two decimals"""
    book = _Levels(rng, mid=205_000, depth=80, size_median=2.0, size_unit=0.01)
    out = []; ts = start_ns // 10**6; u, seq = 51_000_000, 300_000_000_000; last = 0
    for i in range(n_msgs):
        ts += int(rng.choice([20, 20, 20, 20, 19, 21, 40, 60])) + (int(rng.integers(2000, 6000)) if rng.random() < 0.01 else 0)
        lag = 3 + _geom(rng, 3); seq += 5 + _geom(rng, 10)
        recv = last = max(last + int(rng.integers(10**5, 3 * 10**6)), ts * 10**6 + _lag(rng, 110 * 10**6) + int(rng.integers(10**6)))
        if i == 150:                                          # a fresh snapshot of the top 50 after a resubscription
            u += 29; kind = 'snapshot'
            b = [(p, book.bid[p]) for p in book.ranked(True)[:50]]; a = [(p, book.ask[p]) for p in book.ranked(False)[:50]]
        else:
            u += 1; kind = 'delta'
            rows = book.message(1 + _geom(rng, 5), both=0.55)
            b = sorted([(p, q) for s, p, q in rows if s], reverse=True); a = sorted((p, q) for s, p, q in rows if not s)
        side = lambda r: ','.join('["%s","%s"]' % (_dec(p, 2), '0' if q == 0 else _dec(q, 2)) for p, q in r)
        out.append('{"recv_ns":%d,"msg":{"topic":"orderbook.50.ETHUSDT","type":"%s","ts":%d,"data":{"s":"ETHUSDT","b":[%s],"a":[%s],"u":%d,"seq":%d},"cts":%d}}'
                   % (recv, kind, ts, side(b), side(a), u, seq, ts - lag))
        if i == 157:
            out.append('{"recv_ns":%d,"msg":{"success":true,"ret_msg":"","conn_id":"synthetic-connection-0001","req_id":"","op":"subscribe"}}' % (recv + 1500))
    out.append('{"note":"a line of some other shape"}')
    return ''.join(x + '\n' for x in out).encode()

# ---- Kraken WebSocket v2 level3: orders by id, CRC32 checksums of the top ten levels, heartbeats, a snapshot of 1,000 levels

_B32 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'

class _Orders:
    """A per-order book kept the way Kraken describes it, so the checksums of the samples are the ones Kraken would send."""
    DEPTH = 1000

    def __init__(s, rng, mid):
        s.rng = rng; s.side = {True: {}, False: {}}; s.where = {}; s.recent = []; s.gone = []
        for is_bid in (True, False):
            p = mid
            for i in range(s.DEPTH):                         # levels with gaps between them, so new orders open new levels
                p += (-1 if is_bid else 1) * (1 + _geom(rng, 0.8))
                for _ in range(1 + _geom(rng, 1.1)): s._put(is_bid, s.new_id(), p, s.new_qty(), EPOCH * NS - int(rng.integers(1, 3600)) * NS)

    def new_id(s):
        return base64.b32encode(s.rng.integers(0, 256, 10, dtype=np.uint8).tobytes()).decode()

    def new_qty(s):                                      # bots reuse a handful of quantities
        if not hasattr(s, 'pool'): s.pool = [_size(s.rng, 6.0, 1e-8) for _ in range(12)]
        return s.pool[int(s.rng.integers(len(s.pool)))] if s.rng.random() < 0.4 else _size(s.rng, 6.0, 1e-8)

    def _put(s, is_bid, oid, p, q, ts):
        s.side[is_bid].setdefault(p, []).append([oid, q, ts]); s.where[oid] = (is_bid, p); s.recent.append(oid)

    def _drop(s, oid):
        is_bid, p = s.where.pop(oid); lv = s.side[is_bid][p]
        for i, e in enumerate(lv):
            if e[0] == oid: e = lv.pop(i); break
        if not lv: del s.side[is_bid][p]
        return e

    def ranked(s, is_bid): return sorted(s.side[is_bid], reverse=is_bid)

    def truncate(s):
        for is_bid in (True, False):
            for p in s.ranked(is_bid)[s.DEPTH:]:
                for e in s.side[is_bid].pop(p): s.where.pop(e[0], None)

    def fill(s):
        """top both sides up to the full depth with orders further out, as a snapshot of the whole subscription shows them"""
        for is_bid in (True, False):
            while len(s.side[is_bid]) < s.DEPTH:
                p = s.ranked(is_bid)[-1] - (1 if is_bid else -1) * (1 + _geom(s.rng, 0.8))
                s._put(is_bid, s.new_id(), p, s.new_qty(), EPOCH * NS - int(s.rng.integers(1, 3600)) * NS)

    def checksum(s):
        tok = lambda v: b'%d' % v if v else b''
        part = lambda is_bid: b''.join(tok(p) + tok(e[1]) for p in s.ranked(is_bid)[:10] for e in s.side[is_bid][p])
        return zlib.crc32(part(False) + part(True))

    def pick(s, is_bid, mean_age):
        """a live order on one side, mostly a recent one"""
        live = [o for o in s.recent[-400:] if o in s.where and s.where[o][0] == is_bid]
        if live and s.rng.random() < 0.8: return live[max(0, len(live) - 1 - _geom(s.rng, mean_age))]
        lv = s.ranked(is_bid)[:_geom(s.rng, 4) + 1][-1]; return s.side[is_bid][lv][int(s.rng.integers(len(s.side[is_bid][lv])))][0]

    def events(s, ts):
        """the events of one update message, all on one side: (is_bid, kind, id, price, qty, timestamp)"""
        rng = s.rng; is_bid = bool(rng.random() < 0.5); n = 1 if rng.random() < 0.93 else 2 + _geom(rng, 1.5); out = []
        other = (min if is_bid else max)(s.side[not is_bid])
        for _ in range(n):
            r = rng.random()
            if r < 0.46:                                     # a new order near the best, now and then under the id of one just cancelled
                best = (max if is_bid else min)(s.side[is_bid]); sign = 1 if is_bid else -1
                p = best - sign * (_geom(rng, 6) - 1)
                if sign * (p - other) >= 0: p = best
                back = [g for g in s.gone[-30:] if g[0] == is_bid and g[1] not in s.where]
                oid = back[-1][1] if back and rng.random() < 0.15 else s.new_id(); q = s.new_qty()
                s._put(is_bid, oid, p, q, ts); out.append((is_bid, 'add', oid, p, q, ts))
            elif r < 0.53:                                   # an order sent again at a new price, under the same id
                oid = s.pick(is_bid, 6); p0 = s.where[oid][1]; e = s._drop(oid); sign = 1 if is_bid else -1
                best = s.ranked(is_bid)[0] if s.side[is_bid] else p0
                p = best - sign * (_geom(rng, 2) - 1)
                if sign * (p - other) >= 0: p = best
                if p == p0: p = p0 - sign
                s._put(is_bid, oid, p, e[1], ts); out.append((is_bid, 'add', oid, p, e[1], ts))
            elif r < 0.985:                                  # a cancel, mostly of an order placed moments ago
                oid = s.pick(is_bid, 5); p = s.where[oid][1]; e = s._drop(oid); s.gone.append((is_bid, oid))
                out.append((is_bid, 'delete', oid, p, e[1], e[2] if rng.random() < 0.38 else ts))
            else:                                            # a smaller quantity at the same price
                oid = s.pick(is_bid, 8); is_b, p = s.where[oid]
                for e in s.side[is_b][p]:
                    if e[0] == oid: break
                q = max(1, int(e[1] * rng.uniform(0.2, 0.9)))
                if rng.random() < 0.8: e[1] = q; out.append((is_bid, 'modify', oid, p, q, e[2]))      # same time: keeps its place
                else: s._drop(oid); s._put(is_bid, oid, p, q, ts); out.append((is_bid, 'modify', oid, p, q, ts))
        s.truncate(); return out

def _kraken_event(e):
    is_bid, kind, oid, p, q, ts = e
    head = '{"event":"%s",' % kind if kind else '{'
    return head + '"order_id":"O%s-%s-%s","limit_price":%s,"order_qty":%s,"timestamp":"%s"}' % (oid[:5], oid[5:10], oid[10:], _dec(p, 2), _dec(q, 8), _iso(ts, 9))

def _kraken_update(book, recv, ts):
    ev = book.events(ts); ck = book.checksum()
    b = ','.join(_kraken_event(e) for e in ev if e[0]); a = ','.join(_kraken_event(e) for e in ev if not e[0])
    return '{"recv_ns":%d,"msg":{"channel":"level3","type":"update","data":[{"checksum":%d,"symbol":"SOL/USD","timestamp":"%s","bids":[%s],"asks":[%s]}]}}' % (recv, ck, _iso(ts, 9), b, a)

def _kraken_lines(rng, book, t, n_updates, snapshot_after=None):
    out = []; next_hb = t + NS; ts = t
    for i in range(n_updates):
        burst = rng.random() < 0.4                           # several messages for one matching-engine event share its timestamp
        t += int(rng.integers(5e4, 1e6)) if burst else int(rng.exponential(50e6)) + 1000
        if t >= next_hb: out.append('{"recv_ns":%d,"msg":{"channel":"heartbeat"}}' % next_hb); next_hb += NS + int(rng.integers(-5e6, 5e6))
        if not burst: ts = t - int(rng.integers(5e6, 30e6))
        out.append(_kraken_update(book, t, ts))
        if i + 1 == snapshot_after:                          # a resubscription: status, subscription reply, heartbeat, snapshot
            t += 5 * 10**8
            out.append('{"recv_ns":%d,"msg":{"channel":"status","type":"update","data":[{"version":"2.0.10","system":"online","api_version":"v2","connection_id":1234567890123456789,"upcoming_maintenance":[]}]}}' % t)
            t += 3 * 10**7
            out.append('{"recv_ns":%d,"msg":{"method":"subscribe","result":{"channel":"level3","snapshot":true,"symbol":"SOL/USD"},"success":true,"time_in":"%s","time_out":"%s"}}' % (t, _iso(t - 2 * 10**7, 6), _iso(t - 10**7, 6)))
            t += 2 * 10**8; out.append('{"recv_ns":%d,"msg":{"channel":"heartbeat"}}' % t); next_hb = t + NS
            t += 3 * 10**8; book.fill(); side = lambda is_bid: ','.join(_kraken_event((is_bid, None, e[0], p, e[1], e[2])) for p in book.ranked(is_bid) for e in book.side[is_bid][p])
            out.append('{"recv_ns":%d,"msg":{"channel":"level3","type":"snapshot","data": [{"symbol":"SOL/USD","checksum":%d,"timestamp":"%s","bids":[%s],"asks":[%s]}]}}'
                       % (t, book.checksum(), _iso(t - 10**7, 9), side(True), side(False)))
    return out, t

def kraken(rng):
    """two Kraken recordings, the second continuing the first's book: (a, b). The first joins mid-stream (its book is unknown
    until the snapshot, so those checksums cannot be recomputed), resubscribes and ends with a line of another shape."""
    book = _Orders(rng, mid=10_000); t = EPOCH * NS + 7200 * NS
    a, t = _kraken_lines(rng, book, t, 300, snapshot_after=113)
    a.append('{"note":"a line of some other shape"}')
    b, _ = _kraken_lines(rng, book, t + 10**9, 284)
    return ''.join(x + '\n' for x in a).encode(), ''.join(x + '\n' for x in b).encode()

# ---- Nasdaq TotalView-ITCH style per-order events for one stock: adds, cancels, executions and replaces

ITCH_DTYPE = [('ts', '<u8'), ('ref', '<u8'), ('new_ref', '<u8'), ('shares', '<u4'), ('price', '<u4'), ('type', 'u1'), ('side', 'u1')]
CENT = 100                             # ITCH prices are in 1/10,000 of a dollar

def itch(rng, n=3000):
    """n events as the tests' per-order table: a few quotes before the open (one at a penny and one at the $199,999.99 cap),
    then a busy book where most cancels and executions hit orders placed a few events before"""
    ev = []; live = {}; order = []; ref = [410_000]; match = [118_000]; mid = [41_20 * CENT]

    def add(t, kind, side, price, shares):
        ref[0] += 4 * (1 + _geom(rng, 0.6)); r = ref[0]; live[r] = [side, price, shares]; order.append(r)
        ev.append((t, r, 0, shares, price, ord(kind), side))

    def pick(median):
        d = int(rng.lognormal(np.log(median), 1.6)); return order[max(0, len(order) - 1 - d)]

    def kill(r): del live[r]; order.remove(r)

    h = 3600 * NS
    add(4 * h + 4 * 60 * NS + 123_456_789, 'A', ord('B'), mid[0] - 60 * CENT, 250)
    ev.append((7 * h + 39_278_457, ref[0], 0, 0, 0, ord('D'), 0)); kill(ref[0])
    for t in (7 * h + 116_000_000, 8 * h + 30 * 60 * NS + 89_000_000, 8 * h + 30 * 60 * NS + 302_000_000):
        add(t, 'F', ord('B'), 1 * CENT if t < 8 * h else mid[0] - 900 * CENT, 100)
        add(t + 7987, 'F', ord('S'), 1999999900 if t < 8 * h else mid[0] + 1500 * CENT, 100)
    t = int(9.5 * h); c_at = set(rng.choice(np.arange(1000, n), 2, replace=False).tolist())
    shares_pool = [100] * 30 + [85] * 3 + [200, 300, 255, 800, 10, 50, 500, 17]
    while len(ev) < n:
        u = rng.random(); t += int(rng.exponential(5e3 if u < 0.4 else 5e4 if u < 0.85 else 5e8)) + 300
        if rng.random() < 0.01: mid[0] += int(rng.choice([-1, 1])) * CENT
        r = rng.random(); i = len(ev)
        if i in c_at and order:                              # an execution at a price other than the order's own
            o = pick(3); s_ = live[o]; x = min(s_[2], 60); match[0] += 1 + _geom(rng, 8)
            ev.append((t, o, match[0], x, s_[1] + CENT, ord('C'), ord('Y'))); s_[2] -= x
            if not s_[2]: kill(o)
        elif r < 0.46 or len(order) < 20:                    # a new order, a few cents from the middle
            side = ord('B') if rng.random() < 0.5 else ord('S'); k = 'F' if rng.random() < 0.07 else 'A'
            p = mid[0] + (-1 if side == ord('B') else 1) * (1 + _geom(rng, 3)) * CENT
            add(t, k, side, p, int(shares_pool[int(rng.integers(len(shares_pool)))]))
            if k == 'F' and rng.random() < 0.8:              # a market maker quotes both sides in the same nanosecond
                add(t, 'F', ord('B') + ord('S') - side, 2 * mid[0] - p, 100)
        elif r < 0.84:                                       # a cancel
            o = pick(7); ev.append((t, o, 0, 0, 0, ord('D'), 0)); kill(o)
        elif r < 0.97:                                       # a replace: a new reference, price and size
            o = pick(25); side, p, s_ = live[o]; ref[0] += 4 * (1 + _geom(rng, 0.6)); nr = ref[0]
            p2 = max(CENT, p + int(rng.choice([-2, -1, 1, 2])) * CENT); s2 = 100 if rng.random() < 0.7 else int(rng.integers(1, 1000))
            ev.append((t, o, nr, s2, p2, ord('U'), 0)); kill(o); live[nr] = [side, p2, s2]; order.append(nr)
        else:                                                # executions, whole or in part; one incoming order often fills several
            for _ in range(1 + (_geom(rng, 1.5) if rng.random() < 0.4 else 0)):
                o = pick(9); s_ = live[o]; x = s_[2] if rng.random() < 0.7 else max(1, s_[2] // 3); match[0] += 1 + _geom(rng, 8)
                ev.append((t, o, match[0], x, 0, ord('E'), 0)); s_[2] -= x
                if not s_[2]: kill(o)
    return np.array(ev[:n], dtype=ITCH_DTYPE)

# ---- arrays for the low-level price-level writer (level_blocks.write)

def _sorted_rows(rows):
    """feed-order rows of one message -> (bids best first, asks best first, each row's place in the feed's listing)"""
    idx = sorted(range(len(rows)), key=lambda i: (not rows[i][0], -rows[i][1] if rows[i][0] else rows[i][1]))
    return [rows[i] for i in idx], idx

def feed_arrays(rng, n=2000):
    """a Coinbase-like stream for level_blocks.write with feed order and heartbeats: the arrays write() takes, the feed order, and what
    the tests expect back (rows in the feed's own order)"""
    book = _Levels(rng, mid=3_051_000, depth=300, size_median=0.4, size_unit=1e-8)
    T, ex, nb, na, P, q, order, fb, fp, fq = [], [], [], [], [], [], [], [], [], []
    t = EPOCH * NS + 86400 * NS; hb = dict(recv_ns=[], time_us=[], sequence=[], last_trade_id=[]); nh = (t // NS + 1) * NS; seq, tid = 70_000_000_000, 900_000_000
    for _ in range(n):
        t += int(rng.integers(45, 75)) * 10**6 + (int(rng.integers(2, 6)) * NS if rng.random() < 0.01 else 0)
        while t >= nh:
            seq += int(rng.integers(300, 1200)); tid += int(rng.integers(5, 30))
            hb['recv_ns'].append(nh + int(rng.integers(55e6, 80e6))); hb['time_us'].append(nh // 1000); hb['sequence'].append(seq); hb['last_trade_id'].append(tid); nh += NS
        rows = book.message(int(np.clip(rng.lognormal(np.log(10), 0.8), 1, 120)), both=0.85)
        s, idx = _sorted_rows(rows); T.append(t); ex.append((t - _lag(rng, 65 * 10**6)) // 1000)
        nb.append(sum(r[0] for r in rows)); na.append(len(rows) - nb[-1])
        P += [r[1] for r in s]; q += [r[2] for r in s]; order += idx
        fb += [r[0] for r in rows]; fp += [r[1] for r in rows]; fq += [r[2] for r in rows]
    a = [np.array(v, np.int64) for v in (T, ex, nb, na, P, q)]
    hb = {k: np.array(v, np.int64) for k, v in hb.items()}
    expected = dict(recv_ns=a[0], exch_us=a[1], changes=a[2] + a[3], is_bid=np.array(fb, bool), price=np.array(fp, np.int64), size=np.array(fq, np.int64),
                    **{'hb_' + k: v for k, v in hb.items()})
    return a, np.array(order, np.int64), hb, expected

def slot_arrays(rng, n=400):
    """a top-of-book window whose level sizes keep changing (where sizes coded as changes pay): write()'s arrays and the
    expected values"""
    book = _Levels(rng, mid=140_300, depth=30, size_median=180, size_unit=1, drift=0.3)
    T, ex, nb, na, P, q = [], [], [], [], [], []; e = (EPOCH + 2 * 86400) * 10**6
    for _ in range(n):
        e += int(rng.choice([20, 20, 20, 20, 19, 21, 40])) * 1000 + (int(rng.integers(2000, 6000)) * 1000 if rng.random() < 0.01 else 0)
        rows = book.message(int(np.clip(rng.lognormal(np.log(14), 0.9), 1, 60)), both=0.6)
        s, _ = _sorted_rows(rows); T.append(max(T[-1] + 1000 if T else 0, e * 1000 + _lag(rng, 115 * 10**6))); ex.append(e)
        nb.append(sum(r[0] for r in rows)); na.append(len(rows) - nb[-1]); P += [r[1] for r in s]; q += [r[2] for r in s]
    a = [np.array(v, np.int64) for v in (T, ex, nb, na, P, q)]
    return a, dict(zip(('recv_ns', 'exch_us', 'n_bids', 'n_asks', 'price', 'size'), a))

# ---- the samples and the files earlier versions wrote from them

def _rng(name): return np.random.default_rng([SEED, sum(name.encode())])

def write_samples(out):
    """the samples themselves: venue text, the per-order table and the arrays with their expected values"""
    put = lambda n, b: open(os.path.join(out, n), 'wb').write(b)
    put('synth_coinbase.jsonl', coinbase(_rng('coinbase')))
    put('synth_bybit.jsonl', bybit(_rng('bybit')))
    a, b = kraken(_rng('kraken')); put('synth_kraken_a.jsonl', a); put('synth_kraken_b.jsonl', b)
    np.save(os.path.join(out, 'synth_itch.npy'), itch(_rng('itch')))
    np.savez(os.path.join(out, 'synth_feed_expected.npz'), **feed_arrays(_rng('feed'))[3])
    np.savez(os.path.join(out, 'synth_slot_step_expected.npz'), **slot_arrays(_rng('slot'))[1])

HERE = os.path.dirname(os.path.abspath(__file__))
OLD_FILES = {   # which earlier version writes which file, and the call; T is the tests folder, G its golden folder
    'KL31': ("import kraken; a = kraken.pack(rd('synth_kraken_a.jsonl')); put('synth_kraken_a.obf6', a);"
             "put('synth_kraken_b.obf6', kraken.pack(rd('synth_kraken_b.jsonl'), after=a))"),
    'OBF018': ("from obf import bybit, coinbase, kraken, obf6; put('synth_bybit.obf6', bybit.pack(rd('synth_bybit.jsonl')));"
               "put('synth_coinbase.obf6', coinbase.pack(rd('synth_coinbase.jsonl'))); a = kraken.pack(rd('synth_kraken_a.jsonl'));"
               "put('synth_kraken_a2.obf6', a); put('synth_kraken_b2.obf6', kraken.pack(rd('synth_kraken_b.jsonl'), after=a));"
               "x, o, hb, _ = M.feed_arrays(M._rng('feed')); put('synth_feed.obf6', obf6.write(*x, chunk_s=30, refs=True, heartbeats=hb, order=o));"
               "put('synth_slot_step.obf6', obf6.write(*M.slot_arrays(M._rng('slot'))[0], slot=True))"),
    'OBF023': "import obf; [put('golden/synth_%s_0.23.obf6' % v, obf.pack(rd('synth_%s.jsonl' % v))) for v in ('coinbase', 'bybit', 'kraken_a')]",
    'LOBPACK028': ("import lobpack; from lobpack.experimental import ordc; t = itch(); put('golden/synth_itch_v1_0.28.obf', lobpack.write(t, coder='lobpack'));"
                   "put('golden/synth_itch_v2_0.28.obf', lobpack.write(t, coder='pcodec')); ordc.CK_MIN = 0;"
                   "put('golden/synth_itch_v2_orck_0.28.obf', lobpack.write(t, coder='pcodec'))"),
    'ORDERS_SEEK': ("import lobpack; from lobpack.experimental import ordc_seek as S; [setattr(S, k, v) for k, v in dict(PAGE_EVENTS=128,"
                    "CHUNK_EVENTS=512, PAGES_PER_CHUNK=4, CK_GRID=256, CK_SPACING=((10, 256), (1_000_000, 512)), THREADS_MIN_EVENTS=1000).items()];"
                    "put('golden/synth_itch_v3_orsk1_small_grid.obf', lobpack.write(itch(), index=True))"),
}
_PRELUDE = ("import os, sys, numpy as np; T = sys.argv[1]; sys.path[:0] = [sys.argv[2], sys.argv[3]]; import make_samples as M\n"
            "rd = lambda n: open(os.path.join(T, n), 'rb').read(); put = lambda n, b: open(os.path.join(T, n), 'wb').write(b)\n"
            "itch = lambda: {k: np.ascontiguousarray(v) for k, v in ((k, np.load(os.path.join(T, 'synth_itch.npy'))[k]) for k in np.load(os.path.join(T, 'synth_itch.npy')).dtype.names)}\n")

def write_old(out, roots):
    """run each earlier version, from its own source tree and in its own process, on the samples in `out`"""
    import subprocess
    for (name, code), root in zip(OLD_FILES.items(), roots):
        subprocess.run([sys.executable, '-c', _PRELUDE + '\n'.join(x.strip() for x in code.split(';')), out, root, HERE], check=True)

if __name__ == '__main__':
    out = sys.argv[1]; os.makedirs(os.path.join(out, 'golden'), exist_ok=True); write_samples(out)
    if '--old' in sys.argv: write_old(out, sys.argv[sys.argv.index('--old') + 1:])
