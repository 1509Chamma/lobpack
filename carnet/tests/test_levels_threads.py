"""Reading a price-level or snapshots table decodes its blocks on as many threads as CARNET_THREADS allows, and the table that
comes back does not depend on that number."""
import numpy as np
import pytest
import carnet
from carnet import frames, level_blocks
from carnet.tests.test_snapshots import table, walk, kinds

THREAD_COUNTS = ('1', '2', '4', '8', '64')      # 8 threads each get a block of their own; 64 is more than there are blocks
SPACING_NS = 4 * 10**9      # messages 4 s apart, so 1500 of them span 6000 s: ten blocks of 600 s
MESSAGES = 1500


def levels_table(seed=7):
    """a synthetic levels table of several blocks, each message in book order"""
    return table(walk(MESSAGES, 12, 4, seed=seed, window=10), step=SPACING_NS)


def shuffled_within_messages(c, seed=3):
    """the same rows with the rows of each message in another order, as a feed lists them"""
    rng = np.random.default_rng(seed); order = np.arange(len(c['msg']))
    for m in np.unique(c['msg']):
        i = np.flatnonzero(c['msg'] == m); order[i] = rng.permutation(i)
    return {k: v[order] for k, v in c.items()}


@pytest.fixture(autouse=True)
def threaded_whatever_the_size(monkeypatch):
    """the tables here are small, so lower the size from which a read uses threads"""
    monkeypatch.setattr(frames, 'LEVELS_THREADS_MIN_ROWS', 1)


def read_with(monkeypatch, buf, threads, *args):
    monkeypatch.setenv('CARNET_THREADS', threads)
    return carnet.read(buf, *args)


def assert_same_for_every_thread_count(monkeypatch, buf, c, *args):
    """carnet.read gives exactly c (column by column, dtype by dtype) on every number of threads in THREAD_COUNTS"""
    for th in THREAD_COUNTS:
        back = read_with(monkeypatch, buf, th, *args)
        assert set(back) == set(c), th
        for k in c: assert np.array_equal(back[k], c[k]) and back[k].dtype == c[k].dtype, (th, k)


def test_levels_blocks_read_the_same_on_every_thread_count(monkeypatch):
    c = levels_table(); b = carnet.write(c, layout='levels')
    assert len(level_blocks._index(b, True)[0]) > 8 and b'ORD1' not in level_blocks.sections(b)
    assert_same_for_every_thread_count(monkeypatch, b, c)


def test_snapshots_blocks_stored_as_changes_read_the_same(monkeypatch):
    c = table(walk(MESSAGES, 40, 3, window=30), step=SPACING_NS); b = carnet.write(c, layout='snapshots')
    assert len(kinds(b)) > 8 and set(kinds(b)) == {1}
    assert_same_for_every_thread_count(monkeypatch, b, c)


def test_feed_order_rows_read_the_same(monkeypatch):
    c = shuffled_within_messages(levels_table()); b = carnet.write(c, layout='levels')
    assert len(level_blocks._index(b, True)[0]) > 8 and b'ORD1' in level_blocks.sections(b)
    assert_same_for_every_thread_count(monkeypatch, b, c)


def test_a_subset_of_columns_reads_the_same(monkeypatch):
    c = levels_table(); b = carnet.write(c, layout='levels'); cols = ['price', 'side', 'ts_recv']
    assert_same_for_every_thread_count(monkeypatch, b, {k: c[k] for k in cols}, cols)


def test_a_single_block_reads_correctly_with_several_threads(monkeypatch):
    c = table(walk(100, 12, 4, seed=5, window=10)); b = carnet.write(c, layout='levels')
    assert len(level_blocks._index(b, True)[0]) == 1
    assert_same_for_every_thread_count(monkeypatch, b, c)


def test_blocks_are_decoded_on_a_pool_only_for_big_files_and_several_threads(monkeypatch):
    c = levels_table(); b = carnet.write(c, layout='levels'); sizes = []; real = level_blocks.ThreadPoolExecutor
    def pool(n): sizes.append(n); return real(n)
    monkeypatch.setattr(level_blocks, 'ThreadPoolExecutor', pool)
    read_with(monkeypatch, b, '1'); assert sizes == []                                    # one thread allowed
    monkeypatch.setattr(frames, 'LEVELS_THREADS_MIN_ROWS', len(c['price']) + 1)
    read_with(monkeypatch, b, '2'); assert sizes == []                                    # file below the size limit
    monkeypatch.setattr(frames, 'LEVELS_THREADS_MIN_ROWS', len(c['price']))
    read_with(monkeypatch, b, '2'); assert sizes == [2]                                   # at the limit
