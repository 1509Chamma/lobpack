"""Storage formats that take part in the benchmark.

A format is any subclass of :class:`Format` with a ``name``, the ``kinds`` of table it can store, a ``write`` method that turns
a table into bytes and a ``read`` method that turns those bytes back into the same table. lobpack ships adapters for itself and
for Parquet, Arrow IPC and Pcodec; :func:`builtin_formats` returns the ones whose libraries are installed, and
:func:`format_by_name` builds one from a short name such as ``"parquet-zstd3"`` (used by configuration files).
"""
import io
import json
import re

import numpy as np

#: The two kinds of table: price-level feeds and individual-order (ITCH) events.
KINDS = ('levels', 'orders')

#: Default settings of the built-in general-purpose formats. They are the settings the research benchmark uses
#: (bench/DESIGN.md): each format at a strong, commonly used level rather than its slowest maximum.
PARQUET_COMPRESSION = 'zstd'
PARQUET_LEVEL = 3
ARROW_COMPRESSION = 'lz4'
PCODEC_LEVEL = 8

#: dtypes that Pcodec stores natively; other integer columns are widened to int64 first and narrowed again on reading.
_PCODEC_NATIVE = ('i4', 'i8', 'u4', 'u8', 'f4', 'f8')
_HEADER_LEN_BYTES = 4          # little-endian length of the JSON header in a Pcodec file


class Format:
    """A storage format under test.

    Subclass it and set ``name`` and ``kinds``, then implement :meth:`write` and :meth:`read`. A table is a ``dict`` of equal
    length numpy arrays; the columns of each kind are described in :mod:`lobpack.benchmarks.data`.

    Attributes
    ----------
    name : str
        A short, unique name shown on the scoreboard, e.g. ``"myformat"``.
    kinds : tuple of str
        The kinds of table the format can store: any of ``"levels"`` and ``"orders"``.

    Examples
    --------
    >>> import io, numpy as np
    >>> class Npz(Format):
    ...     name = "npz"
    ...     def write(self, table, kind):
    ...         buf = io.BytesIO(); np.savez_compressed(buf, **table); return buf.getvalue()
    ...     def read(self, data, kind):
    ...         z = np.load(io.BytesIO(data)); return {k: z[k] for k in z.files}
    """
    name = 'format'
    kinds = KINDS

    def write(self, table, kind):
        """Store a table.

        Parameters
        ----------
        table : dict of str to numpy.ndarray
            The columns to store, all of the same length.
        kind : {"levels", "orders"}
            Which kind of table it is.

        Returns
        -------
        bytes
            The stored file.
        """
        raise NotImplementedError

    def read(self, data, kind):
        """Read a table back.

        Parameters
        ----------
        data : bytes
            A file made by :meth:`write`.
        kind : {"levels", "orders"}
            Which kind of table it holds.

        Returns
        -------
        dict of str to numpy.ndarray
            Every column, with every value exactly as written. The benchmark marks a format that changes any value as not
            exact.
        """
        raise NotImplementedError


class Lobpack(Format):
    """lobpack itself: the ``levels`` layout for price levels and the ``itch`` layout for orders."""
    name = 'lobpack'

    def write(self, table, kind):
        import lobpack
        return lobpack.write(table, layout='levels' if kind == 'levels' else 'itch')

    def read(self, data, kind):
        import lobpack
        return lobpack.read(data)


class PyArrowFormat(Format):
    """Base class for the formats of the Apache Arrow project (Parquet and Arrow IPC), which share pyarrow's table type.

    Subclasses implement :meth:`_write_arrow` and :meth:`_read_arrow`; this class converts between the benchmark's tables
    (dicts of numpy arrays) and ``pyarrow.Table``.
    """

    @staticmethod
    def _to_arrow(table):
        import pyarrow as pa
        return pa.table({k: pa.array(np.ascontiguousarray(v)) for k, v in table.items()})

    @staticmethod
    def _from_arrow(arrow_table):
        return {k: arrow_table.column(k).to_numpy() for k in arrow_table.column_names}

    def _write_arrow(self, arrow_table, sink):
        raise NotImplementedError

    def _read_arrow(self, source):
        raise NotImplementedError

    def write(self, table, kind):
        sink = io.BytesIO()
        self._write_arrow(self._to_arrow(table), sink)
        return sink.getvalue()

    def read(self, data, kind):
        return self._from_arrow(self._read_arrow(io.BytesIO(data)))


class Parquet(PyArrowFormat):
    """Apache Parquet through pyarrow.

    Parameters
    ----------
    compression : str, default "zstd"
        Any codec pyarrow supports for Parquet ("zstd", "snappy", "gzip", "brotli", "lz4", "none").
    level : int or None, default 3
        The codec's compression level, if it has one.
    """

    def __init__(self, compression=PARQUET_COMPRESSION, level=PARQUET_LEVEL):
        self.compression, self.level = compression, level
        self.name = f'parquet-{compression}{level if level is not None else ""}'

    def _write_arrow(self, arrow_table, sink):
        import pyarrow.parquet as pq
        pq.write_table(arrow_table, sink, compression=self.compression, compression_level=self.level)

    def _read_arrow(self, source):
        import pyarrow.parquet as pq
        return pq.read_table(source)


class ArrowIPC(PyArrowFormat):
    """The Arrow IPC file format (also known as Feather version 2) through pyarrow.

    Parameters
    ----------
    compression : {"lz4", "zstd", None}, default "lz4"
        Buffer compression.
    """

    def __init__(self, compression=ARROW_COMPRESSION):
        self.compression = compression
        self.name = f'arrow-{compression or "none"}'

    def _write_arrow(self, arrow_table, sink):
        import pyarrow.ipc as ipc
        with ipc.new_file(sink, arrow_table.schema, options=ipc.IpcWriteOptions(compression=self.compression)) as writer:
            writer.write_table(arrow_table)

    def _read_arrow(self, source):
        import pyarrow.ipc as ipc
        return ipc.open_file(source).read_all()


class Pcodec(Format):
    """Pcodec's standalone format, one column at a time, behind a small JSON header of names and dtypes.

    Parameters
    ----------
    level : int, default 8
        Pcodec's compression level (0 to 12).
    """

    def __init__(self, level=PCODEC_LEVEL):
        self.level = level
        self.name = f'pcodec-l{level}'

    def write(self, table, kind):
        from pcodec import ChunkConfig, standalone
        parts, header = [], []
        for name, column in table.items():
            column = np.ascontiguousarray(column)
            stored = column if column.dtype.str[1:] in _PCODEC_NATIVE else column.astype(np.int64)
            blob = standalone.simple_compress(stored, ChunkConfig(compression_level=self.level)) if len(column) else b''
            parts.append(blob)
            header.append([name, column.dtype.str, len(blob)])
        head = json.dumps(header).encode()
        return len(head).to_bytes(_HEADER_LEN_BYTES, 'little') + head + b''.join(parts)

    def read(self, data, kind):
        from pcodec import standalone
        n = int.from_bytes(data[:_HEADER_LEN_BYTES], 'little')
        offset = _HEADER_LEN_BYTES + n
        out = {}
        for name, dtype, length in json.loads(data[_HEADER_LEN_BYTES:offset]):
            blob = data[offset:offset + length]
            out[name] = (standalone.simple_decompress(blob) if length else np.zeros(0)).astype(dtype)
            offset += length
        return out


def builtin_formats():
    """The built-in formats whose libraries are installed.

    Returns
    -------
    list of Format
        lobpack, then Parquet (zstd level 3) and Arrow IPC (lz4) if pyarrow is installed, then Pcodec (level 8) if pcodec is.
    """
    out = [Lobpack()]
    try:
        import pyarrow  # noqa: F401  (only checks that it is installed)
        out += [Parquet(), ArrowIPC()]
    except ImportError:
        pass
    try:
        import pcodec  # noqa: F401
        out.append(Pcodec())
    except ImportError:
        pass
    return out


def format_by_name(name):
    """Build a built-in format from its scoreboard name.

    Parameters
    ----------
    name : str
        ``"lobpack"``, ``"parquet-<codec>[<level>]"`` (e.g. ``"parquet-zstd3"``, ``"parquet-snappy"``),
        ``"arrow-<codec>"`` (``"arrow-lz4"``, ``"arrow-zstd"``, ``"arrow-none"``) or ``"pcodec-l<level>"``.

    Returns
    -------
    Format

    Raises
    ------
    ValueError
        If the name matches no built-in format.
    """
    if name == 'lobpack':
        return Lobpack()
    m = re.fullmatch(r'parquet-([a-z]+)(\d+)?', name)
    if m:
        return Parquet(m.group(1), int(m.group(2)) if m.group(2) else None)
    m = re.fullmatch(r'arrow-([a-z0-9]+)', name)
    if m:
        return ArrowIPC(None if m.group(1) == 'none' else m.group(1))
    m = re.fullmatch(r'pcodec-l(\d+)', name)
    if m:
        return Pcodec(int(m.group(1)))
    raise ValueError(f'no built-in format called {name!r}')
