"""EXPERIMENTAL book-aware per-order codec for Nasdaq ITCH event tables: the C transform (ordc.c) and the C stream decoders,
behind ctypes. ordc_spec.py is the executable specification (pure Python, slow); this module gives the same bytes.
The stream layout may still change between versions."""
import ctypes as ct, numpy as np, os, struct

EV = np.dtype([('ts','<u8'),('ref','<u8'),('new_ref','<u8'),('shares','<u4'),('price','<u4'),('type','u1'),('side','u1')])
STREAMS = ['type','gap','a_side','a_price','a_shares','a_ref','which','esc_ref','full','shares','match','c_flag','c_price','u_ref','u_shares','u_price']

def _lib():
    from .. import _cpu     # the same copy (baseline or x86-64-v3) as carnet.level_blocks
    lib = _cpu.load(os.path.dirname(os.path.abspath(__file__)), '_libordc')
    if lib is None:
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'libordc.so')
        if not os.path.exists(p): raise ImportError('the compiled per-order codec (_libordc) is missing: reinstall the package')
        lib = ct.CDLL(p)
    if hasattr(lib, 'ordc_use_pdep') and _cpu.cpu_flags() & _cpu.CPU_SLOW_PDEP: lib.ordc_use_pdep(0)     # AMD Zen 1 and 2
    return lib
L = _lib()
NS = len(STREAMS); P = ct.POINTER(ct.c_uint64)
L.ordc_transform.restype = ct.c_int64; L.ordc_inverse.restype = ct.c_int64; L.ordc_inverse_cols.restype = ct.c_int64
def gcd_of(e):
    m = np.isin(e['type'], np.frombuffer(b'AFCU', np.uint8)); v = e['price'][m].astype(np.int64)
    if not len(v): return 1
    g = 0
    for i in range(0, len(v), 4096):      # stop as soon as the gcd reaches 1 (usual for share prices); same answer
        g = int(np.gcd(g, np.gcd.reduce(v[i:i + 4096])))
        if g == 1: break
    return g
def transform(e):
    n = len(e); g = gcd_of(e) or 1; bufs = [np.zeros(max(n, 1), np.uint64) for _ in range(NS)]; cnt = np.zeros(NS, np.int64)
    arr = (P * NS)(*[b.ctypes.data_as(P) for b in bufs]); e = np.ascontiguousarray(e)
    if L.ordc_transform(e.ctypes.data_as(ct.c_void_p), ct.c_int64(n), ct.c_uint64(g), arr, cnt.ctypes.data_as(ct.c_void_p)) < 0: raise ValueError('bad event')
    return dict(n=n, g=g, first=int(e['ts'][0]) if n else 0), {k: bufs[i][:cnt[i]] for i, k in enumerate(STREAMS)}
def inverse(head, s):
    if head["n"] != len(s['type']): raise ValueError('damaged section: event count does not match the type stream')
    n = head["n"]; out = np.empty(n, EV); bufs = [np.ascontiguousarray(s[k], np.uint64) for k in STREAMS]
    cnt = np.array([len(b) for b in bufs], np.int64); arr = (P * NS)(*[b.ctypes.data_as(P) for b in bufs])
    if L.ordc_inverse(ct.c_int64(n), ct.c_uint64(head['g']), ct.c_uint64(head['first']), arr, cnt.ctypes.data_as(ct.c_void_p), out.ctypes.data_as(ct.c_void_p)) < 0: raise ValueError('damaged streams')
    return out


def inverse_cols(head, s):
    """like inverse(), but straight into one array per column (no array of structs): {name: array}"""
    if head["n"] != len(s['type']): raise ValueError('damaged section: event count does not match the type stream')
    n = head["n"]; bufs = [np.ascontiguousarray(s[k], np.uint64) for k in STREAMS]
    cnt = np.array([len(b) for b in bufs], np.int64); arr = np.array([b.ctypes.data for b in bufs], np.uint64)      # the pointer table as one array
    out = {k: np.empty(n, EV.fields[k][0]) for k in EV.names}
    if L.ordc_inverse_cols(n, head['g'], head['first'], arr.ctypes.data, cnt.ctypes.data,
                           *[out[k].ctypes.data for k in ('ts', 'ref', 'new_ref', 'shares', 'price', 'type', 'side')]) < 0:
        raise ValueError('damaged streams')
    return out

# ---- fast whole-number stream decoder: same format as carnet.columns.dec, the hot loops in C
import numpy as _np
from ..legacy import kraken as _k
L.ws_unvar.restype = ct.c_int64; L.ws_bins.restype = ct.c_int64; L.ws_shift.restype = ct.c_int64
# declared argument types let the calls take plain integer addresses (arr.ctypes.data), far cheaper than building pointer objects;
# on a 106-event file the read was mostly this glue (about 0.28 ms)
_V, _I = ct.c_void_p, ct.c_int64
L.ws_unvar.argtypes = [_V, _I, _I, _V]; L.ws_bins.argtypes = [_V, _I, _V, _I, ct.c_uint64, _V]; L.ws_shift.argtypes = [_V, _I, _V, _I, _V, _I, ct.c_int, _V]
L.ordc_inverse_cols.argtypes = [_I, ct.c_uint64, ct.c_uint64, _V, _V] + [_V] * 7
def dec(b, o):
    try: return _dec(b, o)
    except struct.error: raise ValueError('damaged section') from None      # a cut stream: report it as damage, like every other check
def _dec(b, o):
    n = struct.unpack_from('<I', b, o)[0]; mode = b[o + 4]
    if mode == 0:
        raw, o2 = _k._unhb(b, o + 5)
        if n > len(raw): raise ValueError('damaged section')          # every value takes at least one byte
        out = _np.empty(n, _np.uint64); a = _np.frombuffer(raw, _np.uint8)
        if L.ws_unvar(a.ctypes.data, len(a), n, out.ctypes.data) < 0: raise ValueError('damaged section')
        return out, o2
    if mode == 2:
        sy, o2 = _k._unhb(b, o + 5); tot = struct.unpack_from('<Q', b, o2)[0]; o2 += 8; nbyte = (tot + 7) // 8
        if len(sy) != n or o2 + nbyte > len(b): raise ValueError('damaged section')
        s = _np.frombuffer(sy, _np.uint8); bits = _np.frombuffer(bytes(b[o2:o2 + nbyte]) + bytes(16), _np.uint8); out = _np.empty(n, _np.uint64)
        if L.ws_bins(s.ctypes.data, n, bits.ctypes.data, nbyte, tot, out.ctypes.data) < 0: raise ValueError('damaged section')
        return out, o2 + nbyte
    if mode == 1:
        sft, rn = struct.unpack_from('<BI', b, o + 5); o2 = o + 10; sym, o2 = _k._unhb(b, o2); er, o2 = _k._unhb(b, o2)
        low = _np.frombuffer(bytes(b[o2:o2 + rn]) + bytes(8), _np.uint8); o2 += rn
        if len(sym) != n or sft > 20: raise ValueError('damaged section')
        hs = _np.frombuffer(sym, _np.uint8); ea = _np.frombuffer(er, _np.uint8); out = _np.empty(n, _np.uint64)
        if L.ws_shift(hs.ctypes.data, n, ea.ctypes.data, len(ea), low.ctypes.data, len(low), sft, out.ctypes.data) < 0: raise ValueError('damaged section')
        return out, o2
    return _k._dec(b, o)


# ---- one C call for a whole section written with the package's own stream coder (version 1 layout)
L.ordc_read_v1.restype = ct.c_int64
L.ordc_read_v1.argtypes = [_V, _I, _V, _V, _I] + [_V] * 7
import zstandard as _zs
_ZDC = _zs.ZstdDecompressor()
@ct.CFUNCTYPE(ct.c_int64, ct.c_void_p, ct.c_int64, ct.c_void_p, ct.c_int64)
def _zd(src, slen, dst, rw):
    try:      # the same checks as _unhb: the frame may not claim another size, and must give exactly rw bytes
        y = ct.string_at(src, slen); cs = _zs.frame_content_size(y)
        if cs not in (-1, rw): return -1
        raw = _ZDC.decompress(y, max_output_size=rw)
        if len(raw) != rw: return -1
        ct.memmove(dst, raw, rw); return rw
    except Exception: return -1
_ZDP = ct.cast(_zd, ct.c_void_p).value
_HUF = ct.cast(_k.L.huf_dec_n, ct.c_void_p).value
def read_v1(payload, n):
    """{column: array} for the section, or None where a piece is zstd-compressed (the caller then uses dec() per stream).
    Raises ValueError for a damaged section, as the Python path does."""
    if len(payload) < 28 or n < 0 or n > (1 << 31) or struct.unpack_from('<I', payload, 24)[0] != n:   # the type stream's count, before any allocation
        raise ValueError('damaged section: event count does not match the type stream')
    b = np.frombuffer(payload, np.uint8); out = {k: np.empty(n, EV.fields[k][0]) for k in EV.names}
    rc = L.ordc_read_v1(b.ctypes.data, len(b), _HUF, _ZDP, n, *[out[k].ctypes.data for k in ('ts', 'ref', 'new_ref', 'shares', 'price', 'type', 'side')])
    if rc == -2: return None
    if rc < 0: raise ValueError('damaged streams')
    return out

# ---- checkpoints for a two-thread replay: the state half way through, so two threads can replay the halves at once
class _CK(ct.Structure):
    _fields_ = [('pos', ct.c_int64 * NS), ('ts', ct.c_uint64), ('prev_ref', ct.c_uint64), ('prev_match', ct.c_uint64), ('last_px', ct.c_uint64 * 256),
                ('L', ct.c_int64), ('ref', ct.c_void_p), ('shares', ct.c_void_p), ('price', ct.c_void_p)]
L.ordc_ck_sizeof.restype = ct.c_int64
assert L.ordc_ck_sizeof() == ct.sizeof(_CK), 'checkpoint layout mismatch'
L.ordc_ck_make.restype = ct.c_int64; L.ordc_ck_make.argtypes = [_I, ct.c_uint64, ct.c_uint64, _V, _V, _I, _V] + [_V] * 7
L.ordc_seg.restype = ct.c_int64; L.ordc_seg.argtypes = [_I, ct.c_uint64, ct.c_uint64, _V, _V, _I, _I, _V, _I] + [_V] * 7
L.ordc_ck_free.argtypes = [_V]
CK_MIN = 500_000          # tables this long get a checkpoint (about 0.1 bits an event on QQQ; a reader with one thread ignores it)
_COLS = ('ts', 'ref', 'new_ref', 'shares', 'price', 'type', 'side')

def checkpoint(head, s):
    """bytes of the checkpoint at the middle event, or b'' (short tables)"""
    from ..columns import enc
    n = head['n']
    if n < CK_MIN: return b''
    i0 = n // 2; bufs = [np.ascontiguousarray(s[k], np.uint64) for k in STREAMS]
    cnt = np.array([len(b) for b in bufs], np.int64); arr = np.array([b.ctypes.data for b in bufs], np.uint64)
    tmp = {k: np.empty(i0, EV.fields[k][0]) for k in EV.names}; ck = _CK()
    if L.ordc_ck_make(n, head['g'], head['first'], arr.ctypes.data, cnt.ctypes.data, i0, ct.addressof(ck), *[tmp[k].ctypes.data for k in _COLS]) < 0:
        raise ValueError('bad event')
    try:
        Lv = ck.L; ref = np.ctypeslib.as_array(ct.cast(ck.ref, ct.POINTER(ct.c_uint64)), (Lv,)).copy() if Lv else np.zeros(0, np.uint64)
        sh = np.ctypeslib.as_array(ct.cast(ck.shares, ct.POINTER(ct.c_int32)), (Lv,)).copy() if Lv else np.zeros(0, np.int32)
        px = np.ctypeslib.as_array(ct.cast(ck.price, ct.POINTER(ct.c_uint32)), (Lv,)).copy() if Lv else np.zeros(0, np.uint32)
        lp = [(i, ck.last_px[i]) for i in range(256) if ck.last_px[i]]
        zz = lambda v: ((v.astype(np.int64) << 1) ^ (v.astype(np.int64) >> 63)).astype(np.uint64)
        out = struct.pack('<BqQQQ', 1, i0, ck.ts, ck.prev_ref, ck.prev_match) + struct.pack('<16q', *ck.pos) + struct.pack('<H', len(lp))
        out += b''.join(struct.pack('<BQ', i, v) for i, v in lp) + struct.pack('<q', Lv)
        return out + enc(zz(np.diff(ref.astype(np.int64), prepend=np.int64(0)))) + enc(sh.astype(np.uint64)) + enc(zz(np.diff(px.astype(np.int64), prepend=np.int64(0))))
    finally: L.ordc_ck_free(ct.addressof(ck))

def inverse_cols_parallel(head, s, ckb):
    """inverse_cols on two threads from a checkpoint; raises ValueError if the checkpoint does not match the streams"""
    from concurrent.futures import ThreadPoolExecutor
    if len(ckb) < 37 + 128 + 2: raise ValueError('damaged checkpoint')
    ver, i0, ts, pr, pm = struct.unpack_from('<BqQQQ', ckb, 0); o = 33; pos = struct.unpack_from('<16q', ckb, o); o += 128
    nl = struct.unpack_from('<H', ckb, o)[0]; o += 2; ck = _CK()
    if ver != 1 or not 0 < i0 < head['n'] or o + 9 * nl + 8 > len(ckb): raise ValueError('damaged checkpoint')
    for _ in range(nl):
        i, v = struct.unpack_from('<BQ', ckb, o); o += 9; ck.last_px[i] = v
    Lv = struct.unpack_from('<q', ckb, o)[0]; o += 8
    uz = lambda u: (u >> np.uint64(1)).astype(np.int64) ^ -(u & np.uint64(1)).astype(np.int64)
    dr, o = dec(ckb, o); dsh, o = dec(ckb, o); dpx, o = dec(ckb, o)
    if not (len(dr) == len(dsh) == len(dpx) == Lv) or o != len(ckb) or Lv > head['n']: raise ValueError('damaged checkpoint')
    ref = np.cumsum(uz(dr)).astype(np.uint64); sh = dsh.astype(np.int32); px = np.cumsum(uz(dpx)).astype(np.uint32)
    for k in range(NS): ck.pos[k] = pos[k]
    ck.ts, ck.prev_ref, ck.prev_match, ck.L = ts, pr, pm, Lv; ck.ref, ck.shares, ck.price = ref.ctypes.data, sh.ctypes.data, px.ctypes.data
    n = head["n"]; bufs = [np.ascontiguousarray(s[k], np.uint64) for k in STREAMS]
    if n != len(bufs[0]): raise ValueError('damaged section: event count does not match the type stream')
    cnt = np.array([len(b) for b in bufs], np.int64); arr = np.array([b.ctypes.data for b in bufs], np.uint64)
    out = {k: np.empty(n, EV.fields[k][0]) for k in EV.names}; ptrs = [out[k].ctypes.data for k in _COLS]; cka = ct.addressof(ck)
    with ThreadPoolExecutor(2) as ex:      # ctypes releases the GIL during each call, so the halves run at once
        a = ex.submit(L.ordc_seg, n, head['g'], head['first'], arr.ctypes.data, cnt.ctypes.data, 0, i0, cka, 0, *ptrs)
        b = ex.submit(L.ordc_seg, n, head['g'], head['first'], arr.ctypes.data, cnt.ctypes.data, i0, n, cka, 1, *ptrs)
        ra, rb = a.result(), b.result()
    if ra < 0 or rb < 0: raise ValueError('damaged streams or checkpoint')
    return out
