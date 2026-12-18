"""Coinbase Exchange level2 (l2update and heartbeat lines, as recorded: {"recv_ns":..,"msg":{..}})."""
import re
from ..lob import LevelFeed, LevelMessage, Record, register
from ._time import parse_iso, iso, dec
_L2 = re.compile(rb'\{"recv_ns":(\d+),"msg":\{"type":"l2update","product_id":"([^"\\]+)","changes":\[(.*)\],"time":"([^"]+)"\}\}\n\Z', re.S)
_HB = re.compile(rb'\{"recv_ns":(\d+),"msg":\{"type":"heartbeat","last_trade_id":(\d+),"product_id":"([^"\\]+)","sequence":(\d+),"time":"([^"]+)"\}\}\n\Z')
_ROW = re.compile(rb'\["(buy|sell)","(\d+)\.(\d+)","(\d+)\.(\d+)"\]')

@register
class Coinbase(LevelFeed):
    name = 'coinbase'
    refs = True                                    # orders come and go at the same prices: price references pay
    records = {'heartbeat': ('recv_ns', 'last_trade_id', 'sequence', 'time_us')}

    @classmethod
    def sniff(cls, head): return b'"type":"l2update"' in head

    @classmethod
    def configure(cls, lines):
        for l in lines:
            m = _L2.match(l); r = _ROW.search(m.group(3)) if m else None
            if r: return dict(symbol=m.group(2).decode(), price_decimals=len(r.group(3)), size_decimals=len(r.group(5)))
        return None

    def parse(self, line):
        m = _L2.match(line); dp, dq = self.meta['price_decimals'], self.meta['size_decimals']
        if m:
            if m.group(2).decode() != self.meta['symbol']: return None
            t = parse_iso(m.group(4), 6)
            if t is None: return None
            rows = [(s == b'buy', int(a + b), int(c + d)) for s, a, b, c, d in _ROW.findall(m.group(3)) if len(b) == dp and len(d) == dq]
            return LevelMessage(int(m.group(1)), t * 1000, rows)
        m = _HB.match(line)
        if m and m.group(3).decode() == self.meta['symbol']:
            t = parse_iso(m.group(5), 6)
            if t is not None: return Record('heartbeat', (int(m.group(1)), int(m.group(2)), int(m.group(4)), t))
        return None

    def render(self, it):
        sym = self.meta['symbol']
        if isinstance(it, Record):
            r, tid, seq, t = it.values
            return ('{"recv_ns":%d,"msg":{"type":"heartbeat","last_trade_id":%d,"product_id":"%s","sequence":%d,"time":"%s"}}\n' % (r, tid, sym, seq, iso(t, 6))).encode()
        dp, dq = self.meta['price_decimals'], self.meta['size_decimals']
        rows = ','.join('["%s","%s","%s"]' % ('buy' if b else 'sell', dec(p, dp), dec(q, dq)) for b, p, q in it.rows)
        return ('{"recv_ns":%d,"msg":{"type":"l2update","product_id":"%s","changes":[%s],"time":"%s"}}\n' % (it.recv_ns, sym, rows, iso(it.exch_ns // 1000, 6))).encode()
