"""ISO-8601 UTC time strings <-> whole numbers, exactly (shared by the venue adapters)."""
import re, time, calendar
_ISO = re.compile(rb'(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)\.(\d+)Z\Z')
def parse_iso(s, digits):
    """'2026-11-22T10:00:00.123456Z' with the given number of fraction digits -> whole units since 1970 (None if it is not that)."""
    m = _ISO.match(s)
    if not m or len(m.group(7)) != digits: return None
    y, mo, d, h, mi, sec = (int(x) for x in m.groups()[:6])
    if not (1970 <= y < 2200 and 1 <= mo <= 12 and 1 <= d <= 31 and h < 24 and mi < 60 and sec < 60): return None
    t = calendar.timegm((y, mo, d, h, mi, sec))
    if time.gmtime(t)[:6] != (y, mo, d, h, mi, sec): return None
    return t * 10**digits + int(m.group(7))
_cache = {}
def iso(units, digits):
    s, f = divmod(units, 10**digits); a = _cache.get(s)
    if a is None:
        if len(_cache) > 100000: _cache.clear()
        a = _cache[s] = time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(s))
    return '%s.%0*dZ' % (a, digits, f)
def dec(i, decimals):
    """a whole number in units of the last decimal -> its text with that many decimals"""
    if decimals == 0: return '%d' % i
    a, b = divmod(i, 10**decimals); return '%d.%0*d' % (a, decimals, b)
