"""The built-in venues. Each module defines one Feed subclass and registers it; importing this package registers them all."""
from . import coinbase, bybit, kraken     # noqa: F401
