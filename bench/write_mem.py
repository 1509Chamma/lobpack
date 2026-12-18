"""Write speed and peak memory (reviewer items R4, R5).

Each format writes the table a user hands it: for price levels the flat six-column frame
(ts_recv, ts_exch, msg, side, price, size), for ITCH the seven event columns. Every writer and reader
runs in its own fresh Python process, so peak memory is not polluted by earlier runs.

Peak memory = ru_maxrss after the first call minus ru_maxrss once the input (or the file bytes) is loaded.
That is the extra resident memory the call needed at its peak, input excluded. Writes are timed as the
median of REPS runs after that first call; ours includes its built-in read-back check (lobpack.write always does it).

Usage: python3 write_mem.py            (prepares inputs, runs everything, writes results/W_<time>.json)
       python3 write_mem.py one FMT DATA MODE REPS   (internal: one subprocess)
"""
import os, sys, json, time, resource, subprocess, io
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
WM = os.path.join(HERE, 'data', 'wm')
FORMATS = ['ours', 'parquet-zstd3', 'arrow-lz4', 'pcodec-l12']
DATASETS = {'cb_ETH_09': 'levels', 'by_BTC_09': 'levels', 'itch:6449': 'itch', 'itch:2': 'itch'}
NAMES = {'itch:6449': 'QQQ', 'itch:2': 'AA'}

def rss_mb(): return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0

def prepare():
    import harness as H
    os.makedirs(WM, exist_ok=True)
    for d, kind in DATASETS.items():
        f = os.path.join(WM, d.replace(':', '_') + '.npz')
        if os.path.exists(f): continue
        if kind == 'levels':
            _, t = H.tables(d); m, r = t['messages'], t['rows']; per = (m['n_bids'] + m['n_asks']).astype(np.int64)
            side = np.repeat(np.tile(np.array([1, -1], np.int8), len(per)), np.column_stack([m['n_bids'], m['n_asks']]).ravel())
            cols = dict(ts_recv=np.repeat(m['recv_ns'], per), ts_exch=np.repeat(m['exch_ns'], per),
                        msg=np.repeat(np.arange(len(per), dtype=np.int64), per), side=side, price=r['price'], size=r['size'])
        else:
            _, t = H.itch_table(d[5:]); cols = t['events']
        np.savez(f, **cols)

def adapters(kind):
    import harness as H, lobpack
    tab = 'flat' if kind == 'levels' else 'events'
    lay = 'levels' if kind == 'levels' else 'itch'
    def ours_w(c): return lobpack.write(c, layout=lay)
    def ours_r(b): return lobpack.read(b)
    out = {'ours': (ours_w, ours_r)}
    for name, (w, r) in {'parquet-zstd3': H.parquet('zstd', 3), 'arrow-lz4': H.arrow_ipc('lz4'), 'pcodec-l12': H.pcodec_cols(12)}.items():
        out[name] = ((lambda w: lambda c: w({tab: c}))(w), (lambda r: lambda b: r(b)[tab])(r))
    return out

def one(fmt, data, mode, reps):
    kind = DATASETS[data]
    w, r = adapters(kind)[fmt]
    binf = os.path.join(WM, '%s.%s.bin' % (data.replace(':', '_'), fmt))
    if mode == 'write':
        z = np.load(os.path.join(WM, data.replace(':', '_') + '.npz')); cols = {k: np.ascontiguousarray(z[k]) for k in z.files}
        n = len(next(iter(cols.values())))
        base = rss_mb(); t0 = time.perf_counter(); b = w(cols); first = time.perf_counter() - t0; peak = rss_mb() - base
        ts = []
        for _ in range(reps):
            t0 = time.perf_counter(); w(cols); ts.append(time.perf_counter() - t0)
        open(binf, 'wb').write(b)
        res = dict(bytes=len(b), first_s=first, median_s=float(np.median(ts)) if ts else first, runs=ts, peak_extra_mb=peak, rows=n)
    else:
        b = open(binf, 'rb').read(); n = None
        base = rss_mb(); t0 = time.perf_counter(); out = r(b); first = time.perf_counter() - t0; peak = rss_mb() - base
        outmb = sum(np.asarray(v).nbytes for v in out.values()) / 2**20
        res = dict(bytes=len(b), first_s=first, peak_extra_mb=peak, output_mb=outmb, rows=n)
    print(json.dumps(res))

def main():
    prepare()
    import platform, pyarrow, pcodec
    man = dict(cpu=open('/proc/cpuinfo').read().split('model name')[1].split('\n')[0].strip(': '), cores=os.cpu_count(),
               python=platform.python_version(), numpy=np.__version__, pyarrow=pyarrow.__version__, pcodec=getattr(pcodec, '__version__', '?'),
               time=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
               note='peak_extra_mb = ru_maxrss after the first call minus ru_maxrss after loading the input; fresh process per cell')
    env = dict(os.environ, PYTHONPATH=os.path.dirname(HERE) + os.pathsep + HERE)
    import harness as H
    man['lobpack_build'] = H.lobpack_build(env)      # the build every measuring process loads (they share env)
    print('lobpack build:', json.dumps(man['lobpack_build']), flush=True)
    res = {}
    only = os.environ.get('ONLY', '').split(',') if os.environ.get('ONLY') else None      # e.g. ONLY=ours
    for d in DATASETS:
        for f in FORMATS:
            if only and f not in only: continue
            for mode in ('write', 'read'):
                reps = 5 if mode == 'write' else 0
                p = subprocess.run([sys.executable, __file__, 'one', f, d, mode, str(reps)], capture_output=True, text=True, env=env)
                if p.returncode: res[f'{d}/{f}/{mode}'] = dict(error=p.stderr[-400:]); print(d, f, mode, 'ERROR', p.stderr[-300:], flush=True); continue
                x = json.loads(p.stdout.strip().splitlines()[-1]); res[f'{d}/{f}/{mode}'] = x
                print(f'{NAMES.get(d, d):10s} {f:14s} {mode:5s}', {k: (round(v, 3) if isinstance(v, float) else v) for k, v in x.items() if k != 'runs'}, flush=True)
    os.makedirs(os.path.join(HERE, 'results'), exist_ok=True)
    out = os.path.join(HERE, 'results', 'W_%s.json' % time.strftime('%Y%m%dT%H%M%S', time.gmtime()))
    json.dump(dict(manifest=man, results=res), open(out, 'w'), indent=1); print('wrote', out)

if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'one': one(sys.argv[2], sys.argv[3], sys.argv[4], int(sys.argv[5]))
    else: main()
