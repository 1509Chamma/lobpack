"""Store the times of the messages in a price-level block.

A price-level file is cut into blocks, and each block stores the times of its messages
on its own. Every message has two times. Its *receive time* is when it reached the
recorder, in nanoseconds. Its *exchange time* is what the exchange wrote into it, in
microseconds.

Times are large numbers that differ for every message, so a block does not store them
as they are. It stores two small numbers for each message instead:

- The *gap*: how long after the message before it this one was received.
- The *delay*: how long after its exchange time it was received.

**Low bits and high part.** The last digits of a gap are close to random, and nothing
can compress them. Its first digits are small numbers that come back again and again,
and they compress well. So every number is cut in two, in binary. Its last few digits
are its *low bits*, which are stored as they are. The rest is its *high part*, which
gets a byte of its own. With 4 low bits, a gap of 1,300 microseconds is cut like this:

    1300 = 81 * 2**4 + 4        high part 81, low bits 4

**Escapes.** One byte holds the high parts 0 to 254. The value 255 is an *escape*: it
says that the high part is larger and is found in a list of 32-bit numbers.

**Where to cut.** `cheapest_split` tries every number of low bits and keeps the one that
makes the block smallest. Before that, the smallest gap of the block is taken off all
gaps and the smallest delay off all delays. The header of the block keeps both, so that
a reader can add them back.

**Steps.** Some exchanges use a coarse clock. The *step* from one exchange time to the
next then takes less room than the delay, and the block stores steps instead of delays.

The exact place of every bit is in docs/SPEC.md, section 5.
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
    """Where to cut a column of numbers into low bits and high parts.

    The low bits of a number are its last binary digits, which are stored as they are.
    The high part is the rest, which is stored in one byte and compresses well.

    Attributes
    ----------
    low_bits : int
        How many binary digits of every number are low bits, 0 to 20.
    cost : float
        How much room the whole column then takes, in bits. This is an estimate.

    Examples
    --------
    With 4 low bits, 1300 has the high part 81 and the low bits 4:

    >>> 1300 >> 4, 1300 % 2**4
    (81, 4)
    """

    low_bits: int
    cost: float


class Column(NamedTuple):
    """The gaps, delays or steps of all messages of a block, and where to cut them.

    Attributes
    ----------
    values : ndarray of int64
        One number for each message. The smallest of the block is already taken off, so
        they start at 0.
    smallest : int
        What was taken off. A reader adds it back.
    split : Split
        Where every number is cut into low bits and high part.
    """

    values: np.ndarray
    smallest: int
    split: Split

    @property
    def low(self):
        """The low bits of every number: its last binary digits."""
        return self.values & ((1 << self.split.low_bits) - 1)

    @property
    def high(self):
        """The high part of every number: what is left without its low bits."""
        return self.values >> self.split.low_bits


class EncodedTimes(NamedTuple):
    """The times of a block in the form in which they are stored.

    A block stores a gap and a delay (or a step) for each message, both cut into low
    bits and a high part. The top of this module explains these words.

    Attributes
    ----------
    first_us : int
        Receive time of the first message, in microseconds.
    smallest_gap : int
        The smallest gap of the block, which was taken off all gaps. In units of `unit`.
    smallest_delay : int
        The smallest delay, which was taken off all delays. In units of `unit`. If the
        block stores steps, it is the smallest step, in milliseconds if the flag for
        that is set and else in microseconds.
    unit : int
        Microseconds in one unit of the gaps and delays: 1000 if all times of the block
        are whole milliseconds, else 1.
    flags : int
        Fields of the block's header. Bits 0 to 7 say how many low bits a gap has, bits
        8 to 15 how many a delay has. Bit 18 says that the block stores steps, bit 19
        that they are in milliseconds.
    gap_high, delay_high : bytes
        The high part of each gap and each delay, one byte for each message. The value
        255 says that the high part is in `escapes`.
    escapes : bytes
        The high parts of 255 and more as 32-bit little-endian numbers, message by
        message and the gap before the delay.
    low_bits : ndarray of int64
        One number for each message, which holds three things. From its lowest binary
        digit up: the nanoseconds of the receive time (10 digits), the low bits of the
        gap and the low bits of the delay. The caller packs them without space between.
    low_bits_width : int
        How many binary digits of each number in `low_bits` are in use.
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
    """Say whether all of these times are whole milliseconds."""
    return not (microseconds % 1000).any()


def _fewest_low_bits(values):
    """Count the low bits that every number needs so that its high part can be stored.

    The list of escapes holds high parts below 2**32, which is 71 minutes in
    microseconds. After a longer silence some low bits have to be cut off, even if fewer
    would make the block smaller.
    """
    return max(0, int(values.max()).bit_length() - ESCAPE_BITS)


def _fits(values):
    """Say whether the format can store these numbers, with 20 low bits at most."""
    return _fewest_low_bits(values) <= MAX_LOW_BITS


def _checked(values):
    """Return the numbers, or raise ValueError if the format cannot store them."""
    if not _fits(values):
        raise ValueError('time gaps too large')
    return values


def _column(values, smallest):
    """Find the best cut for these numbers and keep the three together."""
    return Column(values, smallest, cheapest_split(values, _fewest_low_bits(values)))


def _gaps(recv_us, unit):
    """Compute the time from each message to the next, in units of ``unit``.

    The first message has no gap. It gets the smallest one, which is stored as 0.
    """
    gaps = np.diff(recv_us, prepend=recv_us[0]) // unit
    smallest = int(gaps[1:].min()) if len(gaps) > 1 else 0
    gaps[0] = smallest
    return _column(_checked(gaps - smallest), smallest)


def _delays(recv_us, exch_us, unit):
    """Compute the time from exchange to recorder, in units of ``unit``."""
    delays = (recv_us - exch_us) // unit
    smallest = int(delays.min())
    return _column(_checked(delays - smallest), smallest)


def _exchange_steps(recv_us, exch_us):
    """Compute the step from each exchange time to the next, and the flags that say so.

    The first message has no step. Its place holds its delay in microseconds. A delay
    can be negative, so it is stored without a sign: d becomes 2 * d, and -d becomes
    2 * d - 1.

    Returns None instead of the steps if one of them is too long for the format.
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
    """Put each high part into a byte, or 255 if it does not fit."""
    return np.minimum(high, ESCAPE).astype(np.uint8).tobytes()


def _escapes(gap_high, delay_high):
    """List the high parts that do not fit into a byte, gap before delay."""
    both = np.column_stack([gap_high, delay_high]).ravel()
    return both[both >= ESCAPE].astype('<u4').tobytes()


def cheapest_split(values, fewest=0):
    """Find the number of low bits that makes a column of numbers smallest.

    The low bits of a number are its last binary digits. They are stored as they are,
    so each costs one bit. The rest of the number, its high part, is compressed. It
    costs its entropy, which is the least that a coder needs for numbers that are this
    common. A high part of 255 or more costs its full size.

    Parameters
    ----------
    values : ndarray of int64
        The numbers, none below 0.
    fewest : int, optional
        Cut off at least so many low bits.

    Returns
    -------
    Split
        The best number of low bits, and the bits that the column then takes.

    Examples
    --------
    Numbers with random last digits: 12 digits are random, and 5 of them are cut off.
    The other 7 fit into the byte of the high part.

    >>> random = np.random.default_rng(0).integers(0, 2**12, 1000)
    >>> cheapest_split(random).low_bits
    5

    Numbers that repeat compress well as they are, so nothing is cut off:

    >>> cheapest_split(np.array([0, 7, 7, 7, 0, 7])).low_bits
    0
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
    """Turn the times of a block's messages into the form in which they are stored.

    Parameters
    ----------
    recv_ns : ndarray of int64
        Receive time of each message, in nanoseconds.
    exch_us : ndarray of int64
        Exchange time of each message, in microseconds.
    steps : bool, optional
        True stores the step from each exchange time to the next, False stores the delay
        from exchange to recorder. By default the block takes whichever is smaller.

    Returns
    -------
    EncodedTimes
        The fields for the block's header and what goes into its streams.

    Raises
    ------
    ValueError
        If a gap or a delay is longer than the format can store, which is 142 years.

    Examples
    --------
    Three messages. The second came 1,300 microseconds after the first, the third 200
    microseconds later. Each took 1,000 microseconds from the exchange.

    >>> recv_ns = np.array([5_000_000_000, 5_001_300_000, 5_001_500_000])
    >>> times = encode(recv_ns, recv_ns // 1000 - 1000, steps=False)
    >>> times.first_us, times.smallest_gap, times.smallest_delay
    (5000000, 200, 1000)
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
