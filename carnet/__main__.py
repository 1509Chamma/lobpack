"""Command line:
  carnet pack FILE [-o OUT] [--after PREVIOUS.carnet]   a recording (JSON lines, plain or .zst) -> FILE.carnet, checked before it is written
  carnet unpack FILE.carnet [-o OUT]                    the recording again, byte for byte (.jsonl, or -o NAME.jsonl.zst)
  carnet info FILE                                      what a file holds: a recording's venue, symbol and times, or a DataFrame
                                                     file's layout, rows and columns; blocks, bytes per section and versions
  carnet info                                           the version, and which build of the C core this processor runs
  carnet pack-dir IN OUT                                every recording under IN into the same layout under OUT
  carnet unpack-dir IN OUT [--plain]                    and back (.jsonl.zst, or .jsonl with --plain)
  carnet venues                                         the venues this installation knows
  carnet convert IN OUT [--from parquet|csv|arrow|lobster] [--layout auto|levels|snapshots|itch|columns] [--rename old=new,...]
                                                     a table file -> OUT (read with carnet.read / read_pandas / read_polars)
--after (per-order feeds such as Kraken level3): the packed file of the hour before; its final book goes at the head of the new
file, so the feed's checksums need not be stored. Nothing is ever overwritten or deleted."""
import sys, os, time
import zstandard as zs
from . import fileinfo, level_blocks, lob

# What packed recordings end in: the first is what `pack` writes, the others are from before the project was called Carnet
PACKED_ENDINGS = ('.carnet', '.lobpack', '.obf6')
from .fileinfo import describe

class CutShort(Exception): pass

def _text(path, partial=False):
    """the recording's text; a .zst that ends in the middle of a frame raises CutShort (with partial=True: what could be read)"""
    raw = open(path, 'rb').read()
    if raw[:4] != b'\x28\xb5\x2f\xfd': return raw
    out = []; pos = 0
    while pos < len(raw):
        d = zs.ZstdDecompressor().decompressobj(); chunk = raw[pos:]
        try: out.append(d.decompress(chunk))
        except zs.ZstdError:
            if partial: break
            raise CutShort('damaged .zst')
        if not d.eof:
            if partial: break
            raise CutShort('the .zst ends in the middle of a frame')
        pos += len(chunk) - len(d.unused_data)
    return b''.join(out)

_NAME = ('.jsonl.zst', '.jsonl', '.json.zst', '.zst')
def _stem(name):
    for s in _NAME:
        if name.endswith(s): return name[:-len(s)]
    return None

def _write_new(path, data):
    with open(path + '.part', 'xb') as fh: fh.write(data)
    os.replace(path + '.part', path)

def _utc(ns): return time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(ns / 1e9)) + ' UTC'

def _packed_ending(path):
    """The ending of a packed recording's file name, or None if the name has none of them."""
    return next((ending for ending in PACKED_ENDINGS if path.endswith(ending)), None)


def _holds_a_table(file):
    """Whether the file (its bytes) was written by `carnet.write` and not by `carnet.pack`."""
    kind, _ = fileinfo._description(level_blocks.sections(file))
    return kind == 'frame'


def pack_dir(src, dst):
    """Pack every recording under src into the same relative place under dst (.carnet). The hours of a per-order feed are packed in
    time order, each after the one before when both are the same venue and symbol and the earlier one ends within a minute of the
    later one's start. Never overwrites, never deletes. Returns (packed, skipped, failed)."""
    lob._ensure_venues()
    src = os.path.abspath(src); dst = os.path.abspath(dst)
    if dst == src or dst.startswith(src + os.sep): raise SystemExit('the output folder must not be inside the input folder')
    todo = {}
    for root, dirs, files in os.walk(src):
        dirs.sort()
        for f in sorted(files):
            if _stem(f) is not None: todo.setdefault(root, []).append(f)
    tot_in = tot_out = done = skipped = 0; failed = []
    for root, files in todo.items():
        out_dir = os.path.join(dst, os.path.relpath(root, src)); os.makedirs(out_dir, exist_ok=True); items = []
        for f in files:
            path = os.path.join(root, f); stem = os.path.join(out_dir, _stem(f)); out = stem + PACKED_ENDINGS[0]; note = ''
            there = [stem + ending for ending in PACKED_ENDINGS if os.path.exists(stem + ending)]
            if there: skipped += 1; print('  exists, left as it is:', there[0]); continue
            try: text = _text(path)
            except CutShort as e:
                text = _text(path, partial=True); note = f' (CUT SHORT: {e}; packed the {len(text)} bytes of text that could be read, and unpack gives that text, not the damaged file)'
            except Exception as e: skipped += 1; print(f'  could not be read ({type(e).__name__}), skipped:', path); continue
            cls = lob.detect(text)
            if cls is None: skipped += 1; print('  not a recording any installed venue knows, skipped:', path); continue
            span = lob.span(text, cls) if cls.model == 'orders' else (cls.name, None, None, None)
            items.append((span, path, out, cls, text, note))
        items.sort(key=lambda x: (x[0][0] or '', x[0][1] or '', x[0][2] or 0, x[1])); last = {}
        for (venue, sym, first, lastt), path, out, cls, text, note in items:
            try:
                prev = None
                if cls.model == 'orders' and (venue, sym) in last and first is not None:
                    pb, pt = last[(venue, sym)]
                    if 0 <= first - pt <= 60 * 10**9: prev = pb
                buf = lob.pack(text, venue=cls.name, after=prev)
                _write_new(out, buf)
                if cls.model == 'orders' and sym is not None and lastt is not None: last[(venue, sym)] = (buf, lastt)
                tot_in += os.path.getsize(path); tot_out += len(buf); done += 1
                print(f'  {os.path.relpath(path, src)} -> {len(buf)} bytes ({100*len(buf)/os.path.getsize(path):.0f}% of the file){" after the hour before" if prev is not None else ""}{note}', flush=True)
            except Exception as e: failed.append((path, str(e))); print('  FAILED', path, e, flush=True)
    print(f'packed {done} recordings: {tot_in/1e6:.1f} MB -> {tot_out/1e6:.1f} MB ({100*tot_out/max(tot_in,1):.0f}%); {skipped} skipped; {len(failed)} failed')
    return done, skipped, failed

def unpack_dir(src, dst, compress=True):
    """Unpack every packed recording under src into the same relative place under dst. Tables are skipped. Never overwrites."""
    src = os.path.abspath(src); dst = os.path.abspath(dst); n = 0; failed = []
    for root, dirs, files in os.walk(src):
        dirs.sort()
        for f in sorted(files):
            ending = _packed_ending(f)
            if ending is None: continue
            out_dir = os.path.join(dst, os.path.relpath(root, src)); os.makedirs(out_dir, exist_ok=True)
            out = os.path.join(out_dir, f.removesuffix(ending) + ('.jsonl.zst' if compress else '.jsonl'))
            if os.path.exists(out): print('  exists, left as it is:', out); continue
            try:
                file = open(os.path.join(root, f), 'rb').read()
                if _holds_a_table(file): print('  a table, not a recording, skipped:', os.path.join(root, f)); continue
                text = lob.unpack(file)
                _write_new(out, zs.ZstdCompressor(level=19).compress(text) if compress else text); n += 1
            except Exception as e: failed.append((f, str(e))); print('  FAILED', f, e)
    print(f'unpacked {n} files; {len(failed)} failed'); return n, failed

def build_info():
    """Print the version, which build of the C core is in use and what the processor offers (`carnet info` with no file)."""
    import carnet
    f = carnet.cpu_features(); names = ', '.join(k.upper() for k in ('avx2', 'bmi1', 'bmi2', 'lzcnt', 'popcnt') if f[k])
    print(f"carnet {carnet.__version__}; C core: the {f['build']} build" + (' (AVX2 paths)' if f['avx2_code'] else ' (plain C paths)'))
    if f['x86_64']:
        print(f"  processor: {names or 'none of AVX2, BMI1, BMI2, LZCNT, POPCNT'}" + ('' if f['os_avx'] else '; the operating system does not enable AVX')
              + ('; x86-64-v3 capable' if f['x86_64_v3'] else ''))
    print(f"  CARNET_CPU={f['choice']} (auto picks x86-64-v3 where the processor has it; baseline forces the plain build)")

def info(path):
    """Print what the file at path holds (carnet.fileinfo.describe); an unreadable or damaged file exits with a one-line error."""
    try:
        buf = open(path, 'rb').read(); lines = describe(buf)
    except OSError as e: raise SystemExit(f'{path}: {e.strerror}')
    except ValueError as e: raise SystemExit(f'{path}: {e}')
    print(f'{path}: {len(buf):,} bytes; ' + lines[0])
    for x in lines[1:]: print(x)

def convert(a):
    """carnet convert IN OUT [--from parquet|csv|arrow|lobster] [--layout auto|levels|snapshots|itch|columns] [--rename old=new,old2=new2]"""
    from . import convert as cv, frames
    src, out = a[1], a[2]; opt = lambda k: a[a.index(k) + 1] if k in a else None
    if os.path.exists(out): raise SystemExit(out + ' exists already; nothing written')
    kind = opt('--from'); layout = opt('--layout') or 'auto'
    rename = dict(x.split('=', 1) for x in opt('--rename').split(',')) if opt('--rename') else None
    try:
        buf = cv.from_lobster(src, out) if kind == 'lobster' else cv.from_file(src, kind, rename, layout, out)
    except (ValueError, TypeError) as e: raise SystemExit(f'{src}: {e}')
    m = frames.meta(buf)
    print(f"{out}: {len(buf)} bytes, {m['rows']} rows, layout {m['layout']}" + (f" ({m['note']})" if m.get('note') else '') + f", {100*len(buf)/os.path.getsize(src):.0f}% of {src}; checked: it reads back exactly")

def main(a):
    lob._ensure_venues()
    out = a[a.index('-o') + 1] if '-o' in a else None
    if a[:1] == ['venues']:
        for n, c in lob.REGISTRY.items(): print(f'  {n:10s} {c.model:7s} {c.__module__}')
        return
    if len(a) >= 3 and a[0] == 'pack-dir': pack_dir(a[1], a[2]); return
    if len(a) >= 3 and a[0] == 'unpack-dir': unpack_dir(a[1], a[2], compress='--plain' not in a); return
    if len(a) >= 3 and a[0] == 'convert': convert(a); return
    if a == ['info']: build_info(); return
    if len(a) < 2 or a[0] not in ('pack', 'unpack', 'info'): raise SystemExit(__doc__)
    cmd, path = a[0], a[1]
    if cmd == 'info': info(path); return
    if cmd == 'pack':
        try: text = _text(path)
        except CutShort as e: raise SystemExit(f'{path}: {e}. Nothing written (pack-dir packs the part that can be read and says so).')
        aft = open(a[a.index('--after') + 1], 'rb').read() if '--after' in a else None
        try: buf = lob.pack(text, after=aft)
        except ValueError as e: raise SystemExit(f'{path}: {e}')
        out = out or path.removesuffix('.zst').removesuffix('.jsonl') + PACKED_ENDINGS[0]
        if os.path.exists(out): raise SystemExit(out + ' exists already; nothing written')
        _write_new(out, buf)
        print(f'{out}: {len(buf)} bytes, {100*len(buf)/os.path.getsize(path):.0f}% of {path}; checked: unpacking gives the same {len(text)} bytes of text'); return
    text = lob.unpack(open(path, 'rb').read()); out = out or path.removesuffix(_packed_ending(path) or '') + '.jsonl'
    if os.path.exists(out): raise SystemExit(out + ' exists already; nothing written')
    _write_new(out, zs.ZstdCompressor(level=19).compress(text) if out.endswith('.zst') else text); print(f'{out}: {len(text)} bytes of text')

def cli(): main(sys.argv[1:])
if __name__ == '__main__': cli()
