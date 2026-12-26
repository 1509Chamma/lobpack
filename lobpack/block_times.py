"""How a price-level block stores the times of its messages (docs/SPEC.md, section 5).

Every message has a receive time in nanoseconds and an exchange time in microseconds. A
block stores two small numbers a message instead of the two times:

gap
    how long after the previous message it was received
delay
    how long after its exchange time it was received, or the step of the exchange time
    from the previous message if that takes less room

The smallest gap and the smallest delay of the block are kept in its header and taken
off, so both numbers start at 0. Each is then split in two:

low bits
    close to random, so they are stored as they are, next to the nanoseconds
high part
    small and often the same, so it gets one byte, which compresses well. The byte 255
    (an escape) says that the high part does not fit in a byte and is stored in a list
    of 32-bit numbers
"""

from typing import NamedTuple

import numpy as np

NANOSECOND_BITS = 10  # the part of a receive time below a microsecond, 0 to 999
MAX_LOW_BITS = 20  # the most low bits the format allows for one number
ESCAPE = 255  # the byte that says: this high part is in the list of escapes
ESCAPE_BITS = 32  # the size of a high part in that list
ESCAPE_COST = 8 + ESCAPE_BITS  # bits
# In microseconds. The first delay is stored with its sign, which takes one more bit.
MAX_FIRST_DELAY = 2**50
STEPS_FLAG = 1 << 18  # block flag: exchange times are stored as steps
STEPS_IN_MILLISECONDS_FLAG = 1 << 19


class Split(NamedTuple):
    """Where to cut numbers into low bits and high part, and the bits that takes."""

    low_bits: int
    cost: float


class Column(NamedTuple):
    """One of the two numbers of every message, ready to be cut in two."""

    values: np.ndarray  # the smallest is already taken off
    smallest: int
    split: Split

    @property
    def low(self):
        """The low bits of every number."""
        return self.values & ((1 << self.split.low_bits) - 1)

    @property
    def high(self):
        """The high part of every number."""
        return self.values >> self.split.low_bits


class EncodedTimes(NamedTuple):
    """The times of a block, ready to be stored.

    These are the fields for its header, three finished streams and the low bits, which
    the caller packs.

    ``low_bits`` holds one number a message: its nanoseconds, then the low bits of its
    gap, then those of its delay. ``unit`` is the microseconds in one unit of the gaps
    and delays, 1 or 1000.
    """

    first_us: int
    smallest_gap: int
    smallest_delay: int
    unit: int
    flags: int
    gap_high: bytes
    delay_high: bytes
    escapes: bytes
    low_bits: np.ndarray
    low_bits_width: int


def _whole_milliseconds(microseconds):
    return not (microseconds % 1000).any()


def _fewest_low_bits(values):
    """The low bits that must be split off so that every high part fits into an escape.

    An escape holds numbers below 2**32, which is 71 minutes in microseconds. After a
    longer silence some low bits have to go, even if fewer would make the column
    smaller.
    """
    return max(0, int(values.max()).bit_length() - ESCAPE_BITS)


def _fits(values):
    """Whether the format can hold these numbers: an escape and the most low bits."""
    return _fewest_low_bits(values) <= MAX_LOW_BITS


def _checked(values):
    if not _fits(values):
        raise ValueError('time gaps too large')
    return values


def _column(values, smallest):
    return Column(values, smallest, cheapest_split(values, _fewest_low_bits(values)))


def _gaps(recv_us, unit):
    """The time since the previous message.

    The first message has none. It gets the smallest gap, which is stored as 0.
    """
    gaps = np.diff(recv_us, prepend=recv_us[0]) // unit
    smallest = int(gaps[1:].min()) if len(gaps) > 1 else 0
    gaps[0] = smallest
    return _column(_checked(gaps - smallest), smallest)


def _delays(recv_us, exch_us, unit):
    """The time from the exchange to us."""
    delays = (recv_us - exch_us) // unit
    smallest = int(delays.min())
    return _column(_checked(delays - smallest), smallest)


def _exchange_steps(recv_us, exch_us):
    """The step of each exchange time from the one before, and the flags for them.

    The steps are None if one is too long for the format. The first message has no step.
    Its place holds its delay instead, which may be negative and is stored as an
    unsigned number: twice the delay, or for a negative one twice its size less one.
    """
    in_milliseconds = _whole_milliseconds(exch_us)
    steps = np.diff(exch_us) // (1000 if in_milliseconds else 1)
    smallest = int(steps.min())
    first_delay = int(recv_us[0] - exch_us[0])
    values = np.r_[0, steps - smallest]
    if abs(first_delay) >= MAX_FIRST_DELAY:
        return None, 0
    values[0] = 2 * first_delay if first_delay >= 0 else -2 * first_delay - 1
    if not _fits(values):
        return None, 0
    flags = STEPS_FLAG | (STEPS_IN_MILLISECONDS_FLAG if in_milliseconds else 0)
    return _column(values, smallest), flags


def _high_bytes(high):
    return np.minimum(high, ESCAPE).astype(np.uint8).tobytes()


def _escapes(gap_high, delay_high):
    """The high parts that do not fit in a byte: for each message gap, then delay."""
    both = np.column_stack([gap_high, delay_high]).ravel()
    return both[both >= ESCAPE].astype('<u4').tobytes()


def cheapest_split(values, fewest=0):
    """Find the number of low bits, at least ``fewest``, that makes a column smallest.

    The estimate: low bits cost what they are, high parts their entropy (what a good
    coder needs for them) and escapes their full size.
    """
    best = None
    for low_bits in range(fewest, MAX_LOW_BITS + 1):
        high = values >> low_bits
        counts = np.bincount(np.minimum(high, ESCAPE), minlength=ESCAPE + 1)
        share = counts[counts > 0] / len(values)
        entropy = -float((share * np.log2(share)).sum())
        n_escapes = int((high >= ESCAPE).sum())
        cost = len(values) * (low_bits + entropy) + ESCAPE_COST * n_escapes
        # A tie goes to fewer low bits, whatever the rounding.
        if best is None or cost < best.cost - 1e-9:
            best = Split(low_bits, cost)
    return best


def encode(recv_ns, exch_us, steps=None):
    """Turn the times of a block's messages into the streams that store them.

    Parameters
    ----------
    recv_ns, exch_us : ndarray of int64, one per message
        Receive times in nanoseconds and exchange times in microseconds.
    steps : bool, optional
        Store exchange times as steps (True) or as delays (False). By default the
        smaller of the two.

    Returns
    -------
    EncodedTimes

    Raises
    ------
    ValueError
        If a gap or a delay is too long for the format (142 years in microseconds).
    """
    recv_us = recv_ns // 1000
    unit = 1000 if _whole_milliseconds(recv_us) and _whole_milliseconds(exch_us) else 1
    gaps = _gaps(recv_us, unit)
    delays = _delays(recv_us, exch_us, unit)
    flags = 0
    if steps is not False and len(recv_us) > 1:
        exchange_steps, steps_flags = _exchange_steps(recv_us, exch_us)
        if exchange_steps is not None:
            if steps or exchange_steps.split.cost < delays.split.cost:
                delays, flags = exchange_steps, steps_flags

    gap_bits, delay_bits = gaps.split.low_bits, delays.split.low_bits
    nanoseconds = recv_ns - recv_us * 1000
    return EncodedTimes(
        first_us=int(recv_us[0]),
        smallest_gap=gaps.smallest,
        smallest_delay=delays.smallest,
        unit=unit,
        flags=flags | gap_bits | delay_bits << 8,
        gap_high=_high_bytes(gaps.high),
        delay_high=_high_bytes(delays.high),
        escapes=_escapes(gaps.high, delays.high),
        low_bits=nanoseconds
        | gaps.low << NANOSECOND_BITS
        | delays.low << (NANOSECOND_BITS + gap_bits),
        low_bits_width=NANOSECOND_BITS + gap_bits + delay_bits,
    )
