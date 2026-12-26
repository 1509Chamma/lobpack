"""Kraken WebSocket v2 level3 (update and snapshot lines, as recorded: {"recv_ns":..,"msg":{..}}). Heartbeats are records;
status and subscription lines stay text. The per-message CRC32 is recomputed from the book (Kraken's documented rule: the ten best
ask levels then the ten best bid levels, every order's price and quantity digits without the point or leading zeros)."""
import re, zlib, base64
from ..lob import OrderFeed, OrderMessage, OrderEvent, Record, register, ADD, DELETE, MODIFY, ENTRY
from ._time import parse_iso, iso, dec
_MSG = re.compile(rb'\{"recv_ns":(\d+),"msg":\{"channel":"level3","type":"(update|snapshot)","data":( ?)\[\{(?:"checksum":(\d+),"symbol":"([^"\\]+)"|"symbol":"([^"\\]+)","checksum":(\d+)),"timestamp":"([^"]+)","bids":\[(.*)\],"asks":\[(.*)\]\}\]\}\}\n\Z', re.S)
_EV = re.compile(rb'\{(?:"event":"(add|delete|modify)",)?"order_id":"O([A-Z2-7]{5})-([A-Z2-7]{5})-([A-Z2-7]{6})","limit_price":(\d+)\.(\d+),"order_qty":(\d+)\.(\d+),"timestamp":"([^"]+)"\}')
_HB = re.compile(rb'\{"recv_ns":(\d+),"msg":\{"channel":"heartbeat"\}\}\n\Z')
_KIND = {b'add': ADD, b'delete': DELETE, b'modify': MODIFY, None: ENTRY}; _KNAME = {ADD: 'add', DELETE: 'delete', MODIFY: 'modify'}
_d = lambda v: b'%d' % v if v else b''

@register
class Kraken(OrderFeed):
    name = 'kraken'
    id_size = 10                                   # 16 base32 characters
    records = {'heartbeat': ('recv_ns',)}

    @classmethod
    def sniff(cls, head): return b'"channel":"level3"' in head

    @classmethod
    def configure(cls, lines):
        meta = None
        for l in lines:
            m = _MSG.match(l); e = _EV.search(l) if m else None
            if e and meta is None: meta = dict(symbol=(m.group(5) or m.group(6)).decode(), price_decimals=len(e.group(6)), size_decimals=len(e.group(8)), depth=1000)
            if meta and m and m.group(2) == b'snapshot':                 # the subscription depth: price levels in a snapshot
                k = len({x[4] + x[5] for x in _EV.findall(m.group(9))}); meta['depth'] = k if k in (10, 100, 1000) else 1000; break
        return meta

    def parse(self, line):
        m = _MSG.match(line)
        if m:
            snap = m.group(2) == b'snapshot'
            if snap != (m.group(3) == b' ') or snap != (m.group(6) is not None): return None   # the two line shapes Kraken sends
            sym = (m.group(5) or m.group(6)).decode(); ck = m.group(4) or m.group(7)
            if sym != self.meta['symbol'] or len(ck) > 10: return None
            ts = parse_iso(m.group(8), 9)
            if ts is None: return None
            evs = []
            for is_bid, s in ((True, m.group(9)), (False, m.group(10))):
                for kind, a, b, c, p1, p2, q1, q2, t in _EV.findall(s):
                    if len(p2) != self.meta['price_decimals'] or len(q2) != self.meta['size_decimals']: return None
                    et = parse_iso(t, 9)
                    if et is None: return None
                    evs.append(OrderEvent(is_bid, _KIND[kind or None], a + b + c, int(p1 + p2), int(q1 + q2), et))
            return OrderMessage(int(m.group(1)), ts, snap, int(ck), evs)
        m = _HB.match(line)
        if m: return Record('heartbeat', (int(m.group(1)),))
        return None

    def render(self, it):
        if isinstance(it, Record): return b'{"recv_ns":%d,"msg":{"channel":"heartbeat"}}\n' % it.values[0]
        dp, dq, sym = self.meta['price_decimals'], self.meta['size_decimals'], self.meta['symbol']
        def ev(e):
            oid = e.order_id.decode()
            body = '"order_id":"O%s-%s-%s","limit_price":%s,"order_qty":%s,"timestamp":"%s"}' % (oid[:5], oid[5:10], oid[10:], dec(e.price, dp), dec(e.qty, dq), iso(e.ts_ns, 9))
            return ('{"event":"%s",' % _KNAME[e.kind] if e.kind != ENTRY else '{') + body
        b = ','.join(ev(e) for e in it.events if e.is_bid); a = ','.join(ev(e) for e in it.events if not e.is_bid)
        if it.snapshot:
            return ('{"recv_ns":%d,"msg":{"channel":"level3","type":"snapshot","data": [{"symbol":"%s","checksum":%d,"timestamp":"%s","bids":[%s],"asks":[%s]}]}}\n' % (it.recv_ns, sym, it.checksum, iso(it.ts_ns, 9), b, a)).encode()
        return ('{"recv_ns":%d,"msg":{"channel":"level3","type":"update","data":[{"checksum":%d,"symbol":"%s","timestamp":"%s","bids":[%s],"asks":[%s]}]}}\n' % (it.recv_ns, it.checksum, sym, iso(it.ts_ns, 9), b, a)).encode()

    def id_to_bytes(self, order_id):
        try: raw = base64.b32decode(order_id)
        except Exception: return None
        return raw if len(raw) == 10 and base64.b32encode(raw) == order_id else None

    def id_from_bytes(self, raw): return base64.b32encode(raw)

    def order_token(self, price, qty): return _d(price) + _d(qty)

    def checksum(self, book):
        return zlib.crc32(b''.join(e[1] for lv in book.levels(False, 10) for e in lv) + b''.join(e[1] for lv in book.levels(True, 10) for e in lv))
