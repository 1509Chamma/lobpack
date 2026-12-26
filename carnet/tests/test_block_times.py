"""The times of a block: long silences, missing exchange times, choice of low bits."""

import numpy as np
import pytest

import carnet
from carnet import block_times, level_blocks

HOUR = 3600 * 10**9  # nanoseconds
START = 10**18
MESSAGES = 2000


@pytest.fixture
def recv_ns():
    return START + np.arange(MESSAGES) * 10_000_000


def level_table(recv_ns, exch_ns):
    """A table with one bid and one ask in every message."""
    n = len(recv_ns)
    return dict(
        ts_recv=np.repeat(recv_ns, 2),
        ts_exch=np.repeat(exch_ns, 2),
        msg=np.repeat(np.arange(n), 2),
        side=np.tile(np.array([1, -1], np.int8), n),
        price=np.tile([100.0, 100.01], n),
        size=np.ones(2 * n),
    )


def assert_comes_back(table):
    back = carnet.read(carnet.write(table))
    for name in table:
        assert np.array_equal(back[name], table[name]), name


def times_after_one_block(recv_ns, exch_us):
    """Write all messages into one block, however long, and read their times back."""
    n = len(recv_ns)
    one_each = np.ones(n, np.int64)
    file = level_blocks.write(
        recv_ns,
        exch_us,
        one_each,
        one_each,
        np.tile([10000, 10001], n),
        np.ones(2 * n, np.int64),
        chunk_s=10**6,
    )
    back = level_blocks.read(file, flat=False)
    return back['recv_ns'], back['exch_us']


def test_a_message_without_an_exchange_time(recv_ns):
    exch_ns = recv_ns - 5000
    exch_ns[70] = 0
    assert_comes_back(level_table(recv_ns, exch_ns))


def test_an_exchange_time_two_hours_early(recv_ns):
    exch_ns = recv_ns - 5000
    exch_ns[70] -= 2 * HOUR
    assert_comes_back(level_table(recv_ns, exch_ns))


@pytest.mark.parametrize(
    'silence', [HOUR, 71 * HOUR // 60, 72 * HOUR // 60, 5 * HOUR, 48 * HOUR]
)
def test_a_silence_inside_a_block(recv_ns, silence):
    recv_ns[MESSAGES // 2 :] += silence
    exch_us = recv_ns // 1000 - 7
    back_recv, back_exch = times_after_one_block(recv_ns, exch_us)
    assert np.array_equal(back_recv, recv_ns)
    assert np.array_equal(back_exch, exch_us)


def test_a_gap_too_long_for_the_format_is_refused():
    recv_ns = np.array([0, 1000, 1000 * (2**52 + 5)])
    with pytest.raises(ValueError, match='time gaps too large'):
        block_times.encode(recv_ns, recv_ns // 1000)


def test_the_split_keeps_every_high_part_inside_an_escape():
    values = np.zeros(1000, np.int64)
    values[500] = 2**40  # nothing but one long gap: no low bits would be smallest
    assert block_times.cheapest_split(values).low_bits == 0
    split = block_times.cheapest_split(values, block_times._fewest_low_bits(values))
    assert values.max() >> split.low_bits < 2**block_times.ESCAPE_BITS


def test_noisy_numbers_keep_their_low_bits_apart():
    noise = np.random.default_rng(1).integers(0, 2**14, 5000)
    # 14 random bits, of which at most 8 fit into the high byte
    assert block_times.cheapest_split(noise).low_bits >= 6
