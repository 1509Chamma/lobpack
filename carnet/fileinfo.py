"""Describe a carnet file without decoding its data: the lines `carnet info` prints.

Two kinds of file share one container (docs/SPEC.md): DataFrame files written by `carnet.write` (schema ``frame1``, any
layout) and whole recordings written by `carnet.pack` (schema ``lob1``). `describe` tells them apart by their description
section and reports, for either kind, the price-level blocks (read from their headers, after checking each block's checksum)
and the bytes taken by the header, the blocks and every tagged section.

Examples
--------
>>> import numpy as np, carnet
>>> from carnet.fileinfo import describe
>>> buf = carnet.write(dict(a=np.arange(50)))
>>> describe(buf)[0]
'DataFrame file (carnet.write), layout columns, 50 rows, 1 columns'
"""
import json
import struct
import time
from typing import NamedTuple

from . import frames, level_blocks, lob

# Where the fields `describe` needs sit in a price-level block's header (docs/SPEC.md section 3): "OBB6", then six i64 fields
# (messages first), the u32 stream count and the u32 flags.
BLOCK_MESSAGES_AT = 4
BLOCK_FLAGS_AT = 4 + 6 * 8 + 4
# Flag bits reported per block (docs/SPEC.md section 3): price references are used (section 7), the block stores changes
# between snapshots (section 3b) and the exchange time is coded by its step (section 5).
REFS_FLAG_BIT = 16
CHANGES_FLAG_BIT = 17
STEP_FLAG_BIT = 18
# Every tagged section is framed by a 4-byte tag, a u64 payload length and an XXH64 checksum (docs/SPEC.md section 10e).
SECTION_FRAMING_BYTES = 4 + 8 + 8
# The first version that stores a DataFrame file's description in section MTZ1 (docs/SPEC.md section 10e).
MTZ1_FIRST_VERSION = '0.25.0'
# The first version that reads the snapshots layout (blocks with flag bit 17, docs/SPEC.md section 3b).
SNAPSHOTS_FIRST_VERSION = '0.29.0'
# The stream coder the per-order codec uses when a file does not name one.
DEFAULT_ITCH_CODER = 'builtin'
# Column widths of the printed tables.
COLUMN_NAME_WIDTH = 24
COLUMN_DTYPE_WIDTH = 10
BYTES_LABEL_WIDTH = 32
BYTES_VALUE_WIDTH = 12

# What each section holds, as `carnet info` names it.
SECTION_NAMES = {
    b'MTZ1': 'file description', b'META': 'file description', b'COLS': 'columns stored by themselves',
    b'XTR1': 'extra per-message columns', b'ORDC': 'per-order codec (experimental)', b'ORCK': 'replay checkpoint',
    b'ORD1': "the feed's own row order", b'HBT1': 'heartbeats', b'LIN1': 'lines kept as text', b'ORD2': 'order events',
    b'OBK1': 'starting book', b'KL32': 'Kraken level3 events', b'KL31': 'Kraken level3 events', b'KLB1': 'Kraken starting book',
}
# The columns each DataFrame layout stores in its codec; every other column is stored by itself (section COLS).
CODEC_COLUMNS = {'levels': frames.LEVELS, 'snapshots': frames.LEVELS, 'itch': frames.ITCH}
# The DataFrame layouts whose codec stores price and size with the decimals of the description.
PRICE_LEVEL_LAYOUTS = ('levels', 'snapshots')


class _Block(NamedTuple):
    """One price-level block, as its index entry and header describe it."""
    first_ns: int
    nbytes: int
    rows: int
    messages: int
    flags: int


# ------------------------------------------------------------------------------------------------ reading the container
def _utc(ns):
    """A receive time in nanoseconds as a UTC date and time."""
    return time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(ns / 1e9)) + ' UTC'


def _thousands(x):
    """A count with thousands separators."""
    return f'{x:,}'


def _blocks(buf):
    """Every block's index entry and header fields, after checking the block's checksum (no data is decoded)."""
    entries, at, _ = level_blocks._index(buf)
    out = []
    for i, (first_ns, nbytes, rows, checksum) in enumerate(entries):
        if level_blocks._xxh(buf[at:at + nbytes]) != checksum: raise ValueError('damaged file: block %d fails its checksum' % i)
        messages, = struct.unpack_from('<q', buf, at + BLOCK_MESSAGES_AT)
        flags, = struct.unpack_from('<I', buf, at + BLOCK_FLAGS_AT)
        out.append(_Block(first_ns, nbytes, rows, messages, flags))
        at += nbytes
    return out


def _section_sizes(buf):
    """(tag, bytes including its framing) of every tagged section after the blocks."""
    return [(tag, SECTION_FRAMING_BYTES + len(payload)) for tag, payload in level_blocks.sections(buf).items()]


def _description(secs):
    """The file's description: ('frame', dict) for a DataFrame file, ('recording', dict) for a recording."""
    if b'MTZ1' in secs: return 'frame', frames._meta_of(secs)
    if b'META' not in secs: raise ValueError('not a carnet file: it has no file description')
    meta = json.loads(secs[b'META'])
    if isinstance(meta, dict) and meta.get('schema') == frames.SCHEMA: return 'frame', meta
    return 'recording', meta


# ------------------------------------------------------------------------------------------------ the lines of a description
def _block_lines(buf, blocks):
    """The lines that sum up the price-level blocks: counts, time range and how many use each coding option."""
    if not blocks: return []
    nblocks = len(blocks); rows = sum(b.rows for b in blocks); messages = sum(b.messages for b in blocks)
    refs = sum(1 for b in blocks if b.flags >> REFS_FLAG_BIT & 1)
    step = sum(1 for b in blocks if b.flags >> STEP_FLAG_BIT & 1)
    changes = sum(1 for b in blocks if b.flags >> CHANGES_FLAG_BIT & 1)
    last = level_blocks.read(buf, start=blocks[-1].first_ns, flat=False, changes=changes > 0)['recv_ns']   # message times only
    end = f' to {_utc(int(last[-1]))}' if len(last) else ''
    out = [f'  price-level blocks: {nblocks} (one per ten minutes of receive time), {_thousands(messages)} messages, '
           f'{_thousands(rows)} rows stored, {_utc(blocks[0].first_ns)}{end}',
           f'  blocks with price references: {refs} of {nblocks}; with the exchange time coded by its step: {step} of {nblocks}']
    if changes: out.append(f'  blocks stored as changes between snapshots: {changes} of {nblocks} (their rows are the changes)')
    return out


def _byte_line(label, nbytes, note=''):
    """One row of the bytes table."""
    return f'    {label:{BYTES_LABEL_WIDTH}s} {_thousands(nbytes):>{BYTES_VALUE_WIDTH}s}' + note


def _byte_lines(header_bytes, blocks, sections):
    """The bytes table: header and index, blocks (with bits a row) and each section."""
    out = ['  bytes:', _byte_line('header and block index', header_bytes)]
    if blocks:
        nbytes = sum(b.nbytes for b in blocks); rows = sum(b.rows for b in blocks)
        out.append(_byte_line('blocks', nbytes, f'  ({8 * nbytes / rows:.2f} bits a row)' if rows else ''))
    for tag, nbytes in sections:
        out.append(_byte_line(tag.decode('latin-1') + ' ' + SECTION_NAMES.get(tag, 'section'), nbytes))
    return out


def _layout_lines(buf):
    """The block and byte lines every kind of file ends with."""
    blocks = _blocks(buf)
    header_bytes = level_blocks._index(buf)[1]
    return _block_lines(buf, blocks) + _byte_lines(header_bytes, blocks, _section_sizes(buf))


def _column_decimals(meta, name):
    """The decimal places a DataFrame file stores a column with, or None for whole numbers."""
    if name in meta['extra'] and meta['extra'][name][1] == 'dec': return meta['extra'][name][0]
    if meta['layout'] not in PRICE_LEVEL_LAYOUTS: return None
    return {'price': meta.get('price_decimals'), 'size': meta.get('size_decimals')}.get(name)


def _column_lines(meta):
    """One line per column of a DataFrame file: name, dtype, where it is stored and its decimals."""
    dtypes = dict(meta.get('dtypes', {})); dtypes.update({k: t for k, (_, _, t) in meta['extra'].items()})
    codec = CODEC_COLUMNS.get(meta['layout'], ())
    out = ['  columns:']
    for name in meta['order']:
        where = 'codec' if name in codec else 'by itself'; decimals = _column_decimals(meta, name)
        out.append(f'    {name:{COLUMN_NAME_WIDTH}s} {dtypes[name]:{COLUMN_DTYPE_WIDTH}s} {where}'
                   + (f', {decimals} decimals' if decimals else ''))
    return out


def _version_line(in_mtz1):
    """Which versions wrote the file and which can read it, as far as its description section tells."""
    if in_mtz1:
        return (f'  written by carnet {MTZ1_FIRST_VERSION} or later (description in section MTZ1); reading the description needs '
                f'{MTZ1_FIRST_VERSION} or later, and its data codecs may need a newer reader (docs/SPEC.md)')
    return '  written by carnet 0.23.0 or 0.24.x (description in section META); every later version reads it'


def _itch_line(meta):
    """The per-order codec's version and stream coder, for a file of the itch layout."""
    coder = meta.get('coder', DEFAULT_ITCH_CODER)
    if coder in frames.OLD_NAMES_OF_BUILTIN: coder = DEFAULT_ITCH_CODER
    return (f"  per-order codec version {meta.get('version', 1)} ({coder} stream coder), experimental: the layout may change"
            + ('; reading it needs the pcodec package' if meta.get('coder') == 'pcodec' else ''))


def _snapshots_line():
    """The version a file of the snapshots layout needs."""
    return f'  snapshots layout: reading it needs carnet {SNAPSHOTS_FIRST_VERSION} or later; older versions refuse it with an error'


def _describe_frame(buf, meta, in_mtz1):
    """The lines for a DataFrame file (carnet.write)."""
    note = f" ({meta['note']})" if meta.get('note') else ''
    head = (f"DataFrame file (carnet.write), layout {meta['layout']}, {_thousands(meta['rows'])} rows, "
            f"{len(meta['order'])} columns{note}")
    out = [head] + _column_lines(meta) + [_version_line(in_mtz1)]
    if meta['layout'] == 'itch': out.append(_itch_line(meta))
    if meta['layout'] == 'snapshots': out.append(_snapshots_line())
    return out + _layout_lines(buf)


def _recording_lines(buf, meta):
    """The lines for the contents of a recording of the current schema: times, counts and kept records."""
    data = lob.load(buf); recv = data['recv_ns']; out = []
    if len(recv): out.append(f"  {_utc(int(recv[0]))} to {_utc(int(recv[-1]))}, {len(recv)} messages")
    if data['model'] == 'levels':
        out.append(f"  {len(data['price'])} price-level updates, {8 * len(buf) / max(len(data['price']), 1):.2f} bits each all in")
    else:
        out.append(f"  {len(data['msg'])} order events, {len(data['ids'])} orders, {meta.get('checksums_stored')} checksums "
                   f"stored, starting book {meta.get('start_book_orders')} orders")
    for kind, records in data['records'].items(): out.append(f"  {len(records['line'])} {kind} lines")
    return out


def _describe_recording(buf, meta):
    """The lines for a whole recording (carnet.pack)."""
    out = [f"recording (carnet.pack): venue {meta.get('venue')}, symbol {meta.get('symbol') or meta.get('product_id')}, "
           f"{meta.get('lines')} lines ({meta.get('text_lines', meta.get('other_lines'))} kept as text)"]
    if meta.get('schema') != lob.SCHEMA:
        out.append('  written before 0.22.0 (before the venue interface); it unpacks, and packing its text again gives the current layout')
    else:
        out += _recording_lines(buf, meta)
    return out + _layout_lines(buf)


def _describe(buf):
    """`describe` without turning unexpected errors into ValueError."""
    if bytes(buf[:4]) != level_blocks.FILE_MARKER: raise ValueError('not a carnet file (it does not start with its marker)')
    secs = level_blocks.sections(buf)
    kind, meta = _description(secs)
    if kind == 'frame': return _describe_frame(buf, meta, b'MTZ1' in secs)
    return _describe_recording(buf, meta)


# ------------------------------------------------------------------------------------------------ public API
def describe(buf):
    """Describe a carnet file: the lines `carnet info` prints after the file's name and size.

    Parameters
    ----------
    buf : bytes-like
        The whole file: a DataFrame file written by `carnet.write` (any layout) or a recording written by `carnet.pack`.

    Returns
    -------
    list of str
        The first line names the kind of file (layout, rows and columns, or venue, symbol and lines); the rest give the
        columns or the recording's contents, the versions that can read it, its price-level blocks (with how many store
        changes between snapshots, for the snapshots layout) and its bytes per section.

    Raises
    ------
    ValueError
        If `buf` is not a carnet file, or is damaged: a failing checksum (index, block or section) or anything that cannot
        be parsed. Any other error found while describing is reported as ValueError too, so a damaged file never escapes as
        a different exception.

    Examples
    --------
    >>> import numpy as np, carnet
    >>> describe(carnet.write(dict(a=np.arange(50))))[1:3]
    ['  columns:', '    a                        int64      by itself']
    """
    try: return _describe(buf)
    except ValueError: raise
    except Exception as e: raise ValueError('damaged file (%s: %s)' % (type(e).__name__, e)) from e
