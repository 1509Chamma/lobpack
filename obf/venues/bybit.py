"""Bybit v5 orderbook.N (delta and snapshot lines, as recorded: {"recv_ns":..,"msg":{..}}). Other lines (pongs) stay text."""
import re
from ..lob import LevelFeed, LevelMessage, register
from ._time import dec
_LINE = re.compile(rb'\{"recv_ns":(\d+),"msg":\{"topic":"([\w.]+)","type":"(delta|snapshot)","ts":(\d+),"data":\{"s":"(\w+)","b":\[(.*)\],"a":\[(.*)\],"u":(\d+),"seq":(\d+)\},"cts":(\d+)\}\}\n\Z', re.S)
_ROW = re.compile(rb'\["(\d+)\.(\d+)","(\d+)(?:\.(\d+))?"\]')

@register
class Bybit(LevelFeed):
    name = 'bybit'
    msg_fields = ('snapshot', 'ts_minus_cts', 'u', 'seq')

    @classmethod
    def sniff(cls, head): return b'"topic":"orderbook.' in head

    @classmethod
    def configure(cls, lines):
        dp = dq = topic = sym = None
        for l in lines:
            m = _LINE.match(l)
            if not m: continue
            for r in _ROW.finditer(m.group(6) + m.group(7)):
                if topic is None: topic, sym, dp = m.group(2).decode(), m.group(5).decode(), len(r.group(2))
                if r.group(4) is not None: dq = len(r.group(4)); break
            if dq is not None: break
        if topic is None: return None
        return dict(topic=topic, symbol=sym, price_decimals=dp, size_decimals=dq or 0)

    def parse(self, line):
        m = _LINE.match(line)
        if not m or m.group(2).decode() != self.meta['topic'] or m.group(5).decode() != self.meta['symbol']: return None
        dp, dq = self.meta['price_decimals'], self.meta['size_decimals']; rows = []
        for is_bid, s in ((True, m.group(6)), (False, m.group(7))):
            for a, b, c, d in _ROW.findall(s):
                if len(b) != dp: return None
                rows.append((is_bid, int(a + b), 0 if (c == b'0' and not d) else int(c + (d or b'')) if len(d) == dq else -1))
        if any(q < 0 for _, _, q in rows): return None
        ts = int(m.group(4))
        return LevelMessage(int(m.group(1)), ts * 1000000, rows, (int(m.group(3) == b'snapshot'), ts - int(m.group(10)), int(m.group(8)), int(m.group(9))))

    def render(self, it):
        dp, dq = self.meta['price_decimals'], self.meta['size_decimals']; snap, lag, u, seq = it.extra; ts = it.exch_ns // 1000000
        side = lambda want: ','.join('["%s","%s"]' % (dec(p, dp), '0' if q == 0 else dec(q, dq)) for b, p, q in it.rows if b == want)
        return ('{"recv_ns":%d,"msg":{"topic":"%s","type":"%s","ts":%d,"data":{"s":"%s","b":[%s],"a":[%s],"u":%d,"seq":%d},"cts":%d}}\n'
                % (it.recv_ns, self.meta['topic'], 'snapshot' if snap else 'delta', ts, self.meta['symbol'], side(True), side(False), u, seq, ts - lag)).encode()
