"""lobpack: compact, lossless storage for limit order book recordings.

    import lobpack
    data = lobpack.pack(text)          # a recording (bytes) -> packed file; the venue is recognised from its first lines
    text = lobpack.unpack(data)        # the same bytes back
    arrays = lobpack.load(data)        # numbers for analysis, without making text

A venue is a subclass of lobpack.LevelFeed (price levels) or lobpack.OrderFeed (single orders) registered with @lobpack.register; see
lobpack/lob.py. Built in: coinbase (level2), bybit (orderbook.N), kraken (level3). lobpack.obf6 is the price-level block format underneath.
Command line: lobpack pack | unpack | info | pack-dir | unpack-dir | venues"""
__version__ = "0.29.0"
from .lob import (pack, unpack, load, meta, register, Feed, LevelFeed, OrderFeed, LevelMessage, OrderMessage, OrderEvent, Record,
                  OrderBook, REGISTRY, ADD, DELETE, MODIFY, ENTRY)
from . import venues      # noqa: F401  registers the built-in venues
from .frames import write, read, read_pandas, read_polars, scan_polars, schema
