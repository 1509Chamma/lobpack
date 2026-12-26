"""Benchmark harness, table scope: correctness and size (no timing yet).

Every format stores the same logical content and must give back identical values (checked by SHA-256 per column).

Price-level books (Coinbase, Bybit): two tables.
  messages: recv_ns, exch_ns, n_bids, n_asks   (one row per feed message)
  rows:     price, size                        (bids best first, then asks best first, per message)
  Side is implied by n_bids/n_asks. Rival formats are also given a flat layout (one table, one row per update with
  recv_ns, exch_ns, side, price, size), the way order book data is commonly kept, and the smaller of the two is reported.
Per-order books (Kraken level3): messages (recv_ns, ts_ns, is_snapshot, first_event) and events (is_bid, kind, order,
  price, qty, ev_ts_ns) plus the order ids. Our format has no array-level per-order writer yet (archive scope only), so
  only rivals are measured on this table for now.
"""
import sys, io, hashlib, json, os
import numpy as np, zstandard as zs, pyarrow as pa, pyarrow.parquet as pq, pyarrow.ipc as ipc
from pcodec import standalone, ChunkConfig
import carnet
from carnet import level_blocks

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get('CARNET_BENCH_DATA', os.path.join(HERE, 'data'))      # held/ (own recordings) and itch/ev/ (see README.md)
H = os.path.join(DATA, 'held')

BUILD_VARS = ('CARNET_CPU', 'CARNET_NATIVE', 'CARNET_CFLAGS')      # the environment that decides which C code runs

def carnet_build(env=None):
    """Which build of carnet's C core a benchmark runs, for its manifest: timings of the baseline and the x86-64-v3 copy
    (or a CARNET_NATIVE=1 build) are not comparable. With `env`, asked in a fresh process with that environment, so the
    answer matches benchmark processes started with it; otherwise in this process."""
    if env is None: f = carnet.cpu_features()
    else:
        import subprocess
        code = 'import json, carnet; print(json.dumps(carnet.cpu_features()))'
        f = json.loads(subprocess.run([sys.executable, '-c', code], env=env, capture_output=True, text=True, check=True).stdout)
    src = os.environ if env is None else env
    return dict(build=f['build'], avx2_code=f['avx2_code'], bmi2_code=f['bmi2_code'], x86_64_v3_cpu=f['x86_64_v3'],
                version=carnet.__version__, env={k: src[k] for k in BUILD_VARS if k in src})

def sha(a): a = np.ascontiguousarray(a); return hashlib.sha256(a.dtype.str.encode() + a.tobytes()).hexdigest()
def same(ref, got):
    bad = [k for k in ref if sha(ref[k]) != sha(np.asarray(got[k]).astype(ref[k].dtype, copy=False))]
    return bad

# ---- reference tables
def tables(name):
    raw = zs.ZstdDecompressor().stream_reader(open(f'{H}/{name}.zst', 'rb')).read()
    d = carnet.load(carnet.pack(raw))
    if d['model'] == 'levels':
        msgs = dict(recv_ns=d['recv_ns'], exch_ns=d['exch_ns'], n_bids=d['n_bids'].astype(np.int64), n_asks=d['n_asks'].astype(np.int64))
        rows = dict(price=d['price'], size=d['size'])
        return 'levels', {'messages': msgs, 'rows': rows}
    msgs = dict(recv_ns=d['recv_ns'], ts_ns=d['ts_ns'], is_snapshot=d['is_snapshot'].astype(np.int8), first_event=d['first_event'])
    ev = dict(is_bid=d['is_bid'].astype(np.int8), kind=d['kind'], order=d['order'], price=d['price'], qty=d['qty'], ev_ts_ns=d['ev_ts_ns'])
    ids = np.frombuffer(b''.join(d['ids']), np.uint8).reshape(len(d['ids']), -1).copy()
    return 'orders', {'messages': msgs, 'events': ev, 'ids': {'id': ids.view(np.uint8).reshape(-1)}}

ITCH = os.path.join(DATA, 'itch')
EV = np.dtype([('ts', '<u8'), ('ref', '<u8'), ('new_ref', '<u8'), ('shares', '<u4'), ('price', '<u4'), ('type', 'u1'), ('side', 'u1')])
def itch_table(locate):
    e = np.fromfile(f'{ITCH}/ev/{locate}.ev', EV)
    return 'orders', {'events': {c: np.ascontiguousarray(e[c]) for c in EV.names}}

def flat(t):
    m, r = t['messages'], t['rows']; per = (m['n_bids'] + m['n_asks']).astype(np.int64)
    side = np.concatenate([np.r_[np.ones(b, np.int8), np.zeros(a, np.int8)] for b, a in zip(m['n_bids'], m['n_asks'])]) if len(per) else np.zeros(0, np.int8)
    return {'flat': dict(recv_ns=np.repeat(m['recv_ns'], per), exch_ns=np.repeat(m['exch_ns'], per), side=side, price=r['price'], size=r['size'])}

def unflat(f):
    """flat layout back to the two tables (a message is a run of rows with the same receive time and side order bids, asks)"""
    f = f['flat']; t = np.asarray(f['recv_ns']); s = np.asarray(f['side'])
    new = np.r_[True, (t[1:] != t[:-1]) | ((s[1:] == 1) & (s[:-1] == 0))] if len(t) else np.zeros(0, bool)
    st = np.flatnonzero(new); grp = np.cumsum(new) - 1
    nb = np.bincount(grp, weights=(s == 1), minlength=len(st)).astype(np.int64); na = np.bincount(grp, minlength=len(st)).astype(np.int64) - nb
    return {'messages': dict(recv_ns=t[st], exch_ns=np.asarray(f['exch_ns'])[st], n_bids=nb, n_asks=na), 'rows': dict(price=np.asarray(f['price']), size=np.asarray(f['size']))}

# ---- adapters: write(tables)->bytes, read(bytes)->tables
def _pa(cols): return pa.table({k: pa.array(np.ascontiguousarray(v)) for k, v in cols.items()})
def _multi(blobs): return b''.join(len(k).to_bytes(2, 'little') + k.encode() + len(v).to_bytes(8, 'little') + v for k, v in blobs.items())
def _split(b):
    o = 0; out = {}
    while o < len(b):
        n = int.from_bytes(b[o:o+2], 'little'); k = b[o+2:o+2+n].decode(); o += 2 + n
        m = int.from_bytes(b[o:o+8], 'little'); out[k] = b[o+8:o+8+m]; o += 8 + m
    return out

def parquet(compression, level=None, row_group=1 << 20):
    def w(t):
        out = {}
        for name, cols in t.items():
            s = io.BytesIO(); pq.write_table(_pa(cols), s, compression=compression, compression_level=level, row_group_size=row_group); out[name] = s.getvalue()
        return _multi(out)
    def r(b): return {k: {c: v.to_numpy() for c, v in zip(pq.read_table(io.BytesIO(x)).column_names, pq.read_table(io.BytesIO(x)).columns)} for k, x in _split(b).items()}
    return w, r

def arrow_ipc(compression):
    def w(t):
        out = {}
        for name, cols in t.items():
            s = io.BytesIO(); tb = _pa(cols)
            with ipc.new_file(s, tb.schema, options=ipc.IpcWriteOptions(compression=compression)) as f: f.write_table(tb)
            out[name] = s.getvalue()
        return _multi(out)
    def r(b):
        res = {}
        for k, x in _split(b).items():
            tb = ipc.open_file(io.BytesIO(x)).read_all(); res[k] = {c: tb.column(c).to_numpy() for c in tb.column_names}
        return res
    return w, r

def zstd_arrays(level):
    def w(t):
        meta = {k: {c: [np.asarray(v).dtype.str, len(v)] for c, v in cols.items()} for k, cols in t.items()}
        blobs = {f'{k}/{c}': zs.ZstdCompressor(level=level).compress(np.ascontiguousarray(v).tobytes()) for k, cols in t.items() for c, v in cols.items()}
        blobs['meta'] = json.dumps(meta).encode(); return _multi(blobs)
    def r(b):
        p = _split(b); meta = json.loads(p['meta'])
        return {k: {c: np.frombuffer(zs.ZstdDecompressor().decompress(p[f'{k}/{c}']), dt) for c, (dt, n) in cols.items()} for k, cols in meta.items()}
    return w, r

def pcodec_cols(level=8):
    def w(t):
        meta = {k: {c: np.asarray(v).dtype.str for c, v in cols.items()} for k, cols in t.items()}; blobs = {'meta': json.dumps(meta).encode()}
        for k, cols in t.items():
            for c, v in cols.items():
                v = np.ascontiguousarray(v)
                blobs[f'{k}/{c}'] = standalone.simple_compress(v.astype(np.int64) if v.dtype.itemsize < 4 or v.dtype == np.uint8 else v, ChunkConfig(compression_level=level))
        return _multi(blobs)
    def r(b):
        p = _split(b); meta = json.loads(p['meta'])
        return {k: {c: standalone.simple_decompress(p[f'{k}/{c}']).astype(dt) for c, dt in cols.items()} for k, cols in meta.items()}
    return w, r

def rowmajor_zstd(level):
    """DBN-style baseline: every table as fixed-size row-major records (one packed struct per row), then zstd, the way .dbn.zst
    files are made. Real DBN MBO records are 56 bytes with a fixed field set; this keeps exactly our columns instead, so it is
    never larger than DBN would be for the same content."""
    def w(t):
        meta = {}; blobs = {}
        for k, cols in t.items():
            dt = np.dtype([(c, np.asarray(v).dtype) for c, v in cols.items()], align=False)
            rec = np.zeros(len(next(iter(cols.values()))), dt)
            for c, v in cols.items(): rec[c] = v
            meta[k] = [[c, np.asarray(v).dtype.str] for c, v in cols.items()]
            blobs[k] = zs.ZstdCompressor(level=level).compress(rec.tobytes())
        blobs['meta'] = json.dumps(meta).encode(); return _multi(blobs)
    def r(b):
        p = _split(b); meta = json.loads(p['meta']); out = {}
        for k, cols in meta.items():
            rec = np.frombuffer(zs.ZstdDecompressor().decompress(p[k]), np.dtype([(c, d) for c, d in cols]))
            out[k] = {c: np.ascontiguousarray(rec[c]) for c, _ in cols}
        return out
    return w, r

def ours(refs=False):
    """Array path for price-level tables (exchange time stored in microseconds, so it must be a whole number of us).
    refs='best' writes the file both ways and keeps the smaller (the file records which); this doubles the write time."""
    def w(t):
        m, r = t['messages'], t['rows']; ex = m['exch_ns']
        if (ex % 1000).any(): raise ValueError('exchange time is not a whole number of microseconds')
        a = (m['recv_ns'], ex // 1000, m['n_bids'].astype(np.uint32), m['n_asks'].astype(np.uint32), r['price'], r['size'])
        if refs == 'best': return min((level_blocks.write(*a, refs=x) for x in (False, True)), key=len)
        return level_blocks.write(*a, refs=refs)
    def r(b):
        d = level_blocks.read(b, flat=False)
        return {'messages': dict(recv_ns=d['recv_ns'], exch_ns=np.asarray(d['exch_us'], np.int64) * 1000, n_bids=d['n_bids'].astype(np.int64), n_asks=d['n_asks'].astype(np.int64)),
                'rows': dict(price=d['price'], size=d['size'])}
    return w, r

def ours_noverify():
    w, _ = ours()
    def r(b):
        d = level_blocks.read(b, flat=False, verify=False)
        return {'messages': dict(recv_ns=d['recv_ns'], exch_ns=np.asarray(d['exch_us'], np.int64) * 1000, n_bids=d['n_bids'].astype(np.int64), n_asks=d['n_asks'].astype(np.int64)),
                'rows': dict(price=d['price'], size=d['size'])}
    return w, r

def ours_ordc():
    """book-aware per-order codec (bench/proto/ordc.py, Python reference) for ITCH event tables"""
    from carnet.experimental import ordc_spec as ordc
    def w(t):
        c = t['events']; e = np.zeros(len(c['ts']), ordc.EV)
        for k in ordc.EV.names: e[k] = c[k]
        return ordc.pack(e)[0]
    def r(b):
        e = ordc.unpack(b); return {'events': {k: np.ascontiguousarray(e[k]) for k in ordc.EV.names}}
    return w, r

def ours_ordc_c():
    """book-aware per-order codec, C transform (bench/proto/ordc.c) + whole-number coder per stream; same bytes as ours-ordc"""
    import struct
    from carnet.experimental import ordc as ordc_c
    from carnet.experimental import ordc_spec as ordc
    from carnet import columns
    def w(t):
        c = t['events']; e = np.zeros(len(c['ts']), ordc.EV)
        for k in ordc.EV.names: e[k] = c[k]
        hd, s = ordc_c.transform(e)
        return struct.pack('<4sQQQ', b'ORD0', hd['n'], hd['g'], hd['first']) + b''.join(columns.enc(s[k]) for k in ordc.STREAMS)
    def r(b):
        _, n, g, first = struct.unpack_from('<4sQQQ', b, 0); o = 28; s = {}
        for k in ordc.STREAMS: s[k], o = ordc_c.dec(b, o)
        e = ordc_c.inverse(dict(n=n, g=g, first=first), s)
        return {'events': {k: e[k] for k in ordc.EV.names}}
    return w, r

def ours_frames():
    """this format as users write it: the two-table content as one flat levels frame through carnet.write
    (ts_recv, ts_exch, msg, side, price, size; one row per level, msg = message number). carnet.write divides prices
    and sizes by their common unit, which the ours-level-blocks adapter does not. A message with no rows has no frame row,
    so such messages cannot be stored this way (the adapter refuses them rather than lose them)."""
    import carnet as _carnet
    def w(t):
        m, r = t['messages'], t['rows']; per = (m['n_bids'] + m['n_asks']).astype(np.int64)
        if (per == 0).any(): raise ValueError('a message with no rows cannot be a frame row')
        side = np.repeat(np.tile(np.array([1, -1], np.int8), len(per)), np.column_stack([m['n_bids'], m['n_asks']]).ravel())
        df = dict(ts_recv=np.repeat(m['recv_ns'], per), ts_exch=np.repeat(m['exch_ns'], per), msg=np.repeat(np.arange(len(per), dtype=np.int64), per),
                  side=side, price=r['price'], size=r['size'])
        return _carnet.write(df, layout='levels')
    def r(b):
        f = _carnet.read(b); msg = f['msg']; new = np.r_[True, msg[1:] != msg[:-1]]; st = np.flatnonzero(new); grp = np.cumsum(new) - 1
        isb = f['side'] == 1; nb = np.bincount(grp, weights=isb, minlength=len(st)).astype(np.int64); na = np.bincount(grp, minlength=len(st)).astype(np.int64) - nb
        return {'messages': dict(recv_ns=f['ts_recv'][st], exch_ns=f['ts_exch'][st], n_bids=nb, n_asks=na), 'rows': dict(price=f['price'], size=f['size'])}
    return w, r

def vortex_file():
    """Vortex file (vortex-data, default write path and compression), one file per logical table."""
    import vortex as vx, tempfile
    def w(t):
        out = {}
        with tempfile.TemporaryDirectory() as d:
            for name, cols in t.items():
                p = os.path.join(d, name + '.vortex'); vx.io.write(_pa(cols), p); out[name] = open(p, 'rb').read()
        return _multi(out)
    def r(b):
        res = {}
        with tempfile.TemporaryDirectory() as d:
            for k, x in _split(b).items():
                p = os.path.join(d, k + '.vortex'); open(p, 'wb').write(x)
                tb = vx.open(p).scan().read_all().to_arrow_table(); res[k] = {c: tb.column(c).to_numpy() for c in tb.column_names}
        return res
    return w, r

def duckdb_file():
    """DuckDB native database file (default compression), one table per logical table, read back in insertion order."""
    import duckdb, tempfile
    def w(t):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'x.duckdb'); con = duckdb.connect(p)
            for name, cols in t.items():
                con.register('src', _pa(cols)); con.execute(f'CREATE TABLE "{name}" AS SELECT * FROM src'); con.unregister('src')
            con.execute('CHECKPOINT'); con.close(); return open(p, 'rb').read()
    def r(b):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'x.duckdb'); open(p, 'wb').write(b); con = duckdb.connect(p, read_only=True)
            names = [x[0] for x in con.execute("SELECT table_name FROM information_schema.tables").fetchall()]
            res = {n: {c: np.asarray(v) for c, v in con.execute(f'SELECT * FROM "{n}" ORDER BY rowid').fetchnumpy().items()} for n in names}
            con.close(); return res
    return w, r

def ours_itch_frames():
    """per-order ITCH table as users write it: carnet.write(layout='itch') (layout version 2, experimental)"""
    import carnet as _carnet
    def w(t): return _carnet.write(t['events'], layout='itch')
    def r(b): return {'events': _carnet.read(b)}
    return w, r

RIVALS = {}
for c in ['zstd']:
    for lv in [1, 3, 9, 19]: RIVALS[f'parquet-zstd{lv}'] = parquet('zstd', lv)
RIVALS['parquet-zstd3-rg128k'] = parquet('zstd', 3, 1 << 17)
RIVALS['parquet-lz4'] = parquet('lz4'); RIVALS['parquet-snappy'] = parquet('snappy')
RIVALS['arrow-lz4'] = arrow_ipc('lz4'); RIVALS['arrow-zstd'] = arrow_ipc('zstd')
for lv in [3, 19]: RIVALS[f'zstd{lv}-arrays'] = zstd_arrays(lv)
RIVALS['pcodec'] = pcodec_cols()
RIVALS['pcodec-l12'] = pcodec_cols(12)
try:
    import vortex as _vx; RIVALS['vortex'] = vortex_file()
except ImportError: pass
try:
    import duckdb as _dd; RIVALS['duckdb'] = duckdb_file()
except ImportError: pass
for lv in [3, 19]: RIVALS[f'rowmajor-zstd{lv}'] = rowmajor_zstd(lv)

def check(name):
    model, t = itch_table(name[5:]) if name.startswith('itch:') else tables(name)
    nrows = len(t['rows']['price']) if model == 'levels' else len(t['events']['price'])
    res = {}
    cand = dict(RIVALS)
    if model == 'levels': cand['ours-level-blocks'] = ours(); cand['ours-level-blocks-bestrefs'] = ours('best'); cand['ours-frames'] = ours_frames()
    if name.startswith('itch:'): cand['ours-ordc'] = ours_ordc(); cand['ours-ordc-c'] = ours_ordc_c(); cand['ours-itch-frames'] = ours_itch_frames()
    only = os.environ.get('ONLY')
    if only: cand = {k: v for k, v in cand.items() if k in only.split(',')}
    for fname, (w, r) in cand.items():
        layouts = {'tables': (t, lambda x: x)}
        if model == 'levels' and not fname.startswith('ours'): layouts['flat'] = (flat(t), unflat)
        best = None
        for lay, (inp, back) in layouts.items():
            try:
                b = w(inp); got = back(r(b))
                bad = [f'{k}.{c}' for k in t for c in same(t[k], got[k])]
                entry = dict(layout=lay, bytes=len(b), bits_per_row=round(8 * len(b) / nrows, 3), exact=not bad, bad=bad)
            except Exception as e:
                entry = dict(layout=lay, error=repr(e)[:200])
            res[f'{fname}/{lay}'] = entry
    return model, nrows, res

if __name__ == '__main__':
    names = sys.argv[1:] or sorted(f[:-4] for f in os.listdir(H))
    allres = {}
    for n in names:
        model, nrows, res = check(n); allres[n] = dict(model=model, rows=nrows, results=res)
        print(n, model, nrows, flush=True)
        for k, v in sorted(res.items(), key=lambda kv: kv[1].get('bytes', 1e18)):
            print(f"  {k:32s} {v.get('bits_per_row', '-'):>8} bits/row  exact={v.get('exact')} {v.get('bad') or v.get('error') or ''}", flush=True)
    os.makedirs(os.path.join(HERE, 'results'), exist_ok=True)
    json.dump(allres, open(os.path.join(HERE, 'results', 'correctness.json'), 'w'), indent=1)
