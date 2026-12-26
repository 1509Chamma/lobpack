"""carnet: compact, lossless storage for limit order book recordings.

    import carnet
    data = carnet.pack(text)          # a recording (bytes) -> packed file; the venue is recognised from its first lines
    text = carnet.unpack(data)        # the same bytes back
    arrays = carnet.load(data)        # numbers for analysis, without making text

A venue is a subclass of carnet.LevelFeed (price levels) or carnet.OrderFeed (single orders) registered with @carnet.register; see
carnet/lob.py. Built in: coinbase (level2), bybit (orderbook.N), kraken (level3). carnet.level_blocks is the price-level block format underneath.
Command line: carnet pack | unpack | info | pack-dir | unpack-dir | venues"""
__version__ = "0.29.0"
from .lob import (pack, unpack, load, meta, register, Feed, LevelFeed, OrderFeed, LevelMessage, OrderMessage, OrderEvent, Record,
                  OrderBook, REGISTRY, ADD, DELETE, MODIFY, ENTRY)
from . import venues      # noqa: F401  registers the built-in venues
from .frames import write, read, read_pandas, read_polars, scan_polars, schema


def cpu_features():
    """Which build of the C core this process uses, and what the processor offers.

    On x86-64 carnet carries a baseline copy and an x86-64-v3 copy (AVX2, BMI1, BMI2, LZCNT, POPCNT) of its C code and loads
    the second where the processor has all of them. Both write the same bytes. ``CARNET_CPU=baseline`` in the environment,
    set before carnet is imported, forces the baseline copy; ``CARNET_CPU=x86-64-v3`` insists on the other. Benchmarks
    should record this, since the two copies differ in speed.

    Returns
    -------
    dict
        ``build``
            The copy in use: ``'baseline'``, ``'x86-64-v3'``, or ``'native'`` for a ``CARNET_NATIVE=1`` build.
        ``avx2_code``, ``bmi2_code``
            Whether that copy has the AVX2 paths and BMI2 instructions compiled in.
        ``ordc_pdep``
            Whether the per-order codec uses BMI2's pdep (switched off on AMD Zen 1 and 2, where it is slow).
        ``avx2``, ``bmi1``, ``bmi2``, ``lzcnt``, ``popcnt``, ``os_avx``
            What the processor offers (``os_avx``: the operating system enables AVX).
        ``x86_64``, ``x86_64_v3``, ``slow_pdep``
            Whether the processor is x86-64, can run the x86-64-v3 copy, and has a slow pdep.
        ``choice``
            The value of ``CARNET_CPU`` (``'auto'`` when unset).

    Examples
    --------
    >>> carnet.cpu_features()["build"]  # doctest: +SKIP
    'x86-64-v3'
    """
    from . import _cpu, level_blocks
    from .experimental import ordc
    return _cpu.describe(level_blocks.L, ordc.L)
