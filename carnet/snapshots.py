"""Whole snapshots of the book stored as the changes between them (the `snapshots` layout of carnet.write).

Every message of such a table is a whole snapshot: every level of the top D (or of the whole book), bids best first, then asks
best first. The file holds the same ten-minute blocks of the price-level codec as the `levels` layout. Each block is written
both ways and the smaller is kept:

* whole: the snapshots as they are (flag bit 17 clear);
* changes: flag bit 17 set. The block's first message is its first snapshot whole (a key frame, so blocks stay independent)
  and every later message lists only the levels whose size changed since the snapshot before, with size 0 for a level that is
  no longer in the snapshot. Empty messages (nothing changed) are kept, so every snapshot keeps its times.

Deep levels mostly stay put between samples, so on Coinbase ETH full depth sampled every second the changes are a third of
the whole snapshots (bench/results/r84a_snapshot_layout.txt); at the top 10 nearly every level changes and whole blocks win.
A snapshot that lists a level with size 0 cannot be told from a removal, so a block holding one is always written whole.
The rule is specified in docs/SPEC.md section 3b; the merges themselves are `snap_diff` and `snap_rebuild` in level_blocks.c.

Examples
--------
>>> import numpy as np
>>> from carnet import snapshots
>>> nb, na = [1, 1], [1, 1]                        # two snapshots of one bid and one ask
>>> P, Q = [99, 101, 99, 101], [5, 7, 5, 8]        # only the ask's size changes
>>> cnb, cna, cP, cQ = snapshots.to_changes(nb, na, P, Q, blk=[0, 0])
>>> cnb.tolist(), cna.tolist(), cP.tolist(), cQ.tolist()
([1, 0], [1, 1], [99, 101, 101], [5, 7, 8])
>>> [x.tolist() for x in snapshots.from_changes(cnb, cna, cP, cQ, limit=4)]
[[1, 1], [1, 1], [99, 101, 99, 101], [5, 7, 5, 8]]
"""
import ctypes as ct
import struct

import numpy as np

from . import level_blocks

CHANGES = level_blocks.SNAPSHOT_CHANGES      # block flag: the block stores changes between snapshots (docs/SPEC.md section 3b)
BLOCK_SECONDS = 600                  # level_blocks.write's default block length: the change rows must restart at the same cuts
CHUNK_NS = BLOCK_SECONDS * 10**9
REBUILD_GROWTH = 2                   # when a rebuilt block outgrows its buffer, the buffer grows to this many times its size,
REBUILD_SLACK_ROWS = 1024            # plus this many rows (the first guess, one first snapshot per message, is rarely short)
NO_LIMIT = 1 << 62                   # read() without a row limit

L = level_blocks.L; _p = level_blocks.p_
L.snap_diff.restype = ct.c_long; L.snap_diff.argtypes = [ct.c_long] + [ct.c_void_p] * 9
L.snap_rebuild.restype = ct.c_long; L.snap_rebuild.argtypes = [ct.c_long] + [ct.c_void_p] * 4 + [ct.c_long] + [ct.c_void_p] * 4


# ------------------------------------------------------------------------------------------------ private helpers
def _counts_match(nb, na, P, Q):
    """True if there is one ask count per bid count and the counts add up to the rows (the C merges trust both)."""
    return len(nb) == len(na) and int(nb.sum(dtype=np.int64) + na.sum(dtype=np.int64)) == len(P) and len(Q) == len(P)


def _block_spans(buf):
    """(first receive time, offset, bytes, rows) of every block of a file just written."""
    entries, at, _ = level_blocks._index(buf, False); out = []
    for t, nbytes, rows, _ in entries: out.append((t, at, nbytes, rows)); at += nbytes
    return out


def _blocks_with_zero_sizes(nb, na, Q, blk):
    """For every block, True if one of its snapshots lists a level with size 0 (which a changes block would read as a removal)."""
    J = np.r_[0, np.cumsum(nb + na)]; cut = np.r_[0, np.flatnonzero(np.diff(blk)) + 1, len(blk)]
    zeros = np.r_[0, np.cumsum(Q == 0)]
    return (zeros[J[cut[1:]]] - zeros[J[cut[:-1]]]) > 0


def _marked_as_changes(block):
    """A block of the changes encode with flag bit 17 set."""
    x = bytearray(block); flags, = struct.unpack_from('<I', x, level_blocks.BLOCK_FLAGS_AT)
    struct.pack_into('<I', x, level_blocks.BLOCK_FLAGS_AT, flags | CHANGES)
    return bytes(x)


def _smaller_blocks(whole, chg, zero_sizes):
    """Per block, the smaller of the whole and the changes encode (a block with a size 0 level stays whole): [(time, bytes, rows)]."""
    bw, bc = _block_spans(whole), _block_spans(chg)
    if len(bw) != len(bc) or any(a[0] != b[0] for a, b in zip(bw, bc)): raise RuntimeError('internal error: block cuts differ')
    out = []
    for i, ((t, ow, lw, rw), (_, oc, lc, rc)) in enumerate(zip(bw, bc)):
        if lc < lw and not zero_sizes[i]: out.append((t, _marked_as_changes(chg[oc:oc + lc]), rc))
        else: out.append((t, whole[ow:ow + lw], rw))
    return out


def _container(blocks):
    """The file header, block index and blocks, as level_blocks.write lays them out."""
    head = level_blocks.FILE_MARKER + struct.pack('<I', len(blocks)) + b''.join(struct.pack('<qqqQ', t, len(x), r, level_blocks._xxh(x)) for t, x, r in blocks)
    return head + struct.pack('<Q', level_blocks._xxh(head)) + b''.join(x for _, x, _ in blocks)


def _first_guess_rows(nb, na, rows, limit):
    """The buffer the first rebuild of a block tries: snapshots are usually about as large as the block's first one."""
    M = len(nb)
    return min(int(limit), max(rows, int(nb[0] + na[0]) * M + M) if M else 0)


# ------------------------------------------------------------------------------------------------ public API
def to_changes(nb, na, P, Q, blk):
    """Turn whole snapshots into the change rows a changes block stores (docs/SPEC.md section 3b).

    Parameters
    ----------
    nb, na : array of int, one per message
        Bid and ask levels of each snapshot.
    P, Q : array of int, one per row
        Prices (ticks) and sizes of every snapshot's levels, in codec order: bids best first, then asks best first.
    blk : array of int, one per message
        The block of every message. The first message of each block is stored whole (a key frame), so that every block can
        be decoded alone.

    Returns
    -------
    n_bids, n_asks : ndarray of int64
        Change rows per message and side.
    price, size : ndarray of int64
        The change rows, in codec order; size 0 removes a level.

    Raises
    ------
    ValueError
        If the counts and the rows disagree (one ask count per bid count, counts adding up to the rows) or `blk` is not one
        per message.
    """
    nb = np.ascontiguousarray(nb, np.uint32); na = np.ascontiguousarray(na, np.uint32); M = len(nb)
    P = np.ascontiguousarray(P, np.int64); Q = np.ascontiguousarray(Q, np.int64); blk = np.asarray(blk, np.int64)
    if not _counts_match(nb, na, P, Q) or len(blk) != M: raise ValueError('counts and rows disagree')
    key = np.ascontiguousarray(np.r_[True, blk[1:] != blk[:-1]] if M else np.zeros(0, bool), np.uint8)
    cnb = np.empty(M, np.uint32); cna = np.empty(M, np.uint32)
    n = L.snap_diff(M, _p(key), _p(nb), _p(na), _p(P), _p(Q), _p(cnb), _p(cna), None, None)      # counts first, then the rows
    cP = np.empty(n, np.int64); cQ = np.empty(n, np.int64)
    L.snap_diff(M, _p(key), _p(nb), _p(na), _p(P), _p(Q), _p(cnb), _p(cna), _p(cP), _p(cQ))
    return cnb.astype(np.int64), cna.astype(np.int64), cP, cQ


def from_changes(nb, na, P, Q, limit):
    """Rebuild the whole snapshots of one changes block (its first message a whole snapshot).

    Parameters
    ----------
    nb, na : array of int, one per message
        Change rows per message and side, as the block stores them.
    P, Q : array of int, one per row
        The change rows (prices in ticks, sizes; size 0 removes a level), in codec order.
    limit : int
        The most rows the snapshots may hold, so that a damaged block cannot ask for unbounded memory.

    Returns
    -------
    n_bids, n_asks : ndarray of uint32
        Levels of each snapshot.
    price : ndarray of int32
    size : ndarray of int64
        Every snapshot's levels, in codec order.

    Raises
    ------
    ValueError
        If the counts and the rows disagree, a side of a message is not strictly best first, or the snapshots would hold more
        than `limit` rows (each means a damaged file).
    """
    nb = np.ascontiguousarray(nb, np.uint32); na = np.ascontiguousarray(na, np.uint32); M = len(nb)
    P = np.ascontiguousarray(P, np.int32); Q = np.ascontiguousarray(Q, np.int64)
    if not _counts_match(nb, na, P, Q): raise ValueError('damaged file: counts and rows disagree')
    onb = np.empty(M, np.uint32); ona = np.empty(M, np.uint32); cap = _first_guess_rows(nb, na, len(P), limit)
    while True:
        oP = np.empty(cap, np.int32); oQ = np.empty(cap, np.int64)
        k = L.snap_rebuild(M, _p(nb), _p(na), _p(P), _p(Q), cap, _p(onb), _p(ona), _p(oP), _p(oQ))
        if k >= 0: return onb, ona, oP[:k], oQ[:k]
        if k == -2: raise ValueError('damaged file: the rows of a snapshot are out of order')
        if cap >= limit: raise ValueError('damaged file: a block of snapshots holds more rows than the file')
        cap = min(int(limit), REBUILD_GROWTH * cap + REBUILD_SLACK_ROWS)


def write(T, ex, nb, na, P, Q):
    """Encode whole snapshots as a Carnet file whose blocks hold the snapshots or their changes, whichever is smaller.

    Parameters
    ----------
    T, ex, nb, na, P, Q
        As for `carnet.level_blocks.write`: receive time (ns) and exchange time (us) per snapshot, bid and ask levels per snapshot,
        then prices (ticks) and sizes per level. The rows must already be in book order (bids best first, then asks best
        first, each price once per side).

    Returns
    -------
    bytes
        The file's blocks and index; carnet.write appends its sections.

    Raises
    ------
    ValueError
        As `carnet.level_blocks.write`, or if the counts and the rows disagree.
    RuntimeError
        If the two encodes cut their blocks at different places (an internal error).
    """
    T = np.asarray(T, np.int64); nb = np.asarray(nb, np.int64); na = np.asarray(na, np.int64); Q = np.asarray(Q, np.int64)
    blk = (T - T[0]) // CHUNK_NS                               # level_blocks.write cuts its blocks at the same places
    whole = level_blocks.write(T, ex, nb, na, P, Q, _ordered=True)
    cnb, cna, cP, cQ = to_changes(nb, na, P, Q, blk)
    chg = level_blocks.write(T, ex, cnb, cna, cP, cQ, _ordered=True); del cnb, cna, cP, cQ
    return _container(_smaller_blocks(whole, chg, _blocks_with_zero_sizes(nb, na, Q, blk)))


def read(buf, start=None, end=None, limit=None, threads=1, _secs=None):
    """Read a file of the snapshots layout, rebuilding the blocks stored as changes into whole snapshots.

    Parameters
    ----------
    buf : bytes-like
        The file.
    start, end : int, optional
        Receive times (ns): only the blocks that overlap [start, end) are read, as in `carnet.level_blocks.read`.
    limit : int, optional
        The most rows the caller expects (the file's row count); a damaged file that would rebuild more raises.
    threads : int, default 1
        Threads that decode blocks side by side, as in `carnet.level_blocks.read`; the snapshots are the same for any number.

    Returns
    -------
    dict of ndarray
        recv_ns, exch_us, n_bids, n_asks per snapshot and price, size per level, as ``level_blocks.read(flat=False)`` gives them for
        a levels file.

    Raises
    ------
    ValueError
        If the file is damaged or rebuilds to more than `limit` rows.
    """
    g = level_blocks.read(buf, start=start, end=end, flat=False, changes=True, threads=threads, _secs=_secs); kinds = g.pop('blocks')
    if not any(fl & CHANGES for _, _, fl in kinds): return g
    nb = g['n_bids']; na = g['n_asks']; P = g['price']; Q = g['size']      # uint32, uint32, int32, int64 from the codec
    lim = NO_LIMIT if limit is None else int(limit)
    on, oa, oP, oQ = [], [], [], []; m0 = r0 = made = 0
    for ms, r, fl in kinds:
        a, b = nb[m0:m0 + ms], na[m0:m0 + ms]; p, q = P[r0:r0 + r], Q[r0:r0 + r]
        if fl & CHANGES: a, b, p, q = from_changes(a, b, p, q, lim - made)
        made += len(p)
        if made > lim: raise ValueError('damaged file: it holds more rows than its description says')
        on.append(a); oa.append(b); oP.append(p); oQ.append(q); m0 += ms; r0 += r
    cat = lambda v: v[0] if len(v) == 1 else np.concatenate(v)
    g['n_bids'] = cat(on); g['n_asks'] = cat(oa); g['price'] = cat(oP); g['size'] = cat(oQ)
    return g
