"""Round 88: codec-level read (obf6.read, one row per update, and as written), best of 7 in a fresh process, one thread.
Usage: codec_read.py LOBPACK_DIR TAG HOUR"""
import sys, os, time, json
os.environ['LOBPACK_THREADS'] = '1'; sys.path.insert(0, sys.argv[1])
from lobpack import obf6
b = open(f'/tmp/r88/files/{sys.argv[2]}_{sys.argv[3]}.lobpack', 'rb').read(); out = {}
for flat in (True, False):
    obf6.read(b, flat=flat); t = []
    for _ in range(7): t0 = time.perf_counter(); d = obf6.read(b, flat=flat); t.append(time.perf_counter() - t0)
    out['flat' if flat else 'as_written'] = min(t)
out['rows'] = len(d['price']); print(json.dumps(out))
