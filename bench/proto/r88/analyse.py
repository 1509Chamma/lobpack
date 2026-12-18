"""Round 88: paired differences (new - main) per hour from timing.jsonl, with 95% bootstrap intervals of the mean difference
(10,000 resamples of the pairs, seed 0)."""
import json, sys, numpy as np
L = [json.loads(x) for x in open(sys.argv[1] if len(sys.argv) > 1 else '/home/claude/bench/proto/r88/timing.jsonl')]
HOURS = list(dict.fromkeys(x['hour'] for x in L)); rng = np.random.default_rng(0)
def boot(d):
    d = np.asarray(d); m = d[rng.integers(0, len(d), (10000, len(d)))].mean(1); return d.mean(), np.percentile(m, 2.5), np.percentile(m, 97.5)
for what, unit, sc in (('write', 'ms', 1e3), ('read', 'ms', 1e3)):
    print(f'{what} time, one thread, best of {3 if what == "write" else 5} per process; new - main, mean of pairs [95% bootstrap interval]')
    print(f'  {"hour":10s} pairs  main median (spread)        new median (spread)         difference                         relative')
    for n in HOURS:
        pr = {}
        for x in L:
            if x['hour'] == n: pr.setdefault(x['pair'], {})[x['ver']] = x[what] * sc
        pr = [v for v in pr.values() if len(v) == 2]; a = np.array([v['main'] for v in pr]); b = np.array([v['new'] for v in pr])
        m, lo, hi = boot(b - a); rows = next(x['rows'] for x in L if x['hour'] == n)
        extra = f'   per row: main {np.median(a) * 1e6 / rows:.2f} ns, new {np.median(b) * 1e6 / rows:.2f} ns' if what == 'read' else ''
        print(f'  {n:10s} {len(pr):5d}  {np.median(a):7.1f} ({a.min():.1f}-{a.max():.1f}) {unit}   {np.median(b):7.1f} ({b.min():.1f}-{b.max():.1f}) {unit}   {m:+7.1f} [{lo:+.1f}, {hi:+.1f}] {unit}   {100 * m / a.mean():+6.1f}%{extra}')
print('load average (1 min) during the samples: median %.2f, range %.2f-%.2f' % (np.median([x['load'] for x in L]), min(x['load'] for x in L), max(x['load'] for x in L)))
