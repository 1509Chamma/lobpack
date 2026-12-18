"""obf: compact, lossless storage for limit order book recordings.

    import obf
    data = obf.pack(text)          # a recording (bytes) -> packed file; the venue is recognised from its first lines
    text = obf.unpack(data)        # the same bytes back
    arrays = obf.load(data)        # numbers for analysis, without making text

A venue is a subclass of obf.LevelFeed (price levels) or obf.OrderFeed (single orders) registered with @obf.register; see
obf/lob.py. Built in: coinbase (level2), bybit (orderbook.N), kraken (level3). obf.obf6 is the price-level block format underneath.
Command line: obf pack | unpack | info | pack-dir | unpack-dir | venues"""
__version__ = "0.27.9"
from .lob import (pack, unpack, load, meta, register, Feed, LevelFeed, OrderFeed, LevelMessage, OrderMessage, OrderEvent, Record,
                  OrderBook, REGISTRY, ADD, DELETE, MODIFY, ENTRY)
from . import venues      # noqa: F401  registers the built-in venues
from .frames import write, read, read_pandas, read_polars, scan_polars, schema
