"""Round 60: itchpress vs carnet on the dev day (30 Jan 2019), per stock. Sizes, exactness and single-thread decode time.
itchpress gets the stock's ITCH messages (raw, and information-matched: tracking number and F MPID blanked);
carnet gets the same events as a table (bench/data/itch/ev). Decode: itchpress rebuilds ITCH bytes (file to file, -t 1);
carnet.read rebuilds the DataFrame in memory. Median of RUNS, paired and interleaved."""
import os, sys, json, time, subprocess, statistics, hashlib, tempfile
sys.path.insert(0, '/home/claude'); sys.path.insert(0, '/home/claude/bench')
os.environ.setdefault('CARNET_THREADS', '1')
import numpy as np, carnet, harness
IP = '/home/claude/thirdparty/itchpress/target/release/itchpress'
SUB = '/home/claude/bench/data/itch/sub'
chosen = [l.split('\t') for l in open('/home/claude/bench/data/itch/chosen.tsv').read().split('\n') if l]
RUNS = int(os.environ.get('RUNS', 7))
out = {}
tmp = tempfile.mkdtemp(dir='/home/claude/bench/data/itch')
for tag, loc, sym, n in chosen:
    n = int(n); model, t = harness.itch_table(loc)
    b = carnet.write(t['events'], layout='itch'); back = carnet.read(b)
    ev = t['events']
    exact = all(np.array_equal(np.asarray(back[c]), np.asarray(ev[c])) for c in ev) and len(back) == len(ev)
    r = {'sym': sym, 'events': n, 'carnet_bytes': len(b), 'carnet_exact': bool(exact)}
    for v in ['itch', 'm.itch']:
        src = f'{SUB}/{loc}.{v}'; z = f'{tmp}/{loc}.{v}.z'
        subprocess.run([IP, 'c', src, z, '-t', '1'], check=True, capture_output=True)
        r[f'ip_{v}_bytes'] = os.path.getsize(z); r[f'raw_{v}_bytes'] = os.path.getsize(src)
    # paired, interleaved decode timings (single thread)
    z = f'{tmp}/{loc}.m.itch.z'; o = f'{tmp}/{loc}.out'
    ti, to = [], []
    reps = RUNS if n > 50000 else RUNS * 3
    for k in range(reps):
        if os.path.exists(o): os.remove(o)
        t0 = time.perf_counter(); subprocess.run([IP, 'd', z, o, '-t', '1'], check=True, capture_output=True); ti.append(time.perf_counter() - t0)
        t0 = time.perf_counter(); carnet.read(b); to.append(time.perf_counter() - t0)
    if os.path.exists(o): os.remove(o)
    # process start-up cost of the itchpress binary, measured on an empty run
    r['ip_dec_ns_per_event'] = statistics.median(ti) / n * 1e9
    r['carnet_dec_ns_per_event'] = statistics.median(to) / n * 1e9
    for k in ['carnet_bytes', 'ip_itch_bytes', 'ip_m.itch_bytes']: r[k.replace('bytes', 'bits')] = round(r[k] * 8 / n, 3)
    out[sym] = r
    print(f"{sym:6s} n={n:8d} carnet {r['carnet_bits']:7.2f}  itchpress raw {r['ip_itch_bits']:7.2f} matched {r['ip_m.itch_bits']:7.2f}  "
          f"dec ns/ev carnet {r['carnet_dec_ns_per_event']:8.1f} itchpress {r['ip_dec_ns_per_event']:8.1f}  exact {exact}", flush=True)
json.dump(out, open(f'/home/claude/bench/results/r60_itchpress_{time.strftime("%Y%m%dT%H%M%S")}.json', 'w'), indent=1)
