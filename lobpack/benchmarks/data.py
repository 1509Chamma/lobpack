"""Benchmark data: a sample that ships with lobpack, synthetic tables, your own files, and the public Nasdaq ITCH day.

Every function returns tables as ``dict`` of numpy columns, and the dataset functions return ``{name: (kind, table)}``,
ready for :func:`lobpack.benchmarks.run`. There are two kinds of table:

``levels`` (a price-level feed)
    ``ts_recv, ts_exch, msg, side, price, size``. Rows of one message share ``msg`` and both times; bids come best first,
    then asks best first; ``side`` is +1 for bids and -1 for asks; a size of 0 removes the level.
``orders`` (individual orders)
    ``ts, ref, new_ref, shares, price, type, side``: the event columns of Nasdaq TotalView-ITCH 5.0, with ``type`` the ASCII
    message type (A, F, E, C, X, D or U).

The ITCH sample day is downloaded from Nasdaq once and cached on your machine; lobpack never redistributes exchange data and
Nasdaq's terms apply to it.
"""
import ctypes as ct
import gzip
import os
import pathlib
import urllib.request

import numpy as np

# ------------------------------------------------------------------------------------------------------------------ constants
#: The public Nasdaq TotalView-ITCH 5.0 sample day used by the benchmark (30 January 2019, about 4.8 GB).
ITCH_URL = 'https://emi.nasdaq.com/ITCH/Nasdaq%20ITCH/01302019.NASDAQ_ITCH50.gz'
ITCH_FILE = '01302019.NASDAQ_ITCH50.gz'
#: The event record of the C reader and of the ``orders`` tables (34 bytes, little endian).
EV = np.dtype([('ts', '<u8'), ('ref', '<u8'), ('new_ref', '<u8'), ('shares', '<u4'), ('price', '<u4'), ('type', 'u1'), ('side', 'u1')])
#: Environment variable that overrides where downloads and caches go.
CACHE_ENV = 'LOBPACK_DATA'
#: Stock locate codes in ITCH run from 0 to 65535.
N_LOCATES = 1 << 16
#: The benchmark's stock rule: the most active stock, then one from each of this many groups by activity.
ACTIVITY_GROUPS = 10
#: Bytes of uncompressed ITCH handed to the C reader at a time, and bytes per download read.
STREAM_CHUNK_BYTES = 1 << 26
DOWNLOAD_CHUNK_BYTES = 1 << 22
#: The shipped orders sample (3,000 synthetic ITCH-style events made by lobpack/tests/make_samples.py).
SAMPLE_ORDERS_FILE = 'synth_itch.npy'
#: Rows of the synthetic price-level feed in :func:`sample`.
SAMPLE_LEVELS_MESSAGES = 5_000

# Synthetic price-level feed: a mid price that wanders in ticks, and updates that crowd near it.
SYN_START_NS = 1_700_000_000_000_000_000      # receive time of the first message (Nov 2023)
SYN_MID_TICKS = 300_000                       # starting mid price in ticks
SYN_GAP_NS = 5e7                              # mean gap between messages: 50 ms
SYN_LATENCY_US = (100, 900)                   # exchange time this many microseconds before receipt
SYN_MID_STEP = 2                              # the mid moves up to this many ticks per message
SYN_MAX_UPDATES = 3                           # updates per side per message: 0 to this
SYN_DEPTH_DECAY = 0.3                         # geometric chance that an update is one tick further out
SYN_REMOVE_P = 0.3                            # chance that an update to an existing level removes it
SYN_LOTS = np.array([1, 2, 5, 10, 20, 50, 100]) * 1000      # round lot sizes
SYN_LOT_MULTIPLE = 3                          # sizes are a lot times 1 to this

TABLE_FILE_SUFFIXES = ('.npz', '.parquet', '.csv')
_ORDER_EVENT_TYPES = 'AFECXDU'


# ---------------------------------------------------------------------------------------------------------- helpers: tables
def _table_from_record_array(a):
    return {k: np.ascontiguousarray(a[k]) for k in a.dtype.names}


def _one_exchange_time_per_message(cols):
    """Give every row of a message the exchange time of its first row (the levels layout requires one per message)."""
    if not len(cols['msg']): return cols
    first = np.r_[True, cols['msg'][1:] != cols['msg'][:-1]]
    cols['ts_exch'] = cols['ts_exch'][np.flatnonzero(first)][np.cumsum(first) - 1]
    return cols


def _read_table_file(path):
    """Read a table saved as .npz, .parquet or .csv into a dict of numpy columns."""
    path = pathlib.Path(path)
    if path.suffix == '.npz':
        z = np.load(path)
        return {k: z[k] for k in z.files}
    if path.suffix == '.parquet':
        import pyarrow.parquet as pq
        t = pq.read_table(path)
        return {k: t.column(k).to_numpy() for k in t.column_names}
    if path.suffix == '.csv':
        import pandas as pd
        df = pd.read_csv(path)
        return {k: df[k].to_numpy() for k in df.columns}
    raise ValueError(f'{path}: tables must be {", ".join(TABLE_FILE_SUFFIXES)} files')


def _check_columns(name, kind, table):
    want = ('ts_recv', 'ts_exch', 'msg', 'side', 'price', 'size') if kind == 'levels' else EV.names
    missing = [c for c in want if c not in table]
    if missing: raise ValueError(f'{name}: a {kind} table needs the columns {", ".join(missing)}')


# ------------------------------------------------------------------------------------------------------------ helpers: ITCH
def _itch_library():
    """Load the small C reader built with the package (lobpack/benchmarks/_itch.c) and declare its functions."""
    here = pathlib.Path(__file__).resolve().parent
    libs = sorted(here.glob('_libitch*.so')) + sorted(here.glob('_libitch*.pyd'))
    if not libs: raise ImportError('the ITCH reader was not built; reinstall lobpack from source')
    lib = ct.CDLL(str(libs[0]))
    lib.itch_new.restype = ct.c_void_p; lib.itch_new.argtypes = [ct.c_int]
    lib.itch_want.argtypes = [ct.c_void_p, ct.c_int]; lib.itch_free.argtypes = [ct.c_void_p]
    for f in ('itch_count', 'itch_nev', 'itch_messages'): getattr(lib, f).restype = ct.c_uint64
    lib.itch_count.argtypes = lib.itch_nev.argtypes = [ct.c_void_p, ct.c_int]; lib.itch_messages.argtypes = [ct.c_void_p]
    lib.itch_symbol.restype = ct.c_char_p; lib.itch_symbol.argtypes = [ct.c_void_p, ct.c_int]
    lib.itch_events.restype = ct.c_void_p; lib.itch_events.argtypes = [ct.c_void_p, ct.c_int]
    lib.itch_feed.restype = ct.c_int; lib.itch_feed.argtypes = [ct.c_void_p, ct.c_char_p, ct.c_uint64]
    return lib


def _feed_file(path, lib, state):
    """Stream the uncompressed messages of a .gz ITCH file through the C reader."""
    with gzip.open(path, 'rb') as f:
        while True:
            chunk = f.read(STREAM_CHUNK_BYTES)
            if not chunk: break
            if lib.itch_feed(state, chunk, len(chunk)) < 0: raise MemoryError('out of memory while reading ITCH events')


def _events_of(lib, state, locate):
    """Copy one stock's events out of the C reader as an EV record array."""
    n = lib.itch_nev(state, locate)
    if not n: return np.zeros(0, EV)
    raw = ct.cast(lib.itch_events(state, locate), ct.POINTER(ct.c_uint8))
    return np.ctypeslib.as_array(raw, (n * EV.itemsize,)).view(EV).copy()


def _cache_for(source):
    """The cache folder of one ITCH file: next to it, named after it, so two files in one folder never share a cache."""
    cache = source.parent / f'{source.name}.tables'
    cache.mkdir(exist_ok=True)
    return cache


def _load_or_build_index(source, cache, progress):
    """Book messages and symbol of every stock locate, from the cache or from one pass over the file."""
    index = cache / 'index.npz'
    if not index.exists():
        progress('counting book messages per stock (one pass over the file)')
        lib = _itch_library(); state = lib.itch_new(0)
        try:
            _feed_file(source, lib, state)
            counts = np.array([lib.itch_count(state, loc) for loc in range(N_LOCATES)], np.uint64)
            symbols = np.array([lib.itch_symbol(state, loc).decode() for loc in range(N_LOCATES)])
        finally:
            lib.itch_free(state)
        np.savez(index, count=counts, sym=symbols)
    z = np.load(index)
    return dict(enumerate(z['count'].tolist())), dict(enumerate(z['sym'].tolist()))


def _locates_for(stocks, counts, symbols):
    """The locates to extract: the benchmark's rule, or the given symbols."""
    if stocks is None: return choose_stocks(counts, symbols)
    by_symbol = {s: loc for loc, s in symbols.items() if s}
    missing = [s for s in stocks if s not in by_symbol]
    if missing: raise KeyError('not in the ITCH day: ' + ', '.join(missing))
    return [by_symbol[s] for s in stocks]


def _extract_missing(source, cache, locates, symbols, progress):
    """Extract the stocks not yet in the cache, all in one more pass over the file."""
    todo = [loc for loc in locates if not (cache / f'{symbols[loc]}.npy').exists()]
    if not todo: return
    progress(f'extracting {len(todo)} stocks (one more pass over the file)')
    lib = _itch_library(); state = lib.itch_new(1)
    try:
        for loc in todo: lib.itch_want(state, loc)
        _feed_file(source, lib, state)
        for loc in todo: np.save(cache / f'{symbols[loc]}.npy', _events_of(lib, state, loc))
    finally:
        lib.itch_free(state)


# ------------------------------------------------------------------------------------------------------------- public API
def cache_dir():
    """Where downloads and caches go.

    Returns
    -------
    pathlib.Path
        ``$LOBPACK_DATA`` if set, otherwise ``~/.cache/lobpack``; created if needed.
    """
    d = pathlib.Path(os.environ.get(CACHE_ENV) or pathlib.Path.home() / '.cache' / 'lobpack')
    d.mkdir(parents=True, exist_ok=True)
    return d


def sample_orders():
    """The orders sample that ships with lobpack.

    Returns
    -------
    dict of str to numpy.ndarray
        3,000 synthetic ITCH-style events (no exchange data), enough to run the suite offline in about a second.
    """
    return _table_from_record_array(np.load(pathlib.Path(__file__).resolve().parent.parent / 'tests' / SAMPLE_ORDERS_FILE))


def synthetic_levels(messages=20_000, depth=20, seed=0):
    """A synthetic price-level feed from a simple random book.

    The mid price wanders by a few ticks per message and updates crowd near it, with sizes in round lots. It is meant for
    smoke tests and examples: real recordings compress differently, so publish numbers from real data only.

    Parameters
    ----------
    messages : int, default 20000
        Messages to generate. Messages that change nothing are dropped, so the table can have fewer.
    depth : int, default 20
        Levels kept on each side; deeper levels are removed.
    seed : int, default 0
        Seed of the random generator, so the same arguments always give the same table.

    Returns
    -------
    dict of str to numpy.ndarray
        A ``levels`` table (possibly empty when ``messages`` is 0).
    """
    rng = np.random.default_rng(seed)
    mid, t = SYN_MID_TICKS, SYN_START_NS
    book = ({}, {})      # bids, asks: price -> size
    cols = {k: [] for k in ('ts_recv', 'ts_exch', 'msg', 'side', 'price', 'size')}
    for m in range(messages):
        t += int(rng.exponential(SYN_GAP_NS))
        mid += int(rng.integers(-SYN_MID_STEP, SYN_MID_STEP + 1))
        sides = []
        for s, away in ((0, -1), (1, 1)):
            change = {}
            for _ in range(int(rng.integers(0, SYN_MAX_UPDATES + 1))):
                p = mid + away * (1 + int(rng.geometric(SYN_DEPTH_DECAY)))
                if p <= 0: continue
                removed = p in book[s] and rng.random() < SYN_REMOVE_P
                change[p] = 0 if removed else int(rng.choice(SYN_LOTS) * rng.integers(1, SYN_LOT_MULTIPLE + 1))
            for p in [p for p in book[s] if (away < 0 and p >= mid) or (away > 0 and p <= mid)]:
                change[p] = 0      # levels on the wrong side of the mid go
            for p, q in change.items():
                if q: book[s][p] = q
                else: book[s].pop(p, None)
            for p in sorted(book[s], reverse=(s == 0))[depth:]:
                change[p] = 0; book[s].pop(p)
            sides.append((s, sorted(change, reverse=(s == 0)), change))
        if not any(prices for _, prices, _ in sides): continue
        latency_ns = 1000 * int(rng.integers(*SYN_LATENCY_US))
        for s, prices, change in sides:
            for p in prices:
                cols['ts_recv'].append(t); cols['ts_exch'].append(t - latency_ns); cols['msg'].append(m)
                cols['side'].append(1 if s == 0 else -1); cols['price'].append(p); cols['size'].append(change[p])
    out = {k: np.array(v, np.int64) for k, v in cols.items()}
    out['side'] = out['side'].astype(np.int8)
    return _one_exchange_time_per_message(out)


def sample():
    """The offline sample: the shipped ITCH events and a synthetic price-level feed.

    Returns
    -------
    dict of str to (str, dict)
        ``{"itch-A-3000": ("orders", table), "synthetic-levels": ("levels", table)}``.
    """
    return {'itch-A-3000': ('orders', sample_orders()), 'synthetic-levels': ('levels', synthetic_levels(SAMPLE_LEVELS_MESSAGES))}


def from_files(specs):
    """Your own tables, read from files.

    Parameters
    ----------
    specs : list of dict
        Each with ``path`` (a .npz, .parquet or .csv file holding one table), ``kind`` (``"levels"`` or ``"orders"``) and
        optionally ``name`` (default: the file name without its suffix) and ``rows`` (keep only the first this many rows).

    Returns
    -------
    dict of str to (str, dict)

    Raises
    ------
    ValueError
        If a file has an unknown suffix or lacks a column its kind needs.
    """
    out = {}
    for spec in specs:
        path = pathlib.Path(spec['path']).expanduser(); kind = spec['kind']
        if kind not in ('levels', 'orders'): raise ValueError(f"{path}: kind must be 'levels' or 'orders', not {kind!r}")
        table = _read_table_file(path)
        if spec.get('rows'): table = {k: v[:int(spec['rows'])] for k, v in table.items()}
        name = spec.get('name') or path.stem
        _check_columns(name, kind, table)
        out[name] = (kind, table)
    return out


def download_itch(path=None, progress=print):
    """Download the public Nasdaq ITCH sample day once.

    Parameters
    ----------
    path : str or path-like, optional
        Where to keep it; default ``cache_dir() / ITCH_FILE``. Nothing is downloaded if the file is already there.
    progress : callable, default print
        Called with a message before a download starts.

    Returns
    -------
    pathlib.Path
        The local file. Nasdaq's terms apply to the data.
    """
    path = pathlib.Path(path or cache_dir() / ITCH_FILE)
    if path.exists(): return path
    partial = path.with_name(path.name + '.part')
    progress(f'downloading {ITCH_URL} to {path} (about 4.8 GB, once)')
    with urllib.request.urlopen(ITCH_URL) as response, open(partial, 'wb') as f:
        while True:
            chunk = response.read(DOWNLOAD_CHUNK_BYTES)
            if not chunk: break
            f.write(chunk)
    partial.replace(path)
    return path


def choose_stocks(counts, symbols):
    """The benchmark's stock rule.

    Parameters
    ----------
    counts : dict of int to int
        Book messages per stock locate.
    symbols : dict of int to str
        Symbol per stock locate.

    Returns
    -------
    list of int
        The most active stock, then from each tenth of the stocks by activity the first by symbol, without repeats.
    """
    active = sorted((loc for loc, c in counts.items() if c > 0), key=lambda loc: -counts[loc])
    if not active: return []
    chosen = [active[0]]
    n = len(active)
    for g in range(ACTIVITY_GROUPS):
        group = active[g * n // ACTIVITY_GROUPS:(g + 1) * n // ACTIVITY_GROUPS]
        if group: chosen.append(min(group, key=lambda loc: symbols[loc]))
    return list(dict.fromkeys(chosen))


def itch_stocks(source=None, stocks=None, progress=print):
    """Orders tables of stocks from the Nasdaq ITCH sample day.

    The first call reads the whole file twice (about a minute each on a recent machine): once to count every stock's book
    messages, once to extract the chosen stocks. Both results are cached next to the file, so later calls are instant.

    Parameters
    ----------
    source : str or path-like, optional
        A local copy of the ITCH .gz file; by default it is downloaded once with :func:`download_itch`.
    stocks : list of str, optional
        Symbols to extract; by default the benchmark's rule (:func:`choose_stocks`).
    progress : callable, default print
        Called with a message before each pass over the file.

    Returns
    -------
    dict of str to dict
        ``{symbol: orders table}``.

    Raises
    ------
    KeyError
        If a requested symbol does not trade that day.
    """
    source = pathlib.Path(source) if source else download_itch(progress=progress)
    cache = _cache_for(source)
    counts, symbols = _load_or_build_index(source, cache, progress)
    locates = _locates_for(stocks, counts, symbols)
    _extract_missing(source, cache, locates, symbols, progress)
    return {symbols[loc]: _table_from_record_array(np.load(cache / f'{symbols[loc]}.npy')) for loc in locates}


def itch(source=None, stocks=None, progress=print):
    """The ITCH stocks as benchmark datasets.

    Parameters
    ----------
    source, stocks, progress
        As for :func:`itch_stocks`.

    Returns
    -------
    dict of str to (str, dict)
        ``{"itch-<symbol>": ("orders", table)}``.
    """
    return {f'itch-{s}': ('orders', t) for s, t in itch_stocks(source, stocks, progress).items()}
