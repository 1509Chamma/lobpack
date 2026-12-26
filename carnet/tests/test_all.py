"""python -m pytest --pyargs carnet.tests   (or: python -m carnet.tests.test_all)"""
import os, re, struct, numpy as np
import pytest
import carnet
from carnet import level_blocks
HERE = os.path.dirname(os.path.abspath(__file__))
BLOCK_FLAGS_AT = 4 + 6 * 8 + 4      # a price-level block's header (docs/SPEC.md): magic, six i64 fields, the stream count, then the u32 flags
RESERVED_FLAG_BITS = (17, 20, 31)  # one bit of each reserved range a reader must refuse
BLOCK_DATA_AT = BLOCK_FLAGS_AT + 4 + 2  # a byte inside the first stream entry, just after the flags (docs/SPEC.md section 3)
REFS_FLAG_BIT = 16                 # set in a block that uses price references (docs/SPEC.md section 7)
BLOCK_SECONDS = 600                # level_blocks.write's default block length
def rd(n): return open(os.path.join(HERE, n), 'rb').read()

def test_arrays():
    for f, e in (('tiny_plain', 'tiny_expected'), ('tiny_refs', 'tiny_expected'), ('synth_slot_step', 'synth_slot_step_expected')):
        g = level_blocks.read(rd(f + '.obf6'), flat=False); x = np.load(os.path.join(HERE, e + '.npz'))
        for k in ('recv_ns', 'exch_us', 'n_bids', 'n_asks', 'price', 'size'): assert (g[k] == x[k]).all(), (f, k)

def test_feed_order_and_heartbeats():
    b = rd('synth_feed.obf6'); x = np.load(os.path.join(HERE, 'synth_feed_expected.npz')); g = level_blocks.read(b, feed_order=True); m = level_blocks.read(b, flat=False); hb = level_blocks.read_heartbeats(b)
    assert (g['price'] == x['price']).all() and (g['size'] == x['size']).all() and (g['side'] == x['is_bid']).all()
    assert (m['recv_ns'] == x['recv_ns']).all() and ((m['n_bids'] + m['n_asks']) == x['changes']).all() and all((hb[k] == x['hb_' + k]).all() for k in hb)

def test_files_from_before_the_interface_still_unpack():
    assert carnet.unpack(rd('synth_bybit.obf6')) == rd('synth_bybit.jsonl')
    assert carnet.unpack(rd('synth_coinbase.obf6')) == rd('synth_coinbase.jsonl')
    for v in ('a', 'b', 'a2', 'b2'): assert carnet.unpack(rd('synth_kraken_%s.obf6' % v)) == rd('synth_kraken_%s.jsonl' % v[0])

def test_every_venue_round_trip_and_load():
    for name, src in (('bybit', 'synth_bybit.jsonl'), ('coinbase', 'synth_coinbase.jsonl'), ('kraken', 'synth_kraken_a.jsonl')):
        t = rd(src); A = carnet.pack(t); m = carnet.meta(A)
        assert m['venue'] == name and carnet.unpack(A) == t
        d = carnet.load(A); assert d['venue'] == name and len(d['recv_ns']) > 0
    a = rd('synth_kraken_a.jsonl'); b = rd('synth_kraken_b.jsonl'); A = carnet.pack(a); B = carnet.pack(b, after=A)
    assert carnet.unpack(B) == b and carnet.meta(B)['checksums_stored'] < carnet.meta(carnet.pack(b))['checksums_stored']

class Csv(carnet.LevelFeed):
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
        return carnet.LevelMessage(int(m.group(1)), int(m.group(2)), rows)
    def render(self, it):
        return b'TOY,%d,%d,%s\n' % (it.recv_ns, it.exch_ns, b';'.join(b'%s:%d:%d' % (b'B' if b else b'S', p, q) for b, p, q in it.rows))

def test_a_new_venue_needs_only_the_four_methods():
    if 'toy-csv' not in carnet.REGISTRY: carnet.register(Csv)
    t = b''.join(b'TOY,%d,%d,B:%d:%d;S:%d:%d\n' % (1000 + 10 * i, 990 + 10 * i, 100 - i % 3, i + 1, 101 + i % 2, 0 if i % 5 == 0 else 7) for i in range(300)) + b'a line of another shape\n'
    A = carnet.pack(t); assert carnet.unpack(A) == t and carnet.meta(A)['venue'] == 'toy-csv' and carnet.meta(A)['text_lines'] == 1
    d = carnet.load(A); assert len(d['recv_ns']) == 300 and d['price'][0] == 100

def test_damage():
    for f in ('synth_kraken_b2.obf6', 'synth_coinbase.obf6'):
        b = bytearray(rd(f)); b[len(b) // 2] ^= 1
        try: carnet.unpack(bytes(b)); assert False
        except ValueError: pass

if __name__ == '__main__':
    for t in [v for k, v in list(globals().items()) if k.startswith('test_')]: t(); print('ok', t.__name__)


def test_frames_roundtrip():
    """DataFrame layer: levels layout, generic columns, extra columns and the fallback all come back exactly"""
    import numpy as np, pandas as pd, carnet
    rng = np.random.default_rng(1); n = 500; msg = np.repeat(np.arange(100), 5)
    df = pd.DataFrame(dict(ts_recv=1_700_000_000_000_000_000 + msg * 1000, ts_exch=1_700_000_000_000_000_000 + msg * 1000 - 7000, msg=msg,
                           side=np.tile(np.array([1, 1, -1, -1, -1], np.int8), 100), price=np.round(100 + np.tile([0.0, -0.01, 0.02, 0.03, 0.05], 100), 2),
                           size=np.round(rng.uniform(0, 5, n), 4), note=rng.integers(0, 9, n)))
    b = carnet.write(df); assert carnet.read_pandas(b).equals(df)
    g = pd.DataFrame(dict(x=rng.normal(size=50), y=np.arange(50, dtype=np.uint8), z=np.tile([True, False], 25)))
    assert carnet.read_pandas(carnet.write(g)).equals(g)
    try:
        import polars as pl
        assert carnet.read_polars(carnet.write(pl.from_pandas(df))).equals(pl.from_pandas(df))
    except ImportError:
        pass


def test_scan_polars_matches_polars():
    """a lazy query over a file gives what the same query gives over the table itself: column choice, filters and row limits"""
    import os, tempfile, numpy as np, pytest, carnet
    pl = pytest.importorskip('polars', minversion='1.25'); c = pl.col
    rng = np.random.default_rng(3); n = 1000; msg = np.repeat(np.arange(200), 5); t = 1_700_000_000_000_000_000 + msg * 10_000_000_000
    levels = dict(ts_recv=t, ts_exch=t - 7000, msg=msg, side=np.tile(np.array([1, 1, -1, -1, -1], np.int8), 200),
                  price=np.round(100 + np.tile([0.0, -0.01, 0.02, 0.03, 0.05], 200), 2), size=np.round(rng.uniform(0, 5, n), 4), note=rng.integers(0, 9, n))
    other = dict(price=rng.normal(size=n), size=rng.integers(0, 9, n), note=np.arange(n), side=np.tile([1, -1], n // 2))
    queries = [lambda q: q, lambda q: q.select('size', 'price'), lambda q: q.select('note'), lambda q: q.filter(c('side') == 1).select('price'),
               lambda q: q.head(5), lambda q: q.head(0), lambda q: q.head(2 * n), lambda q: q.head(100).select('price'), lambda q: q.slice(300, 10), lambda q: q.tail(3),
               lambda q: q.filter(c('side') == 1).head(7), lambda q: q.head(100).filter(c('side') == 1), lambda q: q.head(10).select(c('note').sum()),
               lambda q: q.filter(c('note') < 0), lambda q: q.group_by('side').agg(c('note').sum()).sort('side')]
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, 'a.carnet')
        for table in (levels, other):
            df = pl.DataFrame(table); carnet.write(df, path)
            for i, query in enumerate(queries):
                got = query(carnet.scan_polars(path)).collect(); want = query(df.lazy()).collect()
                assert got.equals(want) and got.schema == want.schema, 'query %d' % i


def test_itch_layout_experimental():
    """the experimental per-order codec: 3,000 synthetic ITCH-style events (tests/make_samples.py) round-trip exactly, and damage is caught"""
    import os, numpy as np, carnet
    e = np.load(os.path.join(os.path.dirname(__file__), 'synth_itch.npy'))
    t = {k: e[k] for k in e.dtype.names}
    b = carnet.write(t); back = carnet.read(b)
    assert all(np.array_equal(back[k], t[k]) and back[k].dtype == t[k].dtype for k in t)
    bad = bytearray(b); bad[len(b) // 2] ^= 0x40
    try:
        carnet.read(bytes(bad)); assert False, 'damage not detected'
    except ValueError:
        pass


def _values_hash(d):
    import hashlib
    return hashlib.sha256(b''.join(k.encode() + str(np.asarray(v).dtype).encode() + np.ascontiguousarray(v).tobytes() for k, v in d.items())).hexdigest()

def test_golden_files_still_read(monkeypatch):
    """the compatibility promise: files written by 0.23.0 in stable layouts read back to the same content in every later version;
    files marked "grid": "test" were written on the small page and checkpoint grid of _small_grid and are read with it"""
    import json, hashlib
    G = os.path.join(os.path.dirname(__file__), 'golden'); man = json.load(open(os.path.join(G, 'MANIFEST.json')))
    for name, m in man['files'].items():
        b = open(os.path.join(G, name), 'rb').read()
        if m['kind'] == 'recording':
            out = carnet.unpack(b); out = out.encode() if isinstance(out, str) else out
            assert hashlib.sha256(out).hexdigest() == m['sha256_of_unpacked'], name
        elif m.get('grid') == 'test':
            __import__('pytest').importorskip('pcodec')
            with monkeypatch.context() as mp:
                _small_grid(mp); assert _values_hash(carnet.read(b)) == m['sha256_of_values'], name
        else:
            assert _values_hash(carnet.read(b)) == m['sha256_of_values'], name


def test_itch_both_coders_read():
    """itch layout: version 1 (own coder) and version 2 (Pcodec, if installed) both round-trip"""
    import os, numpy as np, carnet
    e = np.load(os.path.join(os.path.dirname(__file__), 'synth_itch.npy')); t = {k: e[k] for k in e.dtype.names}
    coders = ['builtin']
    try:
        import pcodec  # noqa: F401
        coders.append('pcodec')
    except ImportError:
        pass
    for c in coders:
        b = carnet.write(t, coder=c); m = carnet.frames.meta(b); assert b'MTZ1' in carnet.level_blocks.sections(b) and b'META' not in carnet.level_blocks.sections(b)
        assert m['coder'] == c and m['version'] == (2 if c == 'pcodec' else 1)
        back = carnet.read(b); assert all(np.array_equal(back[k], t[k]) for k in t)

def test_itch_checkpoint_two_threads(monkeypatch):
    """a replay checkpoint (section ORCK) gives the same table with one or two threads, and old-style reads ignore it"""
    import os
    from carnet.experimental import ordc
    from carnet import level_blocks
    e = np.load(os.path.join(os.path.dirname(carnet.__file__), 'tests', 'synth_itch.npy')); t = {k: e[k] for k in e.dtype.names}
    monkeypatch.setattr(ordc, 'CK_MIN', 1000)
    for coder in ('builtin', 'pcodec'):
        try: b = carnet.write(t, layout='itch', coder=coder)
        except ImportError: continue
        assert b'ORCK' in level_blocks.sections(b)
        for th in ('1', '2'):
            monkeypatch.setenv('CARNET_THREADS', th); back = carnet.read(b)
            for k in t: assert np.array_equal(back[k], t[k]) and back[k].dtype == t[k].dtype

def test_level_writer_prefix_choice_matches_both_ways():
    # the writer settles each group's kind from a 10% prefix; where it is clear-cut, the file must equal the one the
    # old rule (every block encoded both ways, the slot kinds kept if more than 3% smaller) would have written
    from carnet import level_blocks
    rng = np.random.default_rng(7); M = 30000; T = np.cumsum(rng.integers(1, 150_000_000, M)).astype(np.int64) + 10**18
    ex = T // 1000 - 5; nb = np.ones(M, np.int64); na = np.ones(M, np.int64)
    bid = 10_000 - rng.integers(0, 3, M); ask = bid + 1 + rng.integers(0, 3, M); P = np.column_stack([bid, ask]).ravel()
    sz = np.array([100, 250, 400]); q = sz[rng.integers(0, 2, 2 * M)]      # sizes that flip back and forth: the 'size before' kind wins
    a = (T, ex, nb, na, P, q); auto = level_blocks.write(*a); both = []
    c = (T - T[0]) // (BLOCK_SECONDS * 10**9); cut = np.r_[0, np.flatnonzero(np.diff(c)) + 1, M]; J = np.r_[0, np.cumsum(nb + na)]
    assert len(cut) > 3 and min(np.diff(cut)) >= 2000
    for i in range(len(cut) - 1):
        m = slice(cut[i], cut[i + 1]); j = slice(J[cut[i]], J[cut[i + 1]]); x = level_blocks.encode_block(T[m], ex[m], nb[m], na[m], P[j], q[j])[0]
        y = level_blocks.encode_block(T[m], ex[m], nb[m], na[m], P[j], q[j], slot='undo')[0]; both.append(y if len(y) < 0.97 * len(x) else x)
    assert b''.join(both) in auto      # the very same blocks, in order
    r = level_blocks.read(auto); assert np.array_equal(r['price'], P) and np.array_equal(r['size'], q)

def test_description_cache_hands_out_copies():
    # the parsed file description is cached; changing what meta() returns must not change later reads
    from carnet import frames
    n = 50; c = dict(ts_recv=np.arange(n, dtype=np.int64) * 1000 + 10**18, ts_exch=np.arange(n, dtype=np.int64) * 1000 + 10**18 - 5000,
                     msg=np.arange(n, dtype=np.int64), side=np.where(np.arange(n) % 2 == 0, 1, -1).astype(np.int8),
                     price=10_000 + (np.arange(n) % 2) * np.where(np.arange(n) % 2 == 0, -1, 1), size=np.arange(1, n + 1, dtype=np.int64))
    b = frames.write(c); m = frames.meta(b); m['dtypes']['price'] = 'float32'; m['order'].reverse()
    r = frames.read(b); assert list(r) == list(c) and all(np.array_equal(r[k], c[k]) for k in c) and r['price'].dtype == np.asarray(c['price']).dtype


def test_reader_refuses_blocks_with_unknown_flag_bits():
    """a block kind added later (an unknown header flag bit) must be refused, never misread as an old kind"""
    T = np.array([1_000_000_000, 1_000_050_000], np.int64); ex = T // 1000 - 5
    buf = bytearray(level_blocks.write(T, ex, np.array([1, 1]), np.array([1, 1]), np.array([100, 99, 101, 102]), np.array([5, 6, 7, 8])))
    assert len(level_blocks.read(bytes(buf))['price']) == 4
    e, o, _ = level_blocks._index(bytes(buf))
    flags_at = o + BLOCK_FLAGS_AT
    for bit in RESERVED_FLAG_BITS:
        bad = bytearray(buf); f = struct.unpack_from('<I', bad, flags_at)[0] | (1 << bit); struct.pack_into('<I', bad, flags_at, f)
        with pytest.raises(ValueError):
            level_blocks.read(bytes(bad), verify=False)


def test_reader_refuses_a_block_whose_time_shifts_are_too_large():
    """sg and sl (the two low bytes of the header flags) are at most 20: a damaged header must be refused before anything is shifted by them"""
    T = np.array([1_000_000_000, 1_000_050_000], np.int64); buf = level_blocks.write(T, T // 1000 - 5, np.array([1, 1]), np.array([1, 1]), np.array([100, 101, 99, 102]), np.array([5, 6, 7, 8]))
    flags_at = level_blocks._index(buf)[1] + BLOCK_FLAGS_AT
    for byte in (0, 1):
        for shift in (21, 64, 255):
            bad = bytearray(buf); bad[flags_at + byte] = shift
            with pytest.raises(ValueError): level_blocks.read(bytes(bad), verify=False)


def _info(capsys, path):
    from carnet.__main__ import main
    main(['info', str(path)]); return capsys.readouterr().out

def test_info_describes_dataframe_files(tmp_path, capsys):
    """`carnet info` on files from carnet.write (it used to look for a recording's META section and crash on all of them)"""
    import pandas as pd
    msg = np.repeat(np.arange(200), 3); t0 = 1_700_000_000_000_000_000
    lv = pd.DataFrame(dict(ts_recv=t0 + msg * 10**6, ts_exch=t0 + msg * 10**6 - 5000, msg=msg, side=np.tile(np.array([1, -1, -1], np.int8), 200),
                           price=np.tile([100.25, 100.5, 100.75], 200), size=np.arange(600) % 7 + 0.5, seq=np.arange(600)))
    p = tmp_path / 'levels.carnet'; b = carnet.write(lv, p); out = _info(capsys, p)
    assert 'layout levels, 600 rows, 7 columns' in out and '%s bytes' % format(len(b), ',') in out
    assert re.search(r'price\s+float64\s+codec, 2 decimals', out) and re.search(r'seq\s+int64\s+by itself', out)
    assert 'price-level blocks: 1 ' in out and '200 messages, 600 rows' in out and 'MTZ1 file description' in out and '0.25.0 or later' in out
    p = tmp_path / 'columns.carnet'; carnet.write(dict(a=np.arange(50), b=np.linspace(0, 1, 50)), p); out = _info(capsys, p)
    assert 'layout columns, 50 rows, 2 columns' in out and 'COLS columns stored by themselves' in out and 'blocks' not in out
    e = np.load(os.path.join(HERE, 'synth_itch.npy')); t = {k: e[k] for k in e.dtype.names}
    p = tmp_path / 'itch.carnet'; carnet.write(t, p, coder='builtin'); out = _info(capsys, p)
    assert 'layout itch, 3,000 rows, 7 columns' in out and 'per-order codec version 1' in out and 'ORDC per-order codec' in out
    out = _info(capsys, os.path.join(HERE, 'golden', 'levels_0.23.obf'))
    assert 'layout levels, 1,200 rows' in out and '0.23.0 or 0.24.x' in out and 'META file description' in out

def test_info_describes_recordings(tmp_path, capsys):
    p = tmp_path / 'cb.carnet'; p.write_bytes(carnet.pack(rd('synth_coinbase.jsonl'))); out = _info(capsys, p)
    assert 'venue coinbase, symbol BTC-USD' in out and 'price-level updates' in out and 'ORD1' in out and 'blocks with price references' in out
    out = _info(capsys, os.path.join(HERE, 'synth_kraken_a2.obf6')); assert 'written before 0.22.0' in out and 'KL32' in out
    (tmp_path / 'x.txt').write_bytes(b'not a carnet file at all')
    try: _info(capsys, tmp_path / 'x.txt'); assert False
    except SystemExit as e: assert 'not a carnet file' in str(e)

def test_info_checks_block_checksums(tmp_path, capsys):
    """a damaged block must give an error, not a description with wrong counts or times (the block headers are read directly)"""
    t = np.arange(40) * 30 * 10**9      # twenty minutes, so the damaged first block is not the last one, which info decodes
    buf = bytearray(carnet.write(dict(ts_recv=t, ts_exch=t, msg=np.arange(40),
                                       side=np.ones(40, np.int8), price=np.arange(100, 140), size=np.arange(1, 41))))
    _, first_block, _ = level_blocks._index(bytes(buf))
    buf[first_block + BLOCK_DATA_AT] ^= 1
    p = tmp_path / 'damaged.carnet'; p.write_bytes(bytes(buf))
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
    e, o, _ = level_blocks._index(b); out = []
    for t, ln, r, h in e: out.append(struct.unpack_from('<I', b, o + BLOCK_FLAGS_AT)[0]); o += ln
    return out

def test_level_writer_chooses_price_references_per_block():
    """refs='auto' keeps price references in a block only if they make it more than 3% smaller, like the 'size before' kind; the
    blocks must be exactly those of the exact rule (every block encoded every way), and refs=False / True still force them"""
    a = _orders_at_fresh_prices(12000); T, ex, nb, na, P, q = a; auto = level_blocks.write(*a, refs=level_blocks.REFS_PER_BLOCK)
    c = (T - T[0]) // (BLOCK_SECONDS * 10**9); cut = np.r_[0, np.flatnonzero(np.diff(c)) + 1, len(T)]; J = np.r_[0, np.cumsum(nb + na)]
    assert len(cut) > 2 and min(np.diff(cut)[:-1]) >= level_blocks.HEAD_MIN_MESSAGES      # the prefix path is taken
    best = []
    for i in range(len(cut) - 1):
        m = slice(cut[i], cut[i + 1]); j = slice(J[cut[i]], J[cut[i + 1]])
        s = {(sl, rf): level_blocks.encode_block(T[m], ex[m], nb[m], na[m], P[j], q[j], refs=rf, slot=sl)[0] for sl in (False, 'undo') for rf in (False, True)}
        cur = (False, False)
        while True:
            ok = [k for k in (('undo', cur[1]) if not cur[0] else None, (cur[0], True) if not cur[1] else None) if k and len(s[k]) < level_blocks.FEATURE_GAIN * len(s[cur])]
            if not ok: break
            cur = min(ok, key=lambda k: len(s[k]))
        best.append(s[cur])
    assert b''.join(best) in auto and all(f >> REFS_FLAG_BIT & 1 for f in _flags(auto))
    assert not any(f >> REFS_FLAG_BIT & 1 for f in _flags(level_blocks.write(*a, refs=False))) and all(f >> REFS_FLAG_BIT & 1 for f in _flags(level_blocks.write(*a, refs=True)))
    r = level_blocks.read(auto, flat=False); assert np.array_equal(r['price'], P) and np.array_equal(r['size'], q) and np.array_equal(r['recv_ns'], T)
    one = _orders_at_fresh_prices(1500, gap=4 * 10**8)            # a single short block: no prefix, every way encoded in full
    b = level_blocks.write(*one, refs=level_blocks.REFS_PER_BLOCK); assert _flags(b)[0] >> REFS_FLAG_BIT & 1 and np.array_equal(level_blocks.read(b)['price'], one[4])

def test_price_references_stay_off_unless_asked_for():
    """per-block price references cost reads 26-35% on the hours they change, so they are opt-in: by default level_blocks.write and
    carnet.write never use them, even where they would pay; any other string than 'auto' is refused"""
    T, ex, nb, na, P, q = a = _orders_at_fresh_prices(6000)
    assert not any(f >> REFS_FLAG_BIT & 1 for f in _flags(level_blocks.write(*a)))
    t = dict(ts_recv=T, ts_exch=ex * 1000, msg=np.arange(len(T)), side=np.ones(len(T), np.int8), price=P / 100, size=q)
    assert not any(f >> REFS_FLAG_BIT & 1 for f in _flags(carnet.write(t)))
    assert any(f >> REFS_FLAG_BIT & 1 for f in _flags(level_blocks.write(*a, refs='auto')))
    with pytest.raises(ValueError): level_blocks.write(*a, refs='always')
_PATH_PROBE = r'''
import hashlib, os, sys, numpy as np, carnet
from carnet import level_blocks
H = os.path.join(os.path.dirname(carnet.__file__), 'tests'); out = hashlib.sha256()
def put(b): out.update(b if isinstance(b, bytes) else b''.join(k.encode() + np.ascontiguousarray(v).tobytes() for k, v in sorted(b.items()) if isinstance(v, np.ndarray)))
for f in ('synth_bybit', 'synth_coinbase', 'synth_kraken_a'):
    A = carnet.pack(open(os.path.join(H, f + '.jsonl'), 'rb').read()); put(A); put(carnet.load(A))
rng = np.random.default_rng(3); M = 40000; T = np.cumsum(rng.integers(1, 20_000_000, M)).astype(np.int64) + 10**18; ex = T // 1000 - 7
nb = rng.integers(0, 12, M).astype(np.int64); na = rng.integers(0, 12, M).astype(np.int64); P = []
for b, a in zip(nb, na):      # bids strictly best-first, then asks strictly best-first
    m = 50_000 + int(rng.integers(-40, 40)); P += list(m - np.cumsum(rng.integers(1, 4, b))) + list(m + np.cumsum(rng.integers(1, 4, a)))
P = np.array(P, np.int64); q = np.where(rng.random(len(P)) < 0.2, 0, rng.integers(1, 10**6, len(P)) * rng.choice([1, 1000, 10**5], len(P)))
for opt in ({}, dict(refs=True), dict(slot=True), dict(digits=3)):
    b = level_blocks.write(T, ex, nb, na, P, q, chunk_s=60, **opt); put(b); put(level_blocks.read(b)); put(level_blocks.read(b, threads=2)); put(level_blocks.read(b, flat=False))
e = np.load(os.path.join(H, 'synth_itch.npy')); b = carnet.write({k: e[k] for k in e.dtype.names}, coder='builtin'); put(b); put(carnet.read(b))
f = carnet.cpu_features(); print(f['build'], f['avx2_code'], out.hexdigest())
'''

def test_baseline_and_x86_64_v3_builds_write_the_same_bytes():
    """on x86-64 the C core comes twice, baseline and x86-64-v3 (AVX2, BMI2), and the processor picks one at import: both must
    write the same bytes and read the same values. Runs each in its own process, as CARNET_CPU is read at import."""
    import subprocess, sys
    import pytest
    from carnet import _cpu
    def run(choice):
        env = dict(os.environ, CARNET_CPU=choice, PYTHONPATH=os.pathsep.join([os.path.dirname(os.path.dirname(carnet.__file__)), os.environ.get('PYTHONPATH', '')]))
        r = subprocess.run([sys.executable, '-c', _PATH_PROBE], env=env, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        return r.stdout.split()
    base = run('baseline'); assert base[0] in ('baseline', 'native')
    if base[0] == 'baseline': assert base[1] == 'False', 'the baseline build has the AVX2 paths compiled in'
    f = carnet.cpu_features(); assert f['build'] in ('baseline', 'x86-64-v3', 'native')
    if f['build'] == 'native' or not _cpu.supports_v3() or _cpu._find(_cpu.HERE, '_liblevel_blocks_x86v3') is None:
        pytest.skip('no x86-64-v3 build here, or the processor cannot run it')
    if os.environ.get('CARNET_CPU', 'auto') in ('', 'auto'): assert f['build'] == 'x86-64-v3' and f['avx2_code']   # auto picks the faster copy
    v3 = run('x86-64-v3'); assert v3[0] == 'x86-64-v3' and base[0] == 'baseline'
    assert v3[1] == 'True' and v3[2] == base[2], 'the baseline and x86-64-v3 builds wrote different bytes'

def test_ordc_without_pdep_writes_the_same_bytes():
    """the per-order codec's BMI2 build turns pdep off on AMD Zen 1 and 2 (slow there); the answer must not change"""
    from carnet.experimental import ordc
    e = np.load(os.path.join(HERE, 'synth_itch.npy')); t = {k: e[k] for k in e.dtype.names}
    on = carnet.cpu_features()['ordc_pdep']; a = carnet.write(t, coder='builtin')
    try:
        ordc.L.ordc_use_pdep(0); assert not carnet.cpu_features()['ordc_pdep']
        b = carnet.write(t, coder='builtin'); back = carnet.read(b)
    finally: ordc.L.ordc_use_pdep(int(on))
    assert a == b and all(np.array_equal(back[k], t[k]) for k in t)
# ---- random access for the per-order layout (write(index=True), read(start=, end=, rows=))
def _itch_small():
    e = np.load(os.path.join(HERE, 'synth_itch.npy')); return {k: np.ascontiguousarray(e[k]) for k in e.dtype.names}

def _small_grid(monkeypatch):
    """pages of 128 events in chunks of 512 and checkpoints every 256 or 512 events, so 3,000 events cross every kind of boundary"""
    from carnet.experimental import ordc_seek as S
    monkeypatch.setattr(S, 'PAGE_EVENTS', 128); monkeypatch.setattr(S, 'CHUNK_EVENTS', 512); monkeypatch.setattr(S, 'PAGES_PER_CHUNK', 4)
    monkeypatch.setattr(S, 'CK_GRID', 256); monkeypatch.setattr(S, 'CK_SPACING', ((10, 256), (1_000_000, 512)))
    monkeypatch.setattr(S, 'THREADS_MIN_EVENTS', 1000)
    return S

def _same(r, ref):
    assert list(r) == list(ref)
    for k in ref: assert r[k].dtype == ref[k].dtype and np.array_equal(r[k], ref[k]), k

def test_itch_index_ranges_equal_slices_of_a_whole_read(monkeypatch):
    """every range read (by rows, by time, both, empty, at page, chunk and checkpoint boundaries) equals the slice of a whole read"""
    pytest = __import__('pytest'); pytest.importorskip('pcodec')
    S = _small_grid(monkeypatch); t = _itch_small(); t['extra'] = np.arange(len(t['ts']), dtype=np.int32) * 3
    b = carnet.write(t, index=True); secs = level_blocks.sections(b); n = len(t['ts'])
    assert carnet.frames.meta(b)['version'] == 3 and b'ORSK' in secs and b'ORCK' not in secs
    ck = S.Checkpoints(secs[b'ORSK'], S.Paged(secs[b'ORDC'])); assert ck.spacing == 512 and len(ck) == 5
    for th in ('1', '2'):
        monkeypatch.setenv('CARNET_THREADS', th); _same(carnet.read(b), t)
    rng = np.random.default_rng(90); edges = [0, 1, n - 1, n] + [m + d for m in range(128, n, 128) for d in (-1, 0, 1)]
    ts = t['ts']
    for it in range(400):
        if it % 3 == 0: i, j = sorted(int(x) for x in rng.choice(edges, 2))
        else: i = int(rng.integers(0, n + 1)); j = int(rng.integers(i, n + 1))
        if it % 7 == 0: j = i                                                  # empty
        _same(carnet.read(b, rows=(i, j)), {k: v[i:j] for k, v in t.items()})
        s0 = int(ts[min(i, n - 1)]) + int(rng.integers(-2, 3)); s1 = s0 + int(rng.choice([0, 1, 10**6, 10**9, 10**12]))
        m = (ts >= s0) & (ts < s1)
        _same(carnet.read(b, start=s0, end=s1), {k: v[m] for k, v in t.items()})
        m2 = m.copy(); m2[:i] = False; m2[j:] = False
        _same(carnet.read(b, start=s0, end=s1, rows=(i, j), columns=['price', 'extra']), {k: t[k][m2] for k in ('price', 'extra')})
    _same(carnet.read(b, start=int(ts[-1]) + 1), {k: v[:0] for k, v in t.items()})
    _same(carnet.read(b, end=int(ts[0])), {k: v[:0] for k, v in t.items()})
    _same(carnet.read(b, rows=(None, 10)), {k: v[:10] for k, v in t.items()})

def test_itch_index_default_grid_and_unsorted_times(monkeypatch):
    """the shipped grid on a short table (one page, no checkpoint), and times that go backwards (read whole, then cut)"""
    pytest = __import__('pytest'); pytest.importorskip('pcodec')
    t = _itch_small(); b = carnet.write(t, index=True); assert b'ORSK' not in level_blocks.sections(b)
    _same(carnet.read(b, rows=(5, 2000)), {k: v[5:2000] for k, v in t.items()})
    u = dict(t); u['ts'] = t['ts'].copy(); u['ts'][100] = u['ts'][0] - 1; S = _small_grid(monkeypatch); b = carnet.write(u, index=True)
    s0, s1 = int(u['ts'][50]), int(u['ts'][2500]); m = (u['ts'] >= s0) & (u['ts'] < s1)
    assert S.event_range(S.Paged(level_blocks.sections(b)[b"ORDC"]), s0, s1) is None
    _same(carnet.read(b, start=s0, end=s1), {k: v[m] for k, v in u.items()})

def test_itch_index_time_bounds_and_signs(monkeypatch):
    """time ranges seek in the order of the column's type: bounds outside its range, signed times on either side of 0, and
    times that wrap around 2^64 (sorted gaps, unsorted times) all give what cutting a whole read gives"""
    pytest = __import__('pytest'); pytest.importorskip('pcodec')
    S = _small_grid(monkeypatch); t = _itch_small(); n = len(t['ts'])
    def check(u, bounds):
        b = carnet.write(u, index=True); ts = u['ts'].astype(object)
        for s0, s1 in bounds:
            m = np.array([(s0 is None or x >= s0) and (s1 is None or x < s1) for x in ts], bool)
            _same(carnet.read(b, start=s0, end=s1), {k: v[m] for k, v in u.items()})
        return b
    big = 2**64; t0 = int(t['ts'][0]); mid = int(t['ts'][n // 2])
    check(t, [(-1, None), (None, big), (-big, big), (mid + 0.5, None), (None, mid + 0.5), (big - 1, None)])
    for lo in (-10**14, -(2**63)):      # signed times: all negative, then starting at the most negative int64
        u = dict(t); u['ts'] = (t['ts'].astype(np.int64) - t0 + lo).astype(np.int64)
        b = check(u, [(0, None), (-1, None), (None, 0), (lo, lo + 10**6), (-(2**63) - 5, None), (None, big)])
        assert S.Paged(level_blocks.sections(b)[b'ORDC']).sorted
    u = dict(t); u['ts'] = (t['ts'].astype(np.int64) - t0 - 10**6).astype(np.int64)      # crosses 0: int64 and uint64 orders disagree
    b = check(u, [(0, None), (-500, 500), (None, -1)]); assert not S.Paged(level_blocks.sections(b)[b'ORDC']).sorted
    u = dict(t); u['ts'] = (t['ts'] - np.uint64(t0) + np.uint64(big - 2000)).astype(np.uint64)      # wraps around 2^64: gaps all >= 0
    b = check(u, [(1, None), (0, 2**63), (big - 2000, None)]); assert not S.Paged(level_blocks.sections(b)[b'ORDC']).sorted


def test_the_command_line_packs_to_carnet_and_unpacks_old_endings(tmp_path, capsys):
    """pack-dir writes .carnet and leaves an hour alone that is packed already; unpack-dir also takes .obf6 and skips tables"""
    from carnet.__main__ import main
    raw = tmp_path / 'raw'; packed = tmp_path / 'packed'; back = tmp_path / 'back'; raw.mkdir(); packed.mkdir()
    for name in ('new', 'old'): (raw / f'{name}.jsonl').write_bytes(rd('synth_bybit.jsonl'))
    (packed / 'old.obf6').write_bytes(rd('synth_bybit.obf6'))
    main(['pack-dir', str(raw), str(packed)]); assert sorted(p.name for p in packed.iterdir()) == ['new.carnet', 'old.obf6']
    carnet.write(dict(a=np.arange(5)), packed / 'table.carnet')
    main(['unpack-dir', str(packed), str(back), '--plain']); assert 'a table, not a recording' in capsys.readouterr().out
    assert sorted(p.name for p in back.iterdir()) == ['new.jsonl', 'old.jsonl']
    assert all(p.read_bytes() == rd('synth_bybit.jsonl') for p in back.iterdir())
    main(['pack', str(raw / 'new.jsonl')]); assert (raw / 'new.carnet').exists()
    main(['unpack', str(packed / 'old.obf6'), '-o', str(tmp_path / 'one.jsonl')]); assert (tmp_path / 'one.jsonl').read_bytes() == rd('synth_bybit.jsonl')


def test_the_builtin_coder_answers_to_its_old_names():
    """coder='obf' and coder='lobpack', from before the project was called Carnet, still mean the package's own coder"""
    t = _itch_small(); b = carnet.write(t, coder='builtin')
    for old in ('obf', 'lobpack'): assert carnet.write(t, coder=old) == b
    _same(carnet.read(b), t)


def test_itch_ranges_without_an_index_and_on_levels():
    """read(start=, end=, rows=) on files without an index reads whole and cuts: same answer"""
    t = _itch_small(); b = carnet.write(t, coder='builtin'); s0, s1 = int(t['ts'][300]), int(t['ts'][1700]); m = (t['ts'] >= s0) & (t['ts'] < s1)
    _same(carnet.read(b, start=s0, end=s1), {k: v[m] for k, v in t.items()})
    _same(carnet.read(b, rows=(7, 9), columns=['type']), {'type': t['type'][7:9]})
    n = 40; c = dict(ts_recv=np.arange(n, dtype=np.int64) * 1000 + 10**18, ts_exch=np.arange(n, dtype=np.int64) * 1000 + 10**18 - 5000,
                     msg=np.arange(n, dtype=np.int64), side=np.where(np.arange(n) % 2 == 0, 1, -1).astype(np.int8),
                     price=10_000 + np.where(np.arange(n) % 2 == 0, -1, 1), size=np.arange(1, n + 1, dtype=np.int64))
    b = carnet.write(c); r = carnet.read(b, start=10**18 + 5000, end=10**18 + 9000)
    _same(r, {k: v[5:9] for k, v in c.items()})
    try:
        carnet.read(carnet.write({'x': np.arange(5)}), start=1); assert False
    except ValueError: pass
    try:
        carnet.read(carnet.write({'x': np.arange(5)}), columns=['missing'], rows=(0, 5)); assert False
    except KeyError: pass

def test_itch_index_version_errors_and_damage(monkeypatch):
    """a version 3 section is rejected by the version 1 and 2 parsers (never misread); an unknown version names itself; damage is caught"""
    pytest = __import__('pytest'); pytest.importorskip('pcodec')
    from carnet import frames
    _small_grid(monkeypatch); t = _itch_small(); b = carnet.write(t, index=True); secs = level_blocks.sections(b); m = frames.meta(b)
    for old in (dict(m, version=2, coder='pcodec'), dict(m, version=1, coder='builtin')):      # what readers before version 3 would do
        with pytest.raises(ValueError): frames._read_itch(secs[b'ORDC'], old)
    with pytest.raises(ValueError, match='version 4'): frames._read_itch(secs[b'ORDC'], dict(m, version=4))
    rng = np.random.default_rng(3); caught = 0
    for _ in range(60):
        bad = bytearray(b); at = int(rng.integers(16, len(b))); bad[at] ^= 1 << int(rng.integers(8))
        try:
            r = carnet.read(bytes(bad), rows=(1000, 2000)); assert all(np.array_equal(r[k], t[k][1000:2000]) for k in t)
        except ValueError: caught += 1
    assert caught > 50      # every section has its own checksum; the few misses are bytes outside what this read touches

def test_itch_index_empty_book_at_checkpoints(monkeypatch):
    """every order deleted right after it is added: the book is empty at every checkpoint, which then has no body columns"""
    pytest = __import__('pytest'); pytest.importorskip('pcodec')
    _small_grid(monkeypatch); n = 3000; i = np.arange(n)
    t = dict(ts=(10**12 + i * 1000).astype(np.uint64), ref=(i // 2 + 1).astype(np.uint64), new_ref=np.zeros(n, np.uint64),
             shares=np.full(n, 100, np.uint32), price=(1000 + (i // 2) % 7).astype(np.uint32),
             type=np.where(i % 2 == 0, ord('A'), ord('D')).astype(np.uint8), side=np.where(i % 4 < 2, ord('B'), ord('S')).astype(np.uint8))
    t['shares'][1::2] = 0; t['price'][1::2] = 0; t['side'][1::2] = 0
    b = carnet.write(t, index=True); assert b'ORSK' in level_blocks.sections(b)
    for a, z in ((0, n), (255, 1025), (512, 513), (2999, 3000)): _same(carnet.read(b, rows=(a, z)), {k: v[a:z] for k, v in t.items()})

# ---- checkpoints stored as chained deltas (ORSK version 2)
def _state_of(st):
    return (st.ref, st.shares, st.price)

def _truth_states(S, b):
    """the replay state at every checkpoint, from a replay of the whole file (not from the checkpoints)"""
    secs = level_blocks.sections(b); pg = S.Paged(secs[b'ORDC']); ck = S.Checkpoints(secs[b'ORSK'], pg)
    _, _, states = S._page_states(pg.head, pg.all_streams())
    return ck, [states[ck.event(j)] for j in range(len(ck))]

def test_itch_delta_checkpoints_rebuild_every_state_exactly(monkeypatch):
    """every checkpoint rebuilt from its chain (full, then deltas) equals the replay state, for chains of every length; range reads
    starting at, just before and just after every checkpoint, and at the ends of chains, equal slices of a whole read"""
    pytest = __import__('pytest'); pytest.importorskip('pcodec')
    S = _small_grid(monkeypatch); monkeypatch.setattr(S, 'CK_SPACING', ((1_000_000, 256),)); t = _itch_small(); n = len(t['ts'])
    sizes = {}
    for every in (1, 2, 3, 32):
        monkeypatch.setattr(S, 'CK_FULL_EVERY', every); b = carnet.write(t, index=True); ck, truth = _truth_states(S, b)
        assert ck.version == 2 and len(ck) == 11
        assert ck.kind.tolist() == [S.KIND_DELTA if j % every else S.KIND_FULL for j in range(len(ck))]
        for j in range(len(ck)):
            got = ck.state(j); assert all(np.array_equal(x, y) and x.dtype == y.dtype for x, y in zip(_state_of(got), _state_of(truth[j]))), (every, j)
            assert got.ts == truth[j].ts and got.prev_ref == truth[j].prev_ref and np.array_equal(got.pos, truth[j].pos)
        for a, c in zip(ck.states(), truth):      # the sequential rebuild used by the write's check and two-thread reads
            assert all(np.array_equal(x, y) for x, y in zip(_state_of(a), _state_of(c)))
        for th in ('1', '2'):
            monkeypatch.setenv('CARNET_THREADS', th); _same(carnet.read(b), t)
        for j in range(len(ck)):
            e = ck.event(j)
            for i in (e - 1, e, e + 1):
                for w in (0, 1, 300):
                    _same(carnet.read(b, rows=(i, i + w)), {k: v[i:min(i + w, n)] for k, v in t.items()})
        sizes[every] = len(level_blocks.sections(b)[b'ORSK'])
    assert sizes[32] < sizes[3] < sizes[2] < sizes[1]      # deltas are smaller than full checkpoints on this book

def test_itch_whole_reads_in_parts_check_every_edge(monkeypatch):
    """a whole read on two threads replays parts from the front, carrying the state, and from the back, each from a checkpoint;
    a checkpoint that differs from the replay in any way is damage wherever the back starts from it (never a wrong answer), and
    the write's read-back check compares every checkpoint with the replay"""
    pytest = __import__('pytest'); pytest.importorskip('pcodec')
    S = _small_grid(monkeypatch); monkeypatch.setattr(S, 'CK_SPACING', ((1_000_000, 256),)); monkeypatch.setattr(S, 'CK_FULL_EVERY', 4)
    t = _itch_small(); b = carnet.write(t, index=True); secs = level_blocks.sections(b); ck, truth = _truth_states(S, b)
    as_t = lambda r: {k: v.astype(t[k].dtype) for k, v in r.items()}
    real_replay = S._replay; took = []
    def slow_front(*a, **k):      # the front waits a little per part, so the back replays most parts
        if k.get('want_state'): __import__('time').sleep(0.002)
        if k.get('expect') is not None or (k.get('start') is not None and not k.get('want_state')): took.append(a[2])
        return real_replay(*a, **k)
    for slow in (False, True):
        monkeypatch.setattr(S, '_replay', slow_front if slow else real_replay)
        for th in (1, 2, 3, 8):
            _same(as_t(S.read_all(secs[b'ORDC'], secs[b'ORSK'], th)), t); _same(as_t(S.read_all(secs[b'ORDC'], secs[b'ORSK'], th, check=True)), t)
    assert took      # the back did replay parts from checkpoints
    caught = {False: 0, True: 0}
    for j in range(len(ck)):
        for how in ('shares', 'drop', 'ts'):
            st = truth[j]; ref, sh, px, ts = st.ref, st.shares.copy(), st.price, st.ts
            if how == 'shares' and len(sh): sh[len(sh) // 2] += 1
            elif how == 'drop' and len(ref): ref, sh, px = ref[1:], sh[1:], px[1:]
            else: ts = ts + 1
            bad = {ck.event(i): x for i, x in enumerate(truth)}; bad[ck.event(j)] = S._State(st.pos, ts, st.prev_ref, st.prev_match, st.last_px, ref, sh, px)
            orsk = S._checkpoint_section(ck.spacing, bad)
            for th in (1, 2):
                with pytest.raises(ValueError): S.read_all(secs[b'ORDC'], orsk, th, check=True)
            for slow in (False, True):
                monkeypatch.setattr(S, '_replay', slow_front if slow else real_replay)
                for th in (2, 3):
                    try: _same(as_t(S.read_all(secs[b'ORDC'], orsk, th)), t)      # a damaged checkpoint the read did not start from
                    except ValueError: caught[slow] += 1
            monkeypatch.setattr(S, '_replay', real_replay)
    assert caught[True] > len(ck)      # with a slow front the back starts from most checkpoints, and finds the damaged ones
    at = b.index(b'ORDC') + 12; rng = np.random.default_rng(96)      # the streams' checksum runs beside their decoding: still checked
    for th in ('1', '2', '3'):
        monkeypatch.setenv('CARNET_THREADS', th)
        for _ in range(20):
            bad = bytearray(b); i = at + int(rng.integers(0, len(secs[b'ORDC']))); bad[i] ^= 1 << int(rng.integers(8))
            with pytest.raises(ValueError, match='checksum'): carnet.read(bytes(bad))
    real = S._checkpoint_section
    def off_by_one(k, states):      # a writer bug: the last checkpoint's time is wrong
        x = dict(states); i = max(x); st = x[i]
        x[i] = S._State(st.pos, st.ts + 1, st.prev_ref, st.prev_match, st.last_px, st.ref, st.shares, st.price)
        return real(k, x)
    monkeypatch.setattr(S, '_checkpoint_section', off_by_one)
    with pytest.raises(RuntimeError, match='checkpoint'): carnet.write(t, index=True)

def test_itch_delta_body_edge_cases():
    """deltas round-trip when the book empties, fills from empty, loses one order or nearly all (bitmap and gap list), and when
    shares go up or down; a state whose survivors are not a prefix in base order is refused (the writer stores it in full)"""
    pytest = __import__('pytest'); pytest.importorskip('pcodec')
    from carnet.experimental import ordc_seek as S
    st = lambda r, sh, px: S._State(None, 0, 0, 0, None, np.array(r, np.uint64), np.array(sh, np.int32), np.array(px, np.uint32))
    big = st(np.arange(1, 401, dtype=np.uint64) * np.uint64(7) + np.uint64(2**63), np.arange(400) % 9 + 1, 5000 + np.arange(400) % 13)
    cases = [(st([], [], []), st([5, 9], [100, 1], [10, 12])), (big, st([], [], [])),
             (big, st(big.ref[1:], big.shares[1:], big.price[1:])), (big, st(big.ref[::40], big.shares[::40], big.price[::40])),
             (big, st(np.r_[big.ref[:100], np.array([2**64 - 1, 3], np.uint64)], np.r_[big.shares[:100] + np.arange(100) % 3 - 1, [7, 0]], np.r_[big.price[:100], [1, 2**32 - 1]])),
             (big, big)]
    flags = set()
    for base, tgt in cases:
        d = S._delta_body(base, tgt); flags.add(d[0] & (S.D_GONE_BITMAP | S.D_GONE_GAPS))
        got = S._delta_back(_state_of(base), d, len(tgt.ref))
        assert all(np.array_equal(x, y) and x.dtype == y.dtype for x, y in zip(got, _state_of(tgt)))
        with pytest.raises(ValueError): S._delta_back(_state_of(base), d, len(tgt.ref) + 1)
        with pytest.raises(ValueError): S._delta_back(_state_of(base), d + b'\0', len(tgt.ref))
    assert flags == {0, S.D_GONE_BITMAP, S.D_GONE_GAPS}
    assert S._delta_body(big, st(big.ref[::-1], big.shares[::-1], big.price[::-1])) is None
    assert S._delta_body(big, st(big.ref, big.shares, big.price + 1)) is None
    for bad in (b'', bytes([16]), bytes([S.D_GONE_BITMAP | S.D_GONE_GAPS]), bytes([S.D_GONE_BITMAP]) + b'\xff' * 50 + b'\x01'):
        with pytest.raises(ValueError): S._delta_back(_state_of(big), bad, 0)

def test_itch_checkpoint_version_1_still_reads(monkeypatch):
    """a file with full checkpoints only (ORSK version 1, written before deltas) gives the same whole reads and range reads"""
    pytest = __import__('pytest'); pytest.importorskip('pcodec')
    S = _small_grid(monkeypatch); t = _itch_small(); n = len(t['ts'])
    b = open(os.path.join(HERE, 'golden', 'synth_itch_v3_orsk1_small_grid.obf'), 'rb').read(); secs = level_blocks.sections(b)
    ck = S.Checkpoints(secs[b'ORSK'], S.Paged(secs[b'ORDC'])); assert ck.version == 1 and (ck.kind == S.KIND_FULL).all() and len(ck) == 5
    for th in ('1', '2'):
        monkeypatch.setenv('CARNET_THREADS', th); _same(carnet.read(b), t)
    S.verify(secs[b'ORDC'], secs[b'ORSK'])
    for i in (0, 511, 512, 513, 1500, 2559, 2560, 2999):
        _same(carnet.read(b, rows=(i, i + 700)), {k: v[i:min(i + 700, n)] for k, v in t.items()})
    bad = bytearray(secs[b'ORSK']); bad[0] = 3
    with pytest.raises(ValueError, match='version 3'): S.Checkpoints(bytes(bad), S.Paged(secs[b'ORDC']))
