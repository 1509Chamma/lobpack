"""R1 cold: file on disk, evicted from the page cache with posix_fadvise(DONTNEED) after fsync, then open + read + decode.
On this VM the disk is virtual (virtio), so the absolute read speed is the VM's, not a laptop SSD's; it is reported next to it."""
import sys, os, time, numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import harness as h, timing
name, fmts = sys.argv[1], sys.argv[2].split(','); n_runs = int(sys.argv[3]) if len(sys.argv) > 3 else 10
bw = float(sys.argv[4]) * 1e6 if len(sys.argv) > 4 else None   # simulated storage bandwidth in MB/s (reads are paced to it)
model, t = h.itch_table(name[5:]) if name.startswith('itch:') else h.tables(name)
rows = len(t['rows']['price']) if model == 'levels' else len(t['events']['price'])
os.makedirs(os.path.join(h.DATA, 'cold'), exist_ok=True); out = []
for f in fmts:
    ours = {'ours-level-blocks': h.ours, 'ours-ordc-c': h.ours_ordc_c, 'ours-itch-frames': h.ours_itch_frames, 'ours-frames': h.ours_frames}
    w, r = timing.EXTRA[f]() if f in timing.EXTRA else ours[f]() if f in ours else h.RIVALS[f]
    path = os.path.join(h.DATA, 'cold', f'{name.replace(":", "_")}.{f}'); b = w(t)
    with open(path, 'wb') as fh: fh.write(b); fh.flush(); os.fsync(fh.fileno())
    ts = []; tread = []
    for _ in range(n_runs):
        fd = os.open(path, os.O_RDONLY); os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED); os.close(fd)
        t0 = time.perf_counter_ns(); fd = os.open(path, os.O_RDONLY); data = b''
        chunks = []
        got = 0
        while True:
            c = os.read(fd, 1 << 20 if bw else 1 << 24)
            if not c: break
            chunks.append(c); got += len(c)
            if bw:
                due = t0 + got / bw * 1e9; now = time.perf_counter_ns()
                if due > now: time.sleep((due - now) / 1e9)
        os.close(fd); data = b''.join(chunks); t1 = time.perf_counter_ns(); r(data); t2 = time.perf_counter_ns()
        ts.append((t2 - t0) / rows); tread.append((t1 - t0) / rows)
    lo, hi = timing.bootstrap_median_ci(ts)
    out.append(dict(data=name, format=f, simulated_mb_s=bw / 1e6 if bw else None, bits_per_row=round(8 * len(b) / rows, 3), median_ns_per_row=round(float(np.median(ts)), 2),
                    ci95=[round(lo, 2), round(hi, 2)], read_ns_per_row=round(float(np.median(tread)), 2), runs=n_runs, **timing.spread(ts)))
    print(('SIMULATED %.0f MB/s ' % (bw / 1e6) if bw else '') + f'{f:16s} {8*len(b)/rows:7.2f} bits  cold read+decode {np.median(ts):6.2f} ns/row [{lo:.2f}, {hi:.2f}]  p95 {np.percentile(ts, 95):6.2f}  cv {np.std(ts, ddof=1) / np.mean(ts):.3f}  of which reading the file {np.median(tread):6.2f}  ({len(b)/np.median(tread)/rows*1e9/1e6:.0f} MB/s)', flush=True)

import json
res_path = os.path.join(h.HERE, 'results', 'cold_%s_%s_%s.json' % (name.replace(':', '_'), int(bw / 1e6) if bw else 'disk', time.strftime('%Y%m%dT%H%M%S')))
json.dump(dict(manifest=timing.manifest(), results=out), open(res_path, 'w'), indent=1); print('wrote', res_path)
