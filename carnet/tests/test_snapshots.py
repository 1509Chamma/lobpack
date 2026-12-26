"""The snapshots layout: tables whose every message is a whole snapshot of the book come back exactly, whichever way each
block was stored; files from older versions are untouched by it, and readers that do not know it refuse it."""
import os, struct
import numpy as np, pytest
import carnet
from carnet import level_blocks, snapshots, frames

HERE = os.path.dirname(os.path.abspath(__file__))
COLS = ('ts_recv', 'ts_exch', 'msg', 'side', 'price', 'size')


def table(snaps, t0=10**18, step=10**9):
    """[(bids {price: size}, asks {price: size}), ...] -> a whole-snapshot table, one message per snapshot, step ns apart"""
    rows = []
    for m, (b, a) in enumerate(snaps):
        t = t0 + m * step
        rows += [(t, t - 5000, m, 1, p, b[p]) for p in sorted(b, reverse=True)] + [(t, t - 5000, m, -1, p, a[p]) for p in sorted(a)]
    x = np.array(rows, np.int64); c = {k: x[:, i] for i, k in enumerate(COLS)}; c['side'] = c['side'].astype(np.int8)
    return c


def walk(n, depth, changes, seed=0, window=None):
    """a random book of `depth` levels a side, `changes` sizes changed between snapshots and the best price moving now and then;
    window: keep only the top levels of each snapshot"""
    r = np.random.default_rng(seed); b = {1000 - i: int(r.integers(1, 99)) for i in range(depth)}; a = {1001 + i: int(r.integers(1, 99)) for i in range(depth)}
    out = []
    for _ in range(n):
        for _ in range(changes):
            d = b if r.random() < 0.5 else a; d[list(d)[r.integers(len(d))]] = int(r.integers(1, 99))
        if r.random() < 0.1 and len(b) > 3: b.pop(max(b))                                   # the best bid is taken
        if r.random() < 0.1: a[min(a) - 1 if min(a) - 1 > max(b) else min(a)] = int(r.integers(1, 99))
        if r.random() < 0.05 and len(a) > 3: a.pop(sorted(a)[2])                             # a level inside the book is emptied
        out.append(({p: b[p] for p in sorted(b, reverse=True)[:window]}, {p: a[p] for p in sorted(a)[:window]}))
    return out


def same(c, back):
    for k in c: assert np.array_equal(np.asarray(c[k]), back[k]) and np.asarray(c[k]).dtype == back[k].dtype, k


def kinds(buf): return [fl >> 17 & 1 for _, _, fl in level_blocks.read(buf, flat=False, changes=True)['blocks']]


def model_changes(snaps):
    """the change rule, as plainly as possible: what each message stores in a changes block that starts at the first snapshot"""
    out = []; prev = ({}, {})
    for s in snaps:
        m = []
        for side in (0, 1):
            old, new = prev[side], s[side]; ch = {p: q for p, q in new.items() if old.get(p) != q}; ch.update({p: 0 for p in old if p not in new})
            m.append({p: ch[p] for p in sorted(ch, reverse=side == 0)})
        out.append(m); prev = s
    return out


def test_round_trip_and_change_rule():
    """deep book, few changes: the blocks are stored as changes, the stored rows follow the rule exactly, and the table comes back"""
    sn = walk(1500, 40, 3, window=30); c = table(sn); b = carnet.write(c, layout='snapshots')
    assert frames.meta(b)['layout'] == 'snapshots' and kinds(b) == [1, 1, 1]
    same(c, carnet.read(b)); assert len(b) < 0.8 * len(carnet.write(c, layout='levels'))
    g = level_blocks.read(b, flat=False, changes=True); ms, r0 = g['blocks'][0][0], 0      # the first block's stored rows against the model
    rows = model_changes(sn[:ms]); P = g['price'].astype(np.int64)
    for i, (bd, ad) in enumerate(rows):
        assert (g['n_bids'][i], g['n_asks'][i]) == (len(bd), len(ad))
        for d in (bd, ad):
            for p, q in d.items(): assert (P[r0], g['size'][r0]) == (p, q); r0 += 1
    # decimals, another dtype and an extra column come back too
    d = dict(c); d['price'] = c['price'] / 100; d['size'] = (c['size'] / 1000).astype(np.float32); d['venue_seq'] = np.arange(len(c['price']))
    same(d, carnet.read(carnet.write(d, layout='snapshots')))
    p = pytest.importorskip('pandas'); df = p.DataFrame(d); assert carnet.read_pandas(carnet.write(df, layout='snapshots')).equals(df)


def test_mixed_file():
    """a block where changes are smaller next to one where whole snapshots are, then one with a size of 0 (always whole)"""
    deep = walk(600, 40, 2, seed=1, window=40); churn = walk(600, 3, 50, seed=2, window=3)
    zero = walk(300, 20, 2, seed=3); zero[5][0][max(zero[5][0])] = 0
    c = table(deep + churn + zero); b = carnet.write(c, layout='snapshots')
    assert kinds(b) == [1, 0, 0]
    same(c, carnet.read(b))
    same({k: c[k] for k in ('price', 'msg')}, carnet.read(b, ['price', 'msg']))
    pl = pytest.importorskip('polars'); assert carnet.read_polars(b).equals(pl.DataFrame(c))


def test_from_recordings():
    """snapshots taken from the shipped Coinbase and Bybit recordings (each message replayed, the book sampled after it)"""
    for name in ('synth_coinbase.jsonl', 'synth_bybit.jsonl'):
        d = carnet.load(carnet.pack(open(os.path.join(HERE, name), 'rb').read())); J = np.r_[0, np.cumsum(d['n_bids'].astype(np.int64) + d['n_asks'])]
        book = ({}, {}); sn = []
        for m in range(len(d['recv_ns'])):
            for j in range(J[m], J[m + 1]):
                s = 0 if d['side'][j] else 1; p = int(d['price'][j]); q = int(d['size'][j])
                if q: book[s][p] = q
                else: book[s].pop(p, None)
            sn.append(book)
            book = (dict(book[0]), dict(book[1]))
        for depth in (10, 50, None):
            w = [({p: s[0][p] for p in sorted(s[0], reverse=True)[:depth]}, {p: s[1][p] for p in sorted(s[1])[:depth]}) for s in sn]
            if depth is None: w = w[::10]                    # full depth: every tenth message (the Coinbase book is 25,000 levels deep)
            c = table(w, step=50 * 10**6); b = carnet.write(c, layout='snapshots'); same(c, carnet.read(b))
            assert len(b) <= len(carnet.write(c, layout='levels')) + 8


def test_c_merges_against_the_model():
    """the C change coder and rebuilder against the plain model, on random books with empty messages and block starts"""
    r = np.random.default_rng(5)
    for t in range(30):
        sn = walk(int(r.integers(1, 60)), int(r.integers(1, 12)), int(r.integers(0, 6)), seed=t, window=int(r.integers(1, 10)))
        if t % 3 == 0: sn = [sn[0]] * 4 + sn                      # unchanged snapshots: empty change messages
        c = table(sn); msg = c['msg']; isb = c['side'] == 1; M = len(sn)
        nb = np.bincount(msg, isb, M).astype(np.int64); na = np.bincount(msg, minlength=M) - nb
        blk = np.arange(M) // max(1, M // 3)                       # a few blocks, each starting again from an empty book
        cnb, cna, cP, cQ = snapshots.to_changes(nb, na, c['price'], c['size'], blk)
        J = np.r_[0, np.cumsum(cnb + cna)]
        for k in np.unique(blk):
            ix = np.flatnonzero(blk == k); exp = model_changes(sn[ix[0]:ix[-1] + 1])
            for i, (bd, ad) in zip(ix, exp):
                assert list(zip(cP[J[i]:J[i] + cnb[i]], cQ[J[i]:J[i] + cnb[i]])) == list(bd.items())
                assert list(zip(cP[J[i] + cnb[i]:J[i + 1]], cQ[J[i] + cnb[i]:J[i + 1]])) == list(ad.items())
            a, e = J[ix[0]], J[ix[-1] + 1]; onb, ona, oP, oQ = snapshots.from_changes(cnb[ix], cna[ix], cP[a:e], cQ[a:e], 10**9)
            w0 = np.r_[0, np.cumsum(nb + na)]
            assert np.array_equal(onb, nb[ix]) and np.array_equal(ona, na[ix])
            assert np.array_equal(oP, c['price'][w0[ix[0]]:w0[ix[-1] + 1]]) and np.array_equal(oQ, c['size'][w0[ix[0]]:w0[ix[-1] + 1]])
    with pytest.raises(ValueError):          # a rebuild that would make more rows than allowed is refused
        snapshots.from_changes([2], [0], [10, 9], [1, 1], 1)
    with pytest.raises(ValueError):          # rows out of book order (a damaged block)
        snapshots.from_changes([2], [0], [9, 10], [1, 1], 10)


def test_readers_that_do_not_know_the_layout_refuse_it():
    c = table(walk(700, 30, 2, window=30)); b = carnet.write(c, layout='snapshots'); assert 1 in kinds(b)
    with pytest.raises(ValueError, match='changes between snapshots'):      # the codec alone refuses a changes block ...
        level_blocks.read(b)
    with pytest.raises(ValueError, match='changes between snapshots'):      # ... and so does a levels reader given one
        carnet.read(relabel(b, 'levels'))
    with pytest.raises(ValueError, match='does not know'):                  # a layout from a later version
        carnet.read(relabel(b, 'snapshots2'))


def relabel(buf, layout):
    """the same file with its description saying another layout"""
    secs = level_blocks.sections(buf); m = frames._meta_of(secs); m['layout'] = layout
    e, o, end = level_blocks._index(buf); tag, payload = frames._meta_section(m)
    return bytes(buf[:end]) + b''.join(level_blocks._section(t, p) for t, p in secs.items() if t != b'MTZ1') + level_blocks._section(tag, payload)


def test_not_snapshots_falls_back():
    """a table that is not in book order cannot be snapshots: it is stored as level updates, and says so"""
    c = table(walk(50, 5, 2)); o = np.arange(len(c['price'])); o[[0, 1]] = o[[1, 0]]
    d = {k: v[o] for k, v in c.items()}; d['ts_recv'] = c['ts_recv']; d['ts_exch'] = c['ts_exch']; d['msg'] = c['msg']
    b = carnet.write(d, layout='snapshots'); m = frames.meta(b)
    assert m['layout'] == 'levels' and 'best first' in m['note']; same(d, carnet.read(b))
    with pytest.raises(ValueError): carnet.write(d, layout='snapshot')


def test_old_files_unchanged_by_the_new_code():
    """a levels file written now has no changes blocks and reads exactly as before"""
    c = table(walk(300, 10, 2)); b = carnet.write(c, layout='levels')
    assert kinds(b) == [0] and frames.meta(b)['layout'] == 'levels'; same(c, carnet.read(b))
    assert struct.unpack_from('<I', b, 56 + level_blocks._index(b)[1])[0] >> 17 & 1 == 0


def test_merges_refuse_counts_of_different_lengths():
    """the C merges read na[m] for every m < len(nb): one ask count per bid count is checked before they run"""
    with pytest.raises(ValueError): snapshots.to_changes([1, 1], [0], [10, 10], [1, 1], [0, 0])
    with pytest.raises(ValueError): snapshots.from_changes([1, 1], [0], [10, 10], [1, 1], 10)


def test_codec_scan_takes_change_blocks_only_when_asked():
    """flag bit 17 is accepted only by the scan that callers rebuilding snapshots use; level_blocks.read refuses it otherwise"""
    sn = walk(400, 30, 2, window=20); b = carnet.write(table(sn), layout='snapshots'); assert 1 in kinds(b)
    with pytest.raises(ValueError): level_blocks.read(b, flat=False)
    e, o, _ = level_blocks._index(b); i = kinds(b).index(1); o += sum(ln for _, ln, _, _ in e[:i]); _, nbytes, rows, _ = e[i]
    block = np.frombuffer(b, np.uint8).ctypes.data + o; P = np.empty(rows, np.int32); Q = np.empty(rows, np.int64)
    out = [None, None, None, P.ctypes.data, Q.ctypes.data, None, None, None, None]
    assert level_blocks.L.carnet_scan(block, nbytes, *out) == -1 and level_blocks.L.carnet_scan_changes(block, nbytes, *out) == rows


def test_info_describes_snapshots_files():
    """`carnet info` reads a snapshots file: it names the layout, counts the blocks stored as changes and gives the last
    message's time (reading blocks of changes used to raise, so `carnet info` failed on every such file)"""
    from carnet.fileinfo import describe
    c = table(walk(1500, 40, 3, window=30)); b = carnet.write(c, layout='snapshots'); out = '\n'.join(describe(b))
    assert 'layout snapshots, %s rows, 6 columns' % format(len(c['price']), ',') in out and '0.29.0 or later' in out
    assert 'blocks stored as changes between snapshots: 3 of 3' in out and '1,500 messages' in out
    assert 'to 2001-09-09 02:11:39 UTC' in out
    deep = walk(600, 40, 2, seed=1, window=40); churn = walk(600, 3, 50, seed=2, window=3)
    b = carnet.write(table(deep + churn), layout='snapshots'); out = '\n'.join(describe(b))
    assert kinds(b) == [1, 0] and 'blocks stored as changes between snapshots: 1 of 2' in out


def test_time_and_row_ranges():
    """read(start=, end=, rows=) on a snapshots file is the slice of a whole read (ts_recv is its time column)"""
    c = table(walk(300, 10, 3)); b = carnet.write(c, layout='snapshots'); t = c['ts_recv']; s0, s1 = int(t[100]), int(t[900])
    m = (t >= s0) & (t < s1)
    same({k: v[m] for k, v in c.items()}, carnet.read(b, start=s0, end=s1))
    same({k: v[5:50] for k, v in c.items()}, carnet.read(b, rows=(5, 50)))
