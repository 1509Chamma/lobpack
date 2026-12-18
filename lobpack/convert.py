"""Converters from common files into this format, so a table can be tried without writing any code.

from_file(path, kind=None, rename=None, layout='auto')   Parquet, CSV or Arrow IPC (Feather) -> bytes of an lobpack file
from_lobster(path)                                      a LOBSTER message file -> bytes (layout 'columns')

Columns are renamed with rename={'old': 'new'}; to have a table stored with the price-level codec, name its columns
ts_recv, ts_exch, msg, side, price, size (see lobpack.frames). Text columns are not supported yet: drop them or map them
to numbers first.

LOBSTER message files (lobsterdata.com) have six columns and no header: time in seconds after midnight with up to nine
decimals, event type 1-7, order id, size, price in dollars times 10,000, direction (1 buy, -1 sell). The time is read as
text and turned into whole nanoseconds, so no rounding happens.
"""
import os
import numpy as np
from . import frames

def _read_table(path, kind):
    import polars as pl
    kind = kind or {'.parquet': 'parquet', '.pq': 'parquet', '.csv': 'csv', '.arrow': 'arrow', '.feather': 'arrow', '.ipc': 'arrow'}.get(os.path.splitext(str(path))[1].lower())
    if kind == 'parquet': return pl.read_parquet(path)
    if kind == 'csv': return pl.read_csv(path)
    if kind == 'arrow': return pl.read_ipc(path)
    raise ValueError('cannot tell the file type of %s: pass kind="parquet", "csv" or "arrow"' % path)

def from_file(path, kind=None, rename=None, layout='auto', out=None):
    df = _read_table(path, kind)
    if rename: df = df.rename(rename)
    bad = [c for c, t in zip(df.columns, df.dtypes) if not (t.is_numeric() or t == __import__('polars').Boolean)]
    if bad: raise ValueError('columns that are not numbers or booleans cannot be stored yet: %s' % ', '.join(bad))
    return frames.write(df, out, layout=layout)

LOBSTER_COLUMNS = ('ts_ns', 'type', 'order_id', 'size', 'price', 'direction')

def lobster_table(path):
    """a LOBSTER message file -> dict of numpy arrays (ts_ns int64 nanoseconds after midnight, type int8, order_id int64,
    size int64, price int64 in dollars times 10,000, direction int8)"""
    import polars as pl
    df = pl.read_csv(path, has_header=False, new_columns=['t', 'type', 'order_id', 'size', 'price', 'direction'],
                     schema_overrides={'t': pl.Utf8, 'type': pl.Int8, 'order_id': pl.Int64, 'size': pl.Int64, 'price': pl.Int64, 'direction': pl.Int8})
    t = df.get_column('t').str.split_exact('.', 1).struct.rename_fields(['s', 'f']).struct.unnest()
    frac = t.get_column('f').fill_null('')
    if (frac.str.len_chars() > 9).any(): raise ValueError('times with more than nine decimals cannot be held in nanoseconds')
    ns = t.get_column('s').cast(pl.Int64) * 1_000_000_000 + frac.str.pad_end(9, '0').cast(pl.Int64)
    return dict(ts_ns=ns.to_numpy(), type=df.get_column('type').to_numpy(), order_id=df.get_column('order_id').to_numpy(),
                size=df.get_column('size').to_numpy(), price=df.get_column('price').to_numpy(), direction=df.get_column('direction').to_numpy())

def from_lobster(path, out=None):
    return frames.write(lobster_table(path), out, layout='columns')
