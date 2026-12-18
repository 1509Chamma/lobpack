"""Reference (slow, Python) book-aware codec for per-order event tables (ITCH layout, see bench/itch/itch.c).

transform(events) -> dict of non-negative integer streams; inverse(streams) -> the identical events. The streams are then
coded with the OBF whole-number coder (obf.columns.enc). This file is the executable spec; a C version comes later.
An event on an order the decoder does not know (placed before the file starts) is escaped: which = 0 and its ref is stored
in full, so any table round-trips, not only whole days.
"""
import struct, math, numpy as np
from .. import columns
try:
    from sortedcontainers import SortedList          # only the reference implementation needs it
except ImportError:
    SortedList = None

EV = np.dtype([('ts','<u8'),('ref','<u8'),('new_ref','<u8'),('shares','<u4'),('price','<u4'),('type','u1'),('side','u1')])
TYPES = b'AFECXDU'
STREAMS = ['type','gap','a_side','a_price','a_shares','a_ref','which','esc_ref','full','shares','match','c_flag','c_price','u_ref','u_shares','u_price']

def zz(x): return (x << 1) if x >= 0 else ((-x) << 1) - 1
def uz(u): return (u >> 1) if not (u & 1) else -((u + 1) >> 1)

def transform(e):
    s = {k: [] for k in STREAMS}
    pr = [int(x) for x, t in zip(e['price'], e['type']) if t in b'AFCU']
    g = 0
    for x in pr: g = math.gcd(g, x)
    g = g or 1
    live = {}; ages = SortedList(); seq = 0; last_px = {}; prev_ref = 0; prev_match = 0; prev_ts = int(e['ts'][0]) if len(e) else 0
    for ts, ref, nref, sh, px, typ, side in zip(e['ts'].tolist(), e['ref'].tolist(), e['new_ref'].tolist(), e['shares'].tolist(),
                                              e['price'].tolist(), e['type'].tolist(), e['side'].tolist()):
        s['type'].append(TYPES.index(typ)); s['gap'].append(zz(ts - prev_ts)); prev_ts = ts
        if typ in b'AF':
            s['a_side'].append(side); s['a_price'].append(zz(px // g - last_px.get(side, 0))); last_px[side] = px // g
            s['a_shares'].append(sh); s['a_ref'].append(zz(ref - prev_ref)); prev_ref = ref
            if typ == ord('F'): pass                      # attribution is not extracted by itch.c
            live[ref] = [seq, sh, px]; ages.add(seq); seq += 1; continue
        o = live.get(ref)
        if o is None: s['which'].append(0); s['esc_ref'].append(ref)
        else: s['which'].append(len(ages) - ages.index(o[0]))           # 1 = newest live order
        if typ in b'ECX':
            full = o is not None and sh == o[1]; s['full'].append(int(full))
            if not full: s['shares'].append(sh)
            if typ != ord('X'): s['match'].append(zz(nref - prev_match)); prev_match = nref
            if typ == ord('C'):
                s['c_flag'].append(side); base = o[2] // g if o is not None else 0
                s['c_price'].append(zz(px // g - base) if px % g == 0 else 0)
            if o is not None:
                o[1] -= sh
                if o[1] <= 0: ages.remove(o[0]); del live[ref]
        elif typ == ord('D'):
            if o is not None: ages.remove(o[0]); del live[ref]
        else:                                                              # U
            base = o[2] // g if o is not None else 0
            s['u_ref'].append(zz(nref - prev_ref)); prev_ref = nref; s['u_shares'].append(sh); s['u_price'].append(zz(px // g - base))
            if o is not None: ages.remove(o[0]); del live[ref]
            live[nref] = [seq, sh, px]; ages.add(seq); seq += 1
    first = int(e['ts'][0]) if len(e) else 0
    return dict(n=len(e), g=g, first=first), s

def inverse(head, s):
    n, g = head['n'], head['g']; out = np.zeros(n, EV)
    it = {k: iter(v) for k, v in s.items()}; nx = lambda k: next(it[k])
    live = {}; ages = SortedList(); byseq = {}; seq = 0; last_px = {}; prev_ref = 0; prev_match = 0; ts = head['first']
    for i in range(n):
        typ = TYPES[nx('type')]; ts += uz(nx('gap')); out['ts'][i] = ts; out['type'][i] = typ
        if typ in b'AF':
            side = nx('a_side'); p = last_px.get(side, 0) + uz(nx('a_price'))
            last_px[side] = p; sh = nx('a_shares'); prev_ref += uz(nx('a_ref')); ref = prev_ref
            out['side'][i] = side; out['price'][i] = p * g; out['shares'][i] = sh; out['ref'][i] = ref
            live[ref] = [seq, sh, p * g]; ages.add(seq); byseq[seq] = ref; seq += 1; continue
        w = nx('which')
        if w == 0: ref = nx('esc_ref'); o = None
        else: sq = ages[len(ages) - w]; ref = byseq[sq]; o = live[ref]
        out['ref'][i] = ref
        if typ in b'ECX':
            full = nx('full'); sh = o[1] if full else nx('shares'); out['shares'][i] = sh
            if typ != ord('X'): prev_match += uz(nx('match')); out['new_ref'][i] = prev_match
            if typ == ord('C'):
                out['side'][i] = nx('c_flag'); base = o[2] // g if o is not None else 0; out['price'][i] = (base + uz(nx('c_price'))) * g
            if o is not None:
                o[1] -= sh
                if o[1] <= 0: ages.remove(o[0]); del live[ref]; del byseq[o[0]]
        elif typ == ord('D'):
            if o is not None: ages.remove(o[0]); del live[ref]; del byseq[o[0]]
        else:
            base = o[2] // g if o is not None else 0
            prev_ref += uz(nx('u_ref')); nref = prev_ref; sh = nx('u_shares'); p = base + uz(nx('u_price'))
            out['new_ref'][i] = nref; out['shares'][i] = sh; out['price'][i] = p * g
            if o is not None: ages.remove(o[0]); del live[ref]; del byseq[o[0]]
            live[nref] = [seq, sh, p * g]; ages.add(seq); byseq[seq] = nref; seq += 1
    return out

def pack(e):
    head, s = transform(e)
    body = b''.join(columns.enc(np.asarray(s[k], np.uint64)) for k in STREAMS)
    return struct.pack('<4sQQQ', b'ORD0', head['n'], head['g'], head['first']) + body, {k: len(columns.enc(np.asarray(s[k], np.uint64))) for k in STREAMS}

def unpack(b):
    _, n, g, first = struct.unpack_from('<4sQQQ', b, 0); o = 28; s = {}
    for k in STREAMS:
        v, o = columns.dec(b, o); s[k] = [int(x) for x in v]
    return inverse(dict(n=n, g=g, first=first), s)
