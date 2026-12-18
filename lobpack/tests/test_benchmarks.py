import io
import json
import os
import struct

import numpy as np
import pytest

import lobpack
import lobpack.benchmarks as lb
from lobpack.benchmarks.runner import _columns_equal


class Npz(lb.Format):
    """A format written by a user: numpy's own npz, to check that any class with write and read can take part."""
    name = 'npz'

    def write(self, table, kind):
        buf = io.BytesIO(); np.savez_compressed(buf, **table); return buf.getvalue()

    def read(self, data, kind):
        z = np.load(io.BytesIO(data)); return {k: z[k] for k in z.files}


def _itch_stream(events, locate=7, symbol=b'A       '):
    """Encode events as an ITCH 5.0 message stream (2-byte length, then the message), led by a stock directory message."""
    msgs = [b'R' + struct.pack('>HH', locate, 0) + bytes(6) + symbol]      # the symbol sits at offset 11
    for x in events:
        t = bytes([x['type']])
        head = t + struct.pack('>HH', locate, 0) + int(x['ts']).to_bytes(6, 'big') + struct.pack('>Q', int(x['ref']))
        if t in b'AF': body = bytes([x['side']]) + struct.pack('>I', x['shares']) + symbol + struct.pack('>I', x['price']) + (b'MPID' if t == b'F' else b'')
        elif t == b'E': body = struct.pack('>IQ', x['shares'], x['new_ref'])
        elif t == b'C': body = struct.pack('>IQ', x['shares'], x['new_ref']) + bytes([x['side']]) + struct.pack('>I', x['price'])
        elif t == b'X': body = struct.pack('>I', x['shares'])
        elif t == b'D': body = b''
        else: body = struct.pack('>QII', x['new_ref'], x['shares'], x['price'])
        msgs.append(head + body)
    return b''.join(len(m).to_bytes(2, 'big') + m for m in msgs)


def _feed(stream, locate, chunk):
    lib = lb.data._itch_library(); state = lib.itch_new(1); lib.itch_want(state, locate)
    try:
        for i in range(0, len(stream), chunk): assert lib.itch_feed(state, stream[i:i + chunk], len(stream[i:i + chunk])) == 0
        return lb.data._events_of(lib, state, locate), lib.itch_symbol(state, locate), lib.itch_count(state, locate)
    finally:
        lib.itch_free(state)


def test_suite_runs_and_checks_every_format():
    ds = lb.data.sample()
    res = lb.run([lb.Lobpack(), Npz()], ds, runs=1, memory=False)
    assert {r['format'] for r in res} == {'lobpack', 'npz'} and len(res) == 2 * len(ds)
    assert all(r['exact'] and r['bytes'] > 0 for r in res)
    assert 'lobpack' in lb.scoreboard(res) and 'npz' in lb.scoreboard(res)


def test_a_wrong_reader_is_caught():
    class Lossy(Npz):
        name = 'lossy'
        def read(self, data, kind):
            t = super().read(data, kind); k = next(iter(t)); t[k] = t[k].copy(); t[k][0] += 1; return t
    assert not any(r['exact'] for r in lb.run([Lossy()], lb.data.sample(), runs=1, memory=False))


def test_exactness_never_goes_through_a_float():
    ts = np.array([1_700_000_000_000_000_001], np.int64)
    assert not _columns_equal(ts, ts.astype(np.float64))              # the float rounds the last digit away
    assert not _columns_equal(np.array([2**64 - 1], np.uint64), np.array([-1], np.int64))
    assert _columns_equal(np.array([5, 7], np.uint32), np.array([5, 7], np.int64))
    assert _columns_equal(np.array([1.0, np.nan]), np.array([1.0, np.nan]))


def test_synthetic_levels_are_a_valid_feed_and_can_be_empty():
    t = lb.data.synthetic_levels(500)
    back = lobpack.read(lobpack.write(t, layout='levels'))
    assert all(np.array_equal(t[k], back[k]) for k in t)
    empty = lb.data.synthetic_levels(0)
    assert all(len(v) == 0 for v in empty.values())


def test_stock_choice_rule():
    counts = {1: 100, 2: 50, 3: 10, 4: 5, 5: 1}; symbols = {1: 'QQQ', 2: 'B', 3: 'A', 4: 'C', 5: 'D'}
    assert lb.data.choose_stocks(counts, symbols)[0] == 1
    assert lb.data.choose_stocks({}, {}) == []


def test_itch_reader_matches_the_shipped_sample():
    """the shipped events, encoded as ITCH and read back through the C reader in odd-sized chunks"""
    e = np.load(os.path.join(os.path.dirname(lobpack.__file__), 'tests', 'itch_A_3000.npy'))[:500]
    got, symbol, count = _feed(_itch_stream(e), 7, chunk=997)
    assert len(got) == 500 and symbol == b'A' and count == 500
    for k in ('ts', 'ref', 'new_ref', 'shares', 'price', 'type'): assert np.array_equal(got[k], e[k]), k


def test_itch_reader_survives_a_longest_message_split_across_feeds():
    """a 65,535-byte message split one byte at a time must neither overflow the carry buffer nor lose the next message"""
    e = np.load(os.path.join(os.path.dirname(lobpack.__file__), 'tests', 'itch_A_3000.npy'))[:3]
    long_msg = b'Z' + bytes(65534)      # an unknown type, skipped by the reader, at the longest possible length
    stream = _itch_stream(e[:1]) + len(long_msg).to_bytes(2, 'big') + long_msg + _itch_stream(e[1:])[len(_itch_stream(e[:0])):]
    got, _, _ = _feed(stream, 7, chunk=1)
    assert np.array_equal(got['ref'], e['ref'])


def test_profile_dir_and_config(tmp_path):
    t = lb.data.synthetic_levels(300); np.savez(tmp_path / 'mine.npz', **t)
    cfg_file = tmp_path / 'bench.toml'
    # paths as TOML literal strings ('...'): in "..." the backslashes of a Windows path would be read as escapes
    cfg_file.write_text(f'formats = ["lobpack", "tests.missing:Format"]\nruns = 1\nmemory = false\ndata = "files"\n'
                        f"profile_dir = '{tmp_path / 'prof'}'\n[[files]]\npath = '{tmp_path / 'mine.npz'}'\nkind = \"levels\"\n")
    cfg = lb.BenchmarkConfig.load(cfg_file)
    assert cfg.runs == 1 and cfg.data == 'files' and cfg.memory is False
    cfg.formats = ['lobpack']
    res = lb.run(cfg.build_formats(), cfg.build_datasets(), runs=cfg.runs, memory=cfg.memory, profile_dir=cfg.profile_dir)
    assert res[0]['dataset'] == 'mine' and res[0]['exact']
    assert (tmp_path / 'prof' / 'mine.lobpack.write.prof').exists() and (tmp_path / 'prof' / 'mine.lobpack.read.prof.txt').exists()
    assert json.loads((tmp_path / 'prof' / 'timings.json').read_text())['results'][0]['format'] == 'lobpack'


def test_config_rejects_unknown_settings(tmp_path):
    f = tmp_path / 'bad.toml'; f.write_text('rnus = 3\n')
    with pytest.raises(ValueError):
        lb.BenchmarkConfig.load(f)


def test_format_names_round_trip():
    for name in ('lobpack', 'parquet-zstd3', 'arrow-lz4', 'arrow-none', 'pcodec-l8'):
        assert lb.format_by_name(name).name == name
