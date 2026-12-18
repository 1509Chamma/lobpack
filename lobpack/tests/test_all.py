"""python -m pytest --pyargs lobpack.tests   (or: python -m lobpack.tests.test_all)"""
import os, re, struct, numpy as np
import pytest
import lobpack
from lobpack import obf6
HERE = os.path.dirname(os.path.abspath(__file__))
BLOCK_FLAGS_AT = 4 + 6 * 8 + 4      # OBF6 block header (docs/SPEC.md): magic, six i64 fields, the stream count, then the u32 flags
RESERVED_FLAG_BITS = (17, 20, 31)  # one bit of each reserved range a reader must refuse
BLOCK_DATA_AT = BLOCK_FLAGS_AT + 4 + 2  # a byte inside the first stream entry, just after the flags (docs/SPEC.md section 3)
REFS_FLAG_BIT = 16                 # set in a block that uses price references (docs/SPEC.md section 7)
BLOCK_SECONDS = 600                # obf6.write's default block length
def rd(n): return open(os.path.join(HERE, n), 'rb').read()

def test_arrays():
    for f, e in (('tiny_plain', 'tiny_expected'), ('tiny_refs', 'tiny_expected'), ('slot_step', 'slot_step_expected')):
        g = obf6.read(rd(f + '.obf6'), flat=False); x = np.load(os.path.join(HERE, e + '.npz'))
        for k in ('recv_ns', 'exch_us', 'n_bids', 'n_asks', 'price', 'size'): assert (g[k] == x[k]).all(), (f, k)

def test_feed_order_and_heartbeats():
    b = rd('feed_2000.obf6'); x = np.load(os.path.join(HERE, 'feed_2000_expected.npz')); g = obf6.read(b, feed_order=True); m = obf6.read(b, flat=False); hb = obf6.read_heartbeats(b)
    assert (g['price'] == x['price']).all() and (g['size'] == x['size']).all() and (g['side'] == x['is_bid']).all()
    assert (m['recv_ns'] == x['recv_ns']).all() and ((m['n_bids'] + m['n_asks']) == x['changes']).all() and all((hb[k] == x['hb_' + k]).all() for k in hb)

def test_files_from_before_the_interface_still_unpack():
    assert lobpack.unpack(rd('bybit_400.obf6')) == rd('bybit_400.jsonl')
    assert lobpack.unpack(rd('coinbase_320.obf6')) == rd('coinbase_320.jsonl')
    for v in ('a', 'b', 'a2', 'b2'): assert lobpack.unpack(rd('kraken_%s.obf6' % v)) == rd('kraken_%s.jsonl' % v[0])

def test_every_venue_round_trip_and_load():
    for name, src in (('bybit', 'bybit_400.jsonl'), ('coinbase', 'coinbase_320.jsonl'), ('kraken', 'kraken_a.jsonl')):
        t = rd(src); A = lobpack.pack(t); m = lobpack.meta(A)
        assert m['venue'] == name and lobpack.unpack(A) == t
        d = lobpack.load(A); assert d['venue'] == name and len(d['recv_ns']) > 0
    a = rd('kraken_a.jsonl'); b = rd('kraken_b.jsonl'); A = lobpack.pack(a); B = lobpack.pack(b, after=A)
    assert lobpack.unpack(B) == b and lobpack.meta(B)['checksums_stored'] < lobpack.meta(lobpack.pack(b))['checksums_stored']

class Csv(lobpack.LevelFeed):
    """a made-up venue: lines 'recv_ns,exch_ns,B|S,price,size;...' with prices and sizes in whole units"""
    name = 'toy-csv'
    @classmethod
    def sniff(cls, head): return head[:4] == b'TOY,'
    @classmethod
    def configure(cls, lines): return dict(symbol='TOY', price_decimals=0, size_decimals=0)
    def parse(self, line):
        m = re.match(rb'TOY,(\d+),(\d+),(.*)\n\Z', line)
        if not m: return None
        rows = [(r[0:1] == b'B', int(r.split(b':')[1]), int(r.split(b':')[2])) for r in m.group(3).split(b';')]
        return lobpack.LevelMessage(int(m.group(1)), int(m.group(2)), rows)
    def render(self, it):
        return b'TOY,%d,%d,%s\n' % (it.recv_ns, it.exch_ns, b';'.join(b'%s:%d:%d' % (b'B' if b else b'S', p, q) for b, p, q in it.rows))

def test_a_new_venue_needs_only_the_four_methods():
    if 'toy-csv' not in lobpack.REGISTRY: lobpack.register(Csv)
    t = b''.join(b'TOY,%d,%d,B:%d:%d;S:%d:%d\n' % (1000 + 10 * i, 990 + 10 * i, 100 - i % 3, i + 1, 101 + i % 2, 0 if i % 5 == 0 else 7) for i in range(300)) + b'a line of another shape\n'
    A = lobpack.pack(t); assert lobpack.unpack(A) == t and lobpack.meta(A)['venue'] == 'toy-csv' and lobpack.meta(A)['text_lines'] == 1
    d = lobpack.load(A); assert len(d['recv_ns']) == 300 and d['price'][0] == 100

def test_damage():
    for f in ('kraken_b2.obf6', 'coinbase_320.obf6'):
        b = bytearray(rd(f)); b[len(b) // 2] ^= 1
        try: lobpack.unpack(bytes(b)); assert False
        except ValueError: pass

if __name__ == '__main__':
    for t in [v for k, v in list(globals().items()) if k.startswith('test_')]: t(); print('ok', t.__name__)


def test_frames_roundtrip():
    """DataFrame layer: levels layout, generic columns, extra columns and the fallback all come back exactly"""
    import numpy as np, pandas as pd, lobpack
    rng = np.random.default_rng(1); n = 500; msg = np.repeat(np.arange(100), 5)
    df = pd.DataFrame(dict(ts_recv=1_700_000_000_000_000_000 + msg * 1000, ts_exch=1_700_000_000_000_000_000 + msg * 1000 - 7000, msg=msg,
                           side=np.tile(np.array([1, 1, -1, -1, -1], np.int8), 100), price=np.round(100 + np.tile([0.0, -0.01, 0.02, 0.03, 0.05], 100), 2),
                           size=np.round(rng.uniform(0, 5, n), 4), note=rng.integers(0, 9, n)))
    b = lobpack.write(df); assert lobpack.read_pandas(b).equals(df)
    g = pd.DataFrame(dict(x=rng.normal(size=50), y=np.arange(50, dtype=np.uint8), z=np.tile([True, False], 25)))
    assert lobpack.read_pandas(lobpack.write(g)).equals(g)
    try:
        import polars as pl
        assert lobpack.read_polars(lobpack.write(pl.from_pandas(df))).equals(pl.from_pandas(df))
    except ImportError:
        pass


def test_itch_layout_experimental():
    """the experimental per-order codec: 3,000 Nasdaq ITCH events (stock A, 30 Jan 2019) round-trip exactly, and damage is caught"""
    import os, numpy as np, lobpack
    e = np.load(os.path.join(os.path.dirname(__file__), 'itch_A_3000.npy'))
    t = {k: e[k] for k in e.dtype.names}
    b = lobpack.write(t); back = lobpack.read(b)
    assert all(np.array_equal(back[k], t[k]) and back[k].dtype == t[k].dtype for k in t)
    bad = bytearray(b); bad[len(b) // 2] ^= 0x40
    try:
        lobpack.read(bytes(bad)); assert False, 'damage not detected'
    except ValueError:
        pass


def test_golden_files_still_read():
    """the compatibility promise: files written by 0.23.0 in stable layouts read back to the same content in every later version"""
    import os, json, hashlib, numpy as np, lobpack
    G = os.path.join(os.path.dirname(__file__), 'golden'); man = json.load(open(os.path.join(G, 'MANIFEST.json')))
    for name, m in man['files'].items():
        b = open(os.path.join(G, name), 'rb').read()
        if m['kind'] == 'recording':
            out = lobpack.unpack(b); out = out.encode() if isinstance(out, str) else out
            assert hashlib.sha256(out).hexdigest() == m['sha256_of_unpacked'], name
        else:
            d = lobpack.read(b)
            h = hashlib.sha256(b''.join(k.encode() + str(np.asarray(v).dtype).encode() + np.ascontiguousarray(v).tobytes() for k, v in d.items())).hexdigest()
            assert h == m['sha256_of_values'], name


def test_itch_both_coders_read():
    """itch layout: version 1 (own coder) and version 2 (Pcodec, if installed) both round-trip"""
    import os, numpy as np, lobpack
    e = np.load(os.path.join(os.path.dirname(__file__), 'itch_A_3000.npy')); t = {k: e[k] for k in e.dtype.names}
    coders = ['lobpack']
    try:
        import pcodec  # noqa: F401
        coders.append('pcodec')
    except ImportError:
        pass
    for c in coders:
        b = lobpack.write(t, coder=c); m = lobpack.frames.meta(b); assert b'MTZ1' in lobpack.obf6.sections(b) and b'META' not in lobpack.obf6.sections(b)
        assert m['coder'] == c and m['version'] == (2 if c == 'pcodec' else 1)
        back = lobpack.read(b); assert all(np.array_equal(back[k], t[k]) for k in t)

def test_itch_checkpoint_two_threads(monkeypatch):
    """a replay checkpoint (section ORCK) gives the same table with one or two threads, and old-style reads ignore it"""
    import os
    from lobpack.experimental import ordc
    from lobpack import obf6
    e = np.load(os.path.join(os.path.dirname(lobpack.__file__), 'tests', 'itch_A_3000.npy')); t = {k: e[k] for k in e.dtype.names}
    monkeypatch.setattr(ordc, 'CK_MIN', 1000)
    for coder in ('lobpack', 'pcodec'):
        try: b = lobpack.write(t, layout='itch', coder=coder)
        except ImportError: continue
        assert b'ORCK' in obf6.sections(b)
        for th in ('1', '2'):
            monkeypatch.setenv('LOBPACK_THREADS', th); back = lobpack.read(b)
            for k in t: assert np.array_equal(back[k], t[k]) and back[k].dtype == t[k].dtype

def test_level_writer_prefix_choice_matches_both_ways():
    # the writer settles each group's kind from a 10% prefix; where it is clear-cut, the file must equal the one the
    # old rule (every block encoded both ways, the slot kinds kept if more than 3% smaller) would have written
    from lobpack import obf6
    rng = np.random.default_rng(7); M = 30000; T = np.cumsum(rng.integers(1, 150_000_000, M)).astype(np.int64) + 10**18
    ex = T // 1000 - 5; nb = np.ones(M, np.int64); na = np.ones(M, np.int64)
    bid = 10_000 - rng.integers(0, 3, M); ask = bid + 1 + rng.integers(0, 3, M); P = np.column_stack([bid, ask]).ravel()
    sz = np.array([100, 250, 400]); q = sz[rng.integers(0, 2, 2 * M)]      # sizes that flip back and forth: the 'size before' kind wins
    a = (T, ex, nb, na, P, q); auto = obf6.write(*a); both = []
    c = (T - T[0]) // (BLOCK_SECONDS * 10**9); cut = np.r_[0, np.flatnonzero(np.diff(c)) + 1, M]; J = np.r_[0, np.cumsum(nb + na)]
    assert len(cut) > 3 and min(np.diff(cut)) >= 2000
    for i in range(len(cut) - 1):
        m = slice(cut[i], cut[i + 1]); j = slice(J[cut[i]], J[cut[i + 1]]); x = obf6.encode_block(T[m], ex[m], nb[m], na[m], P[j], q[j])[0]
        y = obf6.encode_block(T[m], ex[m], nb[m], na[m], P[j], q[j], slot='undo')[0]; both.append(y if len(y) < 0.97 * len(x) else x)
    assert b''.join(both) in auto      # the very same blocks, in order
    r = obf6.read(auto); assert np.array_equal(r['price'], P) and np.array_equal(r['size'], q)

def test_description_cache_hands_out_copies():
    # the parsed file description is cached; changing what meta() returns must not change later reads
    from lobpack import frames
    n = 50; c = dict(ts_recv=np.arange(n, dtype=np.int64) * 1000 + 10**18, ts_exch=np.arange(n, dtype=np.int64) * 1000 + 10**18 - 5000,
                     msg=np.arange(n, dtype=np.int64), side=np.where(np.arange(n) % 2 == 0, 1, -1).astype(np.int8),
                     price=10_000 + (np.arange(n) % 2) * np.where(np.arange(n) % 2 == 0, -1, 1), size=np.arange(1, n + 1, dtype=np.int64))
    b = frames.write(c); m = frames.meta(b); m['dtypes']['price'] = 'float32'; m['order'].reverse()
    r = frames.read(b); assert list(r) == list(c) and all(np.array_equal(r[k], c[k]) for k in c) and r['price'].dtype == np.asarray(c['price']).dtype


def test_reader_refuses_blocks_with_unknown_flag_bits():
    """a block kind added later (an unknown header flag bit) must be refused, never misread as an old kind"""
    T = np.array([1_000_000_000, 1_000_050_000], np.int64); ex = T // 1000 - 5
    buf = bytearray(obf6.write(T, ex, np.array([1, 1]), np.array([1, 1]), np.array([100, 99, 101, 102]), np.array([5, 6, 7, 8])))
    assert len(obf6.read(bytes(buf))['price']) == 4
    e, o, _ = obf6._index(bytes(buf))
    flags_at = o + BLOCK_FLAGS_AT
    for bit in RESERVED_FLAG_BITS:
        bad = bytearray(buf); f = struct.unpack_from('<I', bad, flags_at)[0] | (1 << bit); struct.pack_into('<I', bad, flags_at, f)
        with pytest.raises(ValueError):
            obf6.read(bytes(bad), verify=False)


def _info(capsys, path):
    from lobpack.__main__ import main
    main(['info', str(path)]); return capsys.readouterr().out

def test_info_describes_dataframe_files(tmp_path, capsys):
    """`lobpack info` on files from lobpack.write (it used to look for a recording's META section and crash on all of them)"""
    import pandas as pd
    msg = np.repeat(np.arange(200), 3); t0 = 1_700_000_000_000_000_000
    lv = pd.DataFrame(dict(ts_recv=t0 + msg * 10**6, ts_exch=t0 + msg * 10**6 - 5000, msg=msg, side=np.tile(np.array([1, -1, -1], np.int8), 200),
                           price=np.tile([100.25, 100.5, 100.75], 200), size=np.arange(600) % 7 + 0.5, seq=np.arange(600)))
    p = tmp_path / 'levels.lobpack'; b = lobpack.write(lv, p); out = _info(capsys, p)
    assert 'layout levels, 600 rows, 7 columns' in out and '%s bytes' % format(len(b), ',') in out
    assert re.search(r'price\s+float64\s+codec, 2 decimals', out) and re.search(r'seq\s+int64\s+by itself', out)
    assert 'price-level blocks: 1 ' in out and '200 messages, 600 rows' in out and 'MTZ1 file description' in out and '0.25.0 or later' in out
    p = tmp_path / 'columns.lobpack'; lobpack.write(dict(a=np.arange(50), b=np.linspace(0, 1, 50)), p); out = _info(capsys, p)
    assert 'layout columns, 50 rows, 2 columns' in out and 'COLS columns stored by themselves' in out and 'blocks' not in out
    e = np.load(os.path.join(HERE, 'itch_A_3000.npy')); t = {k: e[k] for k in e.dtype.names}
    p = tmp_path / 'itch.lobpack'; lobpack.write(t, p, coder='lobpack'); out = _info(capsys, p)
    assert 'layout itch, 3,000 rows, 7 columns' in out and 'per-order codec version 1' in out and 'ORDC per-order codec' in out
    out = _info(capsys, os.path.join(HERE, 'golden', 'levels_0.23.obf'))
    assert 'layout levels, 1,200 rows' in out and '0.23.0 or 0.24.x' in out and 'META file description' in out

def test_info_describes_recordings(tmp_path, capsys):
    p = tmp_path / 'cb.lobpack'; p.write_bytes(lobpack.pack(rd('coinbase_320.jsonl'))); out = _info(capsys, p)
    assert 'venue coinbase, symbol BTC-USD' in out and 'price-level updates' in out and 'ORD1' in out and 'blocks with price references' in out
    out = _info(capsys, os.path.join(HERE, 'kraken_a2.obf6')); assert 'written before 0.22.0' in out and 'KL32' in out
    (tmp_path / 'x.txt').write_bytes(b'not a lobpack file at all')
    try: _info(capsys, tmp_path / 'x.txt'); assert False
    except SystemExit as e: assert 'not a lobpack file' in str(e)

def test_info_checks_block_checksums(tmp_path, capsys):
    """a damaged block must give an error, not a description with wrong counts or times (the block headers are read directly)"""
    t = np.arange(40) * 30 * 10**9      # twenty minutes, so the damaged first block is not the last one, which info decodes
    buf = bytearray(lobpack.write(dict(ts_recv=t, ts_exch=t, msg=np.arange(40),
                                       side=np.ones(40, np.int8), price=np.arange(100, 140), size=np.arange(1, 41))))
    _, first_block, _ = obf6._index(bytes(buf))
    buf[first_block + BLOCK_DATA_AT] ^= 1
    p = tmp_path / 'damaged.lobpack'; p.write_bytes(bytes(buf))
    try: _info(capsys, p); assert False
    except SystemExit as e: assert 'block 0 fails its checksum' in str(e)


def _orders_at_fresh_prices(M, seed=3, gap=200_000_000):
    """one-row messages where orders are placed at scattered prices and later cancelled: price references pay, sizes never repeat"""
    rng = np.random.default_rng(seed); T = (10**18 + np.cumsum(rng.integers(1, gap, M))).astype(np.int64); live = []; P = []; q = []
    for _ in range(M):
        if live and (rng.random() < 0.5 or len(live) > 400): P.append(live.pop(rng.integers(len(live)))); q.append(0)
        else:
            p = int(rng.integers(10**5, 10**5 + 20000))
            while p in live: p = int(rng.integers(10**5, 10**5 + 20000))
            live.append(p); P.append(p); q.append(int(rng.integers(1, 10**6)))
    return T, T // 1000 - 7, np.ones(M, np.int64), np.zeros(M, np.int64), np.array(P), np.array(q)

def _flags(b):
    """the header flags of every block"""
    e, o, _ = obf6._index(b); out = []
    for t, ln, r, h in e: out.append(struct.unpack_from('<I', b, o + BLOCK_FLAGS_AT)[0]); o += ln
    return out

def test_level_writer_chooses_price_references_per_block():
    """refs='auto' keeps price references in a block only if they make it more than 3% smaller, like the 'size before' kind; the
    blocks must be exactly those of the exact rule (every block encoded every way), and refs=False / True still force them"""
    a = _orders_at_fresh_prices(12000); T, ex, nb, na, P, q = a; auto = obf6.write(*a, refs=obf6.REFS_PER_BLOCK)
    c = (T - T[0]) // (BLOCK_SECONDS * 10**9); cut = np.r_[0, np.flatnonzero(np.diff(c)) + 1, len(T)]; J = np.r_[0, np.cumsum(nb + na)]
    assert len(cut) > 2 and min(np.diff(cut)[:-1]) >= obf6.HEAD_MIN_MESSAGES      # the prefix path is taken
    best = []
    for i in range(len(cut) - 1):
        m = slice(cut[i], cut[i + 1]); j = slice(J[cut[i]], J[cut[i + 1]])
        s = {(sl, rf): obf6.encode_block(T[m], ex[m], nb[m], na[m], P[j], q[j], refs=rf, slot=sl)[0] for sl in (False, 'undo') for rf in (False, True)}
        cur = (False, False)
        while True:
            ok = [k for k in (('undo', cur[1]) if not cur[0] else None, (cur[0], True) if not cur[1] else None) if k and len(s[k]) < obf6.FEATURE_GAIN * len(s[cur])]
            if not ok: break
            cur = min(ok, key=lambda k: len(s[k]))
        best.append(s[cur])
    assert b''.join(best) in auto and all(f >> REFS_FLAG_BIT & 1 for f in _flags(auto))
    assert not any(f >> REFS_FLAG_BIT & 1 for f in _flags(obf6.write(*a, refs=False))) and all(f >> REFS_FLAG_BIT & 1 for f in _flags(obf6.write(*a, refs=True)))
    r = obf6.read(auto, flat=False); assert np.array_equal(r['price'], P) and np.array_equal(r['size'], q) and np.array_equal(r['recv_ns'], T)
    one = _orders_at_fresh_prices(1500, gap=4 * 10**8)            # a single short block: no prefix, every way encoded in full
    b = obf6.write(*one, refs=obf6.REFS_PER_BLOCK); assert _flags(b)[0] >> REFS_FLAG_BIT & 1 and np.array_equal(obf6.read(b)['price'], one[4])

def test_price_references_stay_off_unless_asked_for():
    """per-block price references cost reads 26-35% on the hours they change, so they are opt-in: by default obf6.write and
    lobpack.write never use them, even where they would pay; any other string than 'auto' is refused"""
    T, ex, nb, na, P, q = a = _orders_at_fresh_prices(6000)
    assert not any(f >> REFS_FLAG_BIT & 1 for f in _flags(obf6.write(*a)))
    t = dict(ts_recv=T, ts_exch=ex * 1000, msg=np.arange(len(T)), side=np.ones(len(T), np.int8), price=P / 100, size=q)
    assert not any(f >> REFS_FLAG_BIT & 1 for f in _flags(lobpack.write(t)))
    assert any(f >> REFS_FLAG_BIT & 1 for f in _flags(obf6.write(*a, refs='auto')))
    with pytest.raises(ValueError): obf6.write(*a, refs='always')
_PATH_PROBE = r'''
import hashlib, os, sys, numpy as np, lobpack
from lobpack import obf6
H = os.path.join(os.path.dirname(lobpack.__file__), 'tests'); out = hashlib.sha256()
def put(b): out.update(b if isinstance(b, bytes) else b''.join(k.encode() + np.ascontiguousarray(v).tobytes() for k, v in sorted(b.items()) if isinstance(v, np.ndarray)))
for f in ('bybit_400', 'coinbase_320', 'kraken_a'):
    A = lobpack.pack(open(os.path.join(H, f + '.jsonl'), 'rb').read()); put(A); put(lobpack.load(A))
rng = np.random.default_rng(3); M = 40000; T = np.cumsum(rng.integers(1, 20_000_000, M)).astype(np.int64) + 10**18; ex = T // 1000 - 7
nb = rng.integers(0, 12, M).astype(np.int64); na = rng.integers(0, 12, M).astype(np.int64); P = []
for b, a in zip(nb, na):      # bids strictly best-first, then asks strictly best-first
    m = 50_000 + int(rng.integers(-40, 40)); P += list(m - np.cumsum(rng.integers(1, 4, b))) + list(m + np.cumsum(rng.integers(1, 4, a)))
P = np.array(P, np.int64); q = np.where(rng.random(len(P)) < 0.2, 0, rng.integers(1, 10**6, len(P)) * rng.choice([1, 1000, 10**5], len(P)))
for opt in ({}, dict(refs=True), dict(slot=True), dict(digits=3)):
    b = obf6.write(T, ex, nb, na, P, q, chunk_s=60, **opt); put(b); put(obf6.read(b)); put(obf6.read(b, threads=2)); put(obf6.read(b, flat=False))
e = np.load(os.path.join(H, 'itch_A_3000.npy')); b = lobpack.write({k: e[k] for k in e.dtype.names}, coder='lobpack'); put(b); put(lobpack.read(b))
f = lobpack.cpu_features(); print(f['build'], f['avx2_code'], out.hexdigest())
'''

def test_baseline_and_x86_64_v3_builds_write_the_same_bytes():
    """on x86-64 the C core comes twice, baseline and x86-64-v3 (AVX2, BMI2), and the processor picks one at import: both must
    write the same bytes and read the same values. Runs each in its own process, as LOBPACK_CPU is read at import."""
    import subprocess, sys
    import pytest
    from lobpack import _cpu
    def run(choice):
        env = dict(os.environ, LOBPACK_CPU=choice, PYTHONPATH=os.pathsep.join([os.path.dirname(os.path.dirname(lobpack.__file__)), os.environ.get('PYTHONPATH', '')]))
        r = subprocess.run([sys.executable, '-c', _PATH_PROBE], env=env, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        return r.stdout.split()
    base = run('baseline'); assert base[0] in ('baseline', 'native')
    if base[0] == 'baseline': assert base[1] == 'False', 'the baseline build has the AVX2 paths compiled in'
    f = lobpack.cpu_features(); assert f['build'] in ('baseline', 'x86-64-v3', 'native')
    if f['build'] == 'native' or not _cpu.supports_v3() or _cpu._find(_cpu.HERE, '_libobf6_x86v3') is None:
        pytest.skip('no x86-64-v3 build here, or the processor cannot run it')
    if os.environ.get('LOBPACK_CPU', 'auto') in ('', 'auto'): assert f['build'] == 'x86-64-v3' and f['avx2_code']   # auto picks the faster copy
    v3 = run('x86-64-v3'); assert v3[0] == 'x86-64-v3' and base[0] == 'baseline'
    assert v3[1] == 'True' and v3[2] == base[2], 'the baseline and x86-64-v3 builds wrote different bytes'

def test_ordc_without_pdep_writes_the_same_bytes():
    """the per-order codec's BMI2 build turns pdep off on AMD Zen 1 and 2 (slow there); the answer must not change"""
    from lobpack.experimental import ordc
    e = np.load(os.path.join(HERE, 'itch_A_3000.npy')); t = {k: e[k] for k in e.dtype.names}
    on = lobpack.cpu_features()['ordc_pdep']; a = lobpack.write(t, coder='lobpack')
    try:
        ordc.L.ordc_use_pdep(0); assert not lobpack.cpu_features()['ordc_pdep']
        b = lobpack.write(t, coder='lobpack'); back = lobpack.read(b)
    finally: ordc.L.ordc_use_pdep(int(on))
    assert a == b and all(np.array_equal(back[k], t[k]) for k in t)
