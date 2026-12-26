"""R1 full decode, hot (file bytes already in memory), single thread. 3 warm-up runs are discarded, then N timed rounds; each round
reads every format once, in a rotating order (round-robin), so that drift in the machine falls on all formats alike.
Reports the median ns per row with a 95% bootstrap confidence interval of the median (2,000 resamples).
Every decode is checked once against the reference before timing (harness.same)."""
import sys, os, time, json, platform, subprocess, resource
os.environ.setdefault("CARNET_THREADS", "1")      # R1 is single-threaded: carnet readers and writers use one thread
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import harness as h

def manifest():
    cpu = next((l.split(':', 1)[1].strip() for l in open('/proc/cpuinfo') if l.startswith('model name')), '?')
    vers = {}
    for m in ['numpy', 'pyarrow', 'pcodec', 'zstandard', 'polars', 'pandas']:
        try: vers[m] = __import__(m).__version__
        except Exception: vers[m] = '?'
    gcc = subprocess.run(['gcc', '--version'], capture_output=True, text=True).stdout.splitlines()[0]
    return dict(cpu=cpu, cores=os.cpu_count(), python=platform.python_version(), kernel=platform.release(), libs=vers, gcc=gcc,
                carnet_build=h.carnet_build(), threads=1, cache='hot (bytes in memory)', time=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()))

def spread(x):
    """how steady the runs were: percentiles of the per-run times, interquartile range and coefficient of variation"""
    x = np.asarray(x, float); q = np.percentile(x, [5, 25, 75, 95, 99])
    return dict(p5=round(float(q[0]), 2), p95=round(float(q[3]), 2), p99=round(float(q[4]), 2), iqr=round(float(q[2] - q[1]), 2),
                cv=round(float(x.std(ddof=1) / x.mean()), 4) if len(x) > 1 else 0.0)

def bootstrap_median_ci(x, B=2000, seed=0):
    r = np.random.default_rng(seed); x = np.asarray(x)
    meds = np.median(x[r.integers(0, len(x), (B, len(x)))], axis=1)
    return float(np.percentile(meds, 2.5)), float(np.percentile(meds, 97.5))

def vortex_mem():
    """Vortex read from the bytes in memory (vortex.open_readable over BytesIO), one worker thread"""
    import io, vortex as vx
    try: vx.set_worker_threads(1)
    except Exception: pass
    w, _ = h.vortex_file()
    def r(b):
        res = {}
        for k, x in h._split(b).items():
            tb = vx.open_readable(io.BytesIO(x)).scan().read_all().to_arrow_table(); res[k] = {c: tb.column(c).to_numpy() for c in tb.column_names}
        return res
    return w, r

def duckdb_shm():
    """DuckDB database file on tmpfs (/dev/shm), written once; each read opens it read-only with one thread and reads every table"""
    import duckdb, hashlib
    w, _ = h.duckdb_file(); cache = {}
    def r(b):
        key = hashlib.sha1(b).hexdigest()
        if key not in cache:
            p = f'/dev/shm/carnetbench_{key}.duckdb'; open(p, 'wb').write(b); cache[key] = p
        con = duckdb.connect(cache[key], read_only=True, config={'threads': 1})
        names = [x[0] for x in con.execute("SELECT table_name FROM information_schema.tables").fetchall()]
        res = {n: {c: np.asarray(v) for c, v in con.execute(f'SELECT * FROM "{n}" ORDER BY rowid').fetchnumpy().items()} for n in names}
        con.close(); return res
    return w, r

EXTRA = {'vortex-mem': vortex_mem, 'duckdb-shm': duckdb_shm}

def time_decode(name, fmts, n=int(os.environ.get('RUNS', 20))):
    model, t = h.itch_table(name[5:]) if name.startswith('itch:') else h.tables(name)
    rows = len(t['rows']['price']) if model == 'levels' else len(t['events']['price'])
    out = {}; prep = {}
    for f in fmts:
        w, r = EXTRA[f]() if f in EXTRA else {'ours-level-blocks': h.ours, 'ours-ordc-c': h.ours_ordc_c, 'ours-itch-frames': h.ours_itch_frames, 'ours-frames': h.ours_frames}[f]() if f in ('ours-level-blocks', 'ours-ordc-c', 'ours-itch-frames', 'ours-frames') else h.ours_noverify() if f == 'ours-level-blocks-noverify' else h.RIVALS[f]
        b = w(t); got = r(b); bad = [f'{k}.{c}' for k in t for c in h.same(t[k], got[k])]
        if bad: out[f] = dict(error='not exact: ' + ','.join(bad)); continue
        for _ in range(3): r(b)
        prep[f] = (b, r)
    # round-robin: run i times every format once, in an order that rotates each round, so slow drift of the machine
    # (other load, frequency, memory state) falls on every format alike instead of on whichever ran during it (round 63)
    ts = {f: [] for f in prep}; flt = {f: [] for f in prep}; order = list(prep)
    for i in range(n):
        k = i % len(order); rnd = order[k:] + order[:k]
        if i % 2: rnd = rnd[::-1]
        for f in rnd:
            b, r = prep[f]; f0 = resource.getrusage(resource.RUSAGE_SELF).ru_minflt
            t0 = time.perf_counter_ns(); r(b); ts[f].append(time.perf_counter_ns() - t0)
            flt[f].append(resource.getrusage(resource.RUSAGE_SELF).ru_minflt - f0)
    for f, (b, r) in prep.items():
        per = np.array(ts[f]) / rows; lo, hi = bootstrap_median_ci(per)
        out[f] = dict(bits_per_row=round(8 * len(b) / rows, 3), median_ns_per_row=round(float(np.median(per)), 2), ci95=[round(lo, 2), round(hi, 2)],
                      min=round(float(per.min()), 2), max=round(float(per.max()), 2), runs=n,
                      page_faults_median=int(np.median(flt[f])), **spread(per))
    return rows, out

if __name__ == '__main__':
    names = sys.argv[1].split(','); fmts = sys.argv[2].split(',')
    res = dict(manifest=manifest(), results={})
    print('carnet build:', json.dumps(res['manifest']['carnet_build']), flush=True)      # which copy of the C core is timed
    for nm in names:
        rows, o = time_decode(nm, fmts); res['results'][nm] = dict(rows=rows, formats=o)
        print(nm, rows, 'rows')
        for f, v in o.items(): print(f'  {f:20s}', v, flush=True)
    os.makedirs(os.path.join(h.HERE, 'results'), exist_ok=True)
    json.dump(res, open(os.path.join(h.HERE, 'results', f"timing_R1_{time.strftime('%Y%m%dT%H%M%S')}.json"), 'w'), indent=1)
    print(json.dumps(res['manifest']))
