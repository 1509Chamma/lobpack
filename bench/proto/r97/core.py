"""r97 core: parse lobpack (obf6) blocks, reproduce their streams, compute per-row contexts, and cost sub-streams with lobpack's own huf_enc.
Real bytes: every sub-stream is Huffman coded by L.huf_enc exactly as encode_block stores a stream (kind 0/2/3), plus 9 bytes of stream header."""
import sys, os, struct, numpy as np
os.environ['OBF_THREADS'] = '1'
sys.path.insert(0, '/home/claude')
from obf import obf6
import numba as nb_
L = obf6.L; p_ = obf6.p_; l_ = obf6.l_
NAMES = obf6.NAMES
IDX = {k: i for i, k in enumerate(NAMES)}
SLOTS = 4096

def load(name):
    d = np.load(f'/home/claude/bench/proto/r94/cache/{name}.npz')
    return d['T'], d['ex'] // 1000, d['nb'], d['na'], d['P'], d['q']

def enc_len(x):
    """bytes lobpack stores for a stream with these bytes (encode_block's rule), without the 9-byte stream header"""
    x = np.ascontiguousarray(x, np.uint8)
    if len(x) == 0: return 0
    dst = np.zeros(len(x) * 2 + 700, np.uint8)
    k = L.huf_enc(p_(x), l_(len(x)), p_(dst))
    if k == -1: return 1
    if 0 < k < len(x): return k
    return len(x)

def split_cost(sym, ctx, nctx):
    """bytes of the sub-streams sym[ctx==c] (each its own Huffman table) + 9 B header for each extra stream"""
    tot = 0
    for c in range(nctx):
        tot += enc_len(sym[ctx == c])
    return tot + 9 * (nctx - 1)

def parse(buf):
    """per block: header fields and every stream's decoded bytes and stored length"""
    nbk = struct.unpack_from('<I', buf, 4)[0]; o = 8 + 32 * nbk + 8; out = []
    for b in range(nbk):
        t, ln, rows, _ = struct.unpack_from('<qqqQ', buf, 8 + 32 * b); blk = buf[o:o + ln]; o += ln
        hdr = struct.unpack_from('<4sqqqqqqII', blk, 0); k = hdr[7]; oo = 60
        meta = [struct.unpack_from('<BII', blk, oo + 9 * j) for j in range(k)]; oo += 9 * k; S = []; stored = []
        for f, sl, raw in meta:
            y = blk[oo:oo + sl]; oo += sl
            if f == 0: S.append(np.frombuffer(bytes(y), np.uint8))
            elif f == 3: S.append(np.full(raw, y[0], np.uint8))
            else:
                src = np.zeros(sl + 64, np.uint8); src[:sl] = np.frombuffer(y, np.uint8); dst = np.zeros(raw + 64, np.uint8)
                n = L.huf_dec_n(p_(src), l_(sl), p_(dst), l_(raw)); assert n >= 0
                S.append(dst[:raw].copy())
            stored.append(sl)
        out.append(dict(M=hdr[1], n=hdr[2], flags=hdr[8], S=S, stored=stored, blen=ln))
    return out

def block_cuts(T, nb, na, chunk_s=600):
    c = (T - T[0]) // (chunk_s * 10**9); cut = np.r_[0, np.flatnonzero(np.diff(c)) + 1, len(T)]; J = np.r_[0, np.cumsum(nb + na)]
    return cut, J

@nb_.njit(cache=True)
def binq(v):
    u = v + 1; b = 63
    while b > 0 and (u >> b) == 0: b -= 1
    if b < 2: return 4 * b + (u - (1 << b)), 0, 0
    return 4 * b + ((u >> (b - 2)) & 3), u & ((1 << (b - 2)) - 1), b - 2

@nb_.njit(cache=True)
def rows_pass(nbm, nam, P, q):
    """one pass over a block's rows in order: price symbols as lobpack makes them (refs off), and the per-row and per-kept-row
    state a reader could keep. Slot = lobpack's (signed price mod 4096, side)."""
    n = len(P); M = len(nbm)
    side = np.zeros(n, np.uint8); t_ = np.zeros(n, np.int32); cnt = np.zeros(n, np.int32); rm = np.zeros(n, np.uint8)
    psym = np.zeros(n, np.uint8); pnb = np.zeros(n, np.int32); prm = np.zeros(n, np.uint8)  # prm: previous row (block order) removed
    msg = np.zeros(n, np.int32)
    nk = 0
    for i in range(n):
        if q[i] > 0: nk += 1
    # kept-row features
    kA = np.zeros(nk, np.uint8)   # slot's last kept row is at this price
    kB = np.zeros(nk, np.uint8)   # ... and that level was not removed since
    kR = np.zeros(nk, np.uint8)   # slot's last kept row at this price and the level was removed since (came back)
    kJ = np.zeros(nk, np.uint8)   # 0 q==S1, 1 q==S2, 2 q==S3, 3 other (S = slot's last 3 kept sizes, any price)
    kH = np.zeros(nk, np.uint8)   # how many slot sizes exist (0..3)
    kE = np.zeros(nk, np.uint8)   # eligible for 'second before': q==S3, q!=S1, q!=S2
    kRow = np.zeros(nk, np.int64)
    kS1 = np.zeros(nk, np.int64); kS2 = np.zeros(nk, np.int64)
    SLP = np.zeros(2 * SLOTS, np.int64); GONE = np.zeros(2 * SLOTS, np.uint8)
    S1 = np.zeros(2 * SLOTS, np.int64); S2 = np.zeros(2 * SLOTS, np.int64); S3 = np.zeros(2 * SLOTS, np.int64); NS = np.zeros(2 * SLOTS, np.int64)
    fp = np.zeros(2, np.int64); j = 0; k = 0; lastrm = 0
    for m in range(M):
        for sd in (1, 0):
            c = nbm[m] if sd == 1 else nam[m]
            for t in range(c):
                p = P[j]; r = 1 if q[j] == 0 else 0
                if t == 0:
                    d = p - fp[sd]; v = (d << 1) ^ (d >> 63); fp[sd] = p
                else:
                    v = (P[j - 1] - p - 1) if sd == 1 else (p - P[j - 1] - 1)
                bn, raw, nbt = binq(v)
                psym[j] = bn * 2 + r; pnb[j] = nbt; side[j] = sd; t_[j] = t; cnt[j] = c; rm[j] = r; prm[j] = lastrm; msg[j] = m; lastrm = r
                sp = -p if sd == 1 else p
                h = (sp & (SLOTS - 1)) | (sd * SLOTS)
                if r:
                    if SLP[h] == p: GONE[h] = 1
                else:
                    kA[k] = 1 if SLP[h] == p else 0
                    kB[k] = 1 if (SLP[h] == p and GONE[h] == 0) else 0
                    kR[k] = 1 if (SLP[h] == p and GONE[h] == 1) else 0
                    x = q[j]; ns = NS[h]
                    kH[k] = 3 if ns >= 3 else ns
                    if ns >= 1 and x == S1[h]: kJ[k] = 0
                    elif ns >= 2 and x == S2[h]: kJ[k] = 1
                    elif ns >= 3 and x == S3[h]: kJ[k] = 2
                    else: kJ[k] = 3
                    kE[k] = 1 if (ns >= 3 and x == S3[h] and x != S1[h] and x != S2[h]) else 0
                    kS1[k] = S1[h]; kS2[k] = S2[h]
                    kRow[k] = j
                    S3[h] = S2[h]; S2[h] = S1[h]; S1[h] = x; NS[h] = ns + 1; SLP[h] = p; GONE[h] = 0
                    k += 1
                j += 1
    return side, t_, cnt, rm, psym, pnb, prm, msg, kA, kB, kR, kJ, kH, kE, kRow, kS1, kS2

@nb_.njit(cache=True)
def getbits(B, pos, n):
    v = 0
    for i in range(n):
        bp = pos + i
        v |= ((B[bp >> 3] >> (bp & 7)) & 1) << i
    return v

@nb_.njit(cache=True)
def size_check(ids, bz, qk, kS1, kS2):
    """walk the kept rows: raw bits per id (lobpack's ent()), rebuild digits / copy / change / undo sizes and compare with the data.
    Returns (mismatches, checked, bit offset per row, raw bits per row)."""
    nk = len(ids); pos = 0; bad = 0; chk = 0; off = np.zeros(nk, np.int64); nbits = np.zeros(nk, np.int32)
    P10 = np.array([1, 10, 100, 1000, 10000, 100000, 1000000, 10000000, 100000000, 1000000000, 10000000000, 100000000000, 1000000000000], np.int64)
    for k in range(nk):
        i = ids[k]; off[k] = pos
        if i < 832:
            tz = i >> 6; z = i & 63; nbt = z - 1; x = getbits(bz, pos, nbt); val = ((1 << (z - 1)) + x) * P10[tz]
            chk += 1; bad += val != qk[k]
        elif i < 1088 or (1216 <= i < 1344):
            bn = (i - 832) & 127 if i < 1088 else i - 1216; b = bn >> 2; sub = bn & 3
            if b < 2: base = (1 << b) + sub; nbt = 0
            else: base = (4 + sub) << (b - 2); nbt = b - 2
            u = base | getbits(bz, pos, nbt)
            if i < 960:
                chk += 1; bad += qk[k - u] != qk[k]
            elif i >= 1216:
                z = u - 1; ch = (z >> 1) ^ -(z & 1); chk += 1; bad += (kS1[k] + ch) != qk[k]
        elif i == 1344:
            nbt = 0; chk += 1; bad += kS2[k] != qk[k]
        else:
            nbt = 0
        nbits[k] = nbt; pos += nbt
    return bad, chk, off, nbits

def size_ids(S):
    sym = S[IDX['size_sym']]; dic = S[IDX['dictionary']].view('<u2'); esc = S[IDX['escapes']].view('<u2')
    idv = np.empty(len(sym), np.int64); e = sym == 255; idv[~e] = dic[sym[~e]]; idv[e] = esc[:e.sum()]
    return idv

def size_streams(ids, corr_kind):
    """rebuild size_sym, dictionary and escapes from ids exactly as enc6 does (commonest first, ties by id, at most 255 entries)"""
    u, c = np.unique(ids, return_counts=True)
    order = np.lexsort((u, -c)); ordv = u[order]; nd = min(len(ordv), 255)
    code = np.full(1346, 255, np.int64); code[ordv[:nd]] = np.arange(nd)
    sym = code[ids].astype(np.uint8)
    dic = ordv[:nd].astype('<u2').view(np.uint8)
    esc = ids[sym == 255].astype('<u2').view(np.uint8)
    return sym, dic, esc

def bits_bytes(nbits_total):
    return (nbits_total + 64 + 7) // 8

def repack_bits(bz, off, nbits, keep):
    """bits_size with the raw bits of rows where keep is False taken out (LSB-first stream, 8 zero bytes after)"""
    tot = int(nbits.sum())
    allb = np.unpackbits(bz, bitorder='little')[:tot]
    mask = np.ones(tot, bool)
    drop = np.flatnonzero(~keep & (nbits > 0))
    if len(drop):
        # mark dropped ranges
        st = off[drop]; ln = nbits[drop]
        idx = np.repeat(st, ln) + (np.arange(ln.sum()) - np.repeat(np.cumsum(ln) - ln, ln))
        mask[idx] = False
    nb2 = allb[mask]
    out = np.packbits(np.r_[nb2, np.zeros(64, np.uint8)], bitorder='little')
    return out
