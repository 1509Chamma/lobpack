"""Damage valid files at random and read them, and describe them as `carnet info` does: every read must either succeed or
raise ValueError, never crash.
Run it under a build with AddressSanitizer (see .github/workflows/ci.yml) to catch invalid memory access as well."""
import argparse, os, random, struct, numpy as np
import carnet
from carnet import level_blocks
from carnet.fileinfo import describe

def samples():
    rng = np.random.default_rng(0); msg = np.repeat(np.arange(200), 4)
    lv = dict(ts_recv=10**18 + msg * 997, ts_exch=10**18 + msg * 997 - 5000, msg=msg, side=np.tile(np.array([1, 1, -1, -1], np.int8), 200),
              price=np.round(100 + np.tile([0.0, -0.01, 0.01, 0.02], 200), 2), size=np.round(rng.uniform(0, 3, 800), 3))
    gen = dict(a=rng.integers(-5, 5, 500), b=rng.normal(size=500))
    e = np.load(os.path.join(os.path.dirname(carnet.__file__), 'tests', 'synth_itch.npy'))
    t = {k: e[k] for k in e.dtype.names}
    # whole snapshots of a 30-level book with a few changes each: two blocks stored as changes, then a block of whole snapshots
    b = {1000 - i: 5 + i for i in range(30)}; a = {1001 + i: 7 + i for i in range(30)}; rows = []
    for m in range(1500):
        d = b if m % 2 else a; d[list(d)[m * 7 % 30]] = 1 + m % 97
        k = 30 if m < 1200 else 2
        for s, side in ((1, sorted(b, reverse=True)[:k]), (-1, sorted(a)[:k])): rows += [(10**18 + m * 10**9, m, s, p, (b if s == 1 else a)[p]) for p in side]
    x = np.array(rows, np.int64); sn = dict(ts_recv=x[:, 0], ts_exch=x[:, 0] - 3000, msg=x[:, 1], side=x[:, 2].astype(np.int8), price=x[:, 3], size=x[:, 4])
    out = [carnet.write(lv), carnet.write(gen), carnet.write(t, coder='carnet'), carnet.write(sn, layout='snapshots')]
    try:
        out.append(carnet.write(t, coder='pcodec'))
        small_grid(); out.append(carnet.write(t, index=True))      # paged streams, seek table and checkpoints (section ORSK)
        out.append(open(os.path.join(os.path.dirname(carnet.__file__), 'tests', 'golden', 'synth_itch_v3_orsk1_small_grid.obf'), 'rb').read())
    except ImportError: pass
    return out

def small_grid():
    """pages of 128 events and checkpoints every 256, a full one every 4, so the 3,000-event sample has 24 pages and 11 checkpoints
    (3 full, 8 deltas) to damage, and whole reads on several threads start parts at them"""
    from carnet.experimental import ordc_seek as S
    S.PAGE_EVENTS, S.CHUNK_EVENTS, S.PAGES_PER_CHUNK, S.CK_GRID, S.CK_SPACING = 128, 512, 4, 256, ((1_000_000, 256),)
    S.CK_FULL_EVERY = 4; S.THREADS_MIN_EVENTS = 1000      # whole reads on two threads read in parts from checkpoints

def _whole_read_on(b, threads):
    """a whole read with CARNET_THREADS set to threads (whole reads of index files start parts at checkpoints)"""
    was = os.environ.get('CARNET_THREADS'); os.environ['CARNET_THREADS'] = str(threads)
    try: carnet.read(b)
    finally:
        if was is None: os.environ.pop('CARNET_THREADS')
        else: os.environ['CARNET_THREADS'] = was

def read_some(b, r):
    """a whole read, then for files with a seek table a whole read on 1 to 3 threads, a row range and a time range (the parts a
    range read touches). Each read is tried even when an earlier one refused the file, since the range paths decode and replay
    differently; a ValueError is raised after all of them if any refused it, and any other error at once."""
    reads = [lambda: carnet.read(b)]
    if b'ORSK' in b:
        i = r.randrange(3001); t = 14_000_000_000_000 + r.randrange(22 * 10**12); rows = (i, i + r.randrange(1500)); span = r.randrange(10**12)
        reads += [lambda: _whole_read_on(b, r.choice((1, 2, 3))), lambda: carnet.read(b, rows=rows), lambda: carnet.read(b, start=t, end=t + span)]
    refused = None
    for one in reads:
        try: one()
        except ValueError as e: refused = refused or e
    if refused: raise refused

def damage_and_reseal(buf, r, tag=None):
    """damage the payload of one block or section (only sections tagged tag, if given), then recompute the checksums that cover
    it, so that the decoder itself sees the damaged bytes (a file damaged on purpose would look like this)"""
    b = bytearray(buf); k = struct.unpack_from('<I', b, 4)[0]; hl = 8 + 32 * k; o = hl + 8
    parts = []                                                   # (kind, start, end, index)
    for i in range(k):
        ln = struct.unpack_from('<q', b, 8 + 32 * i + 8)[0]; parts.append(('block', o, o + ln, i)); o += ln
    while o + 20 <= len(b):
        ln = struct.unpack_from('<Q', b, o + 4)[0]; parts.append(('section', o + 12, o + 12 + ln, o)); o += 20 + ln
    if tag is not None:
        parts = [p for p in parts if p[0] == 'section' and bytes(b[p[3]:p[3] + 4]) == tag]
    kind, s, e, i = r.choice(parts)
    if e <= s: return bytes(b)
    for _ in range(r.randint(1, 6)):
        j = r.randrange(s, e)
        if r.random() < 0.7: b[j] ^= 1 << r.randrange(8)
        else: b[j] = r.randrange(256)
    if kind == 'block':
        struct.pack_into('<Q', b, 8 + 32 * i + 24, level_blocks._xxh(bytes(b[s:e])))
        struct.pack_into('<Q', b, hl, level_blocks._xxh(bytes(b[:hl])))
    else:
        struct.pack_into('<Q', b, e, level_blocks._xxh(bytes(b[i:e])))
    return bytes(b)

def _read(b, r):
    """True if the damaged file reads (read_some); `info` on it must also give either a description or ValueError"""
    try: describe(b)
    except ValueError: pass
    try: read_some(b, r); return True
    except ValueError: return False

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--rounds', type=int, default=1000); ap.add_argument('--reseal', action='store_true', help='recompute checksums after damaging, so the decoders see the damage')
    ap.add_argument('--section', help='with --reseal: damage only this section (e.g. ORSK) of the files that have it'); a = ap.parse_args()
    tag = a.section.encode() if a.section else None
    files = [f for f in samples() if tag is None or tag in f]; r = random.Random(1); ok = bad = 0
    for i in range(a.rounds):
        if a.reseal:
            b = damage_and_reseal(r.choice(files), r, tag)
            if _read(b, r): ok += 1
            else: bad += 1
            continue
        b = bytearray(r.choice(files))
        for _ in range(r.randint(1, 8)):
            if len(b) < 2: break
            how = r.random()
            if how < 0.6: b[r.randrange(len(b))] ^= 1 << r.randrange(8)
            elif how < 0.8: del b[r.randrange(len(b)):]
            else: b[r.randrange(len(b))] = r.randrange(256)
        if _read(bytes(b), r): ok += 1
        else: bad += 1
    print(f"{a.rounds} damaged files{' (checksums recomputed)' if a.reseal else ''}: {bad} rejected with an error, {ok} read (no crash)")

if __name__ == '__main__': main()
