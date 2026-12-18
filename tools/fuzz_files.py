"""Damage valid files at random and read them, and describe them as `lobpack info` does: every read must either succeed or
raise ValueError, never crash.
Run it under a build with AddressSanitizer (see .github/workflows/ci.yml) to catch invalid memory access as well."""
import argparse, os, random, struct, numpy as np
import lobpack
from lobpack import obf6
from lobpack.fileinfo import describe

def samples():
    rng = np.random.default_rng(0); msg = np.repeat(np.arange(200), 4)
    lv = dict(ts_recv=10**18 + msg * 997, ts_exch=10**18 + msg * 997 - 5000, msg=msg, side=np.tile(np.array([1, 1, -1, -1], np.int8), 200),
              price=np.round(100 + np.tile([0.0, -0.01, 0.01, 0.02], 200), 2), size=np.round(rng.uniform(0, 3, 800), 3))
    gen = dict(a=rng.integers(-5, 5, 500), b=rng.normal(size=500))
    e = np.load(os.path.join(os.path.dirname(lobpack.__file__), 'tests', 'itch_A_3000.npy'))
    t = {k: e[k] for k in e.dtype.names}
    out = [lobpack.write(lv), lobpack.write(gen), lobpack.write(t, coder='lobpack')]
    try: out.append(lobpack.write(t, coder='pcodec'))
    except ImportError: pass
    return out

def damage_and_reseal(buf, r):
    """damage the payload of one block or section, then recompute the checksums that cover it, so that the decoder itself
    sees the damaged bytes (a file damaged on purpose would look like this)"""
    b = bytearray(buf); k = struct.unpack_from('<I', b, 4)[0]; hl = 8 + 32 * k; o = hl + 8
    parts = []                                                   # (kind, start, end, index)
    for i in range(k):
        ln = struct.unpack_from('<q', b, 8 + 32 * i + 8)[0]; parts.append(('block', o, o + ln, i)); o += ln
    while o + 20 <= len(b):
        ln = struct.unpack_from('<Q', b, o + 4)[0]; parts.append(('section', o + 12, o + 12 + ln, o)); o += 20 + ln
    kind, s, e, i = r.choice(parts)
    if e <= s: return bytes(b)
    for _ in range(r.randint(1, 6)):
        j = r.randrange(s, e)
        if r.random() < 0.7: b[j] ^= 1 << r.randrange(8)
        else: b[j] = r.randrange(256)
    if kind == 'block':
        struct.pack_into('<Q', b, 8 + 32 * i + 24, obf6._xxh(bytes(b[s:e])))
        struct.pack_into('<Q', b, hl, obf6._xxh(bytes(b[:hl])))
    else:
        struct.pack_into('<Q', b, e, obf6._xxh(bytes(b[i:e])))
    return bytes(b)

def _read(b):
    """True if the damaged file reads; `info` on it must also give either a description or ValueError"""
    try: describe(b)
    except ValueError: pass
    try: lobpack.read(b); return True
    except ValueError: return False

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--rounds', type=int, default=1000); ap.add_argument('--reseal', action='store_true', help='recompute checksums after damaging, so the decoders see the damage'); a = ap.parse_args()
    files = samples(); r = random.Random(1); ok = bad = 0
    for i in range(a.rounds):
        if a.reseal:
            b = damage_and_reseal(r.choice(files), r)
            if _read(b): ok += 1
            else: bad += 1
            continue
        b = bytearray(r.choice(files))
        for _ in range(r.randint(1, 8)):
            if len(b) < 2: break
            how = r.random()
            if how < 0.6: b[r.randrange(len(b))] ^= 1 << r.randrange(8)
            elif how < 0.8: del b[r.randrange(len(b)):]
            else: b[r.randrange(len(b))] = r.randrange(256)
        if _read(bytes(b)): ok += 1
        else: bad += 1
    print(f"{a.rounds} damaged files{' (checksums recomputed)' if a.reseal else ''}: {bad} rejected with an error, {ok} read (no crash)")

if __name__ == '__main__': main()
