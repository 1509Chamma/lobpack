"""Round 88: the new writer (refs=None, per block) on the eight development hours against the exact marginal choice over
plain/undo x refs off/on (from blocks.json), encode work counted, files read back by this version and by 0.28.0.
Usage: verify.py NEW_LOBPACK_DIR LOBPACK_0.28.0_DIR"""
import sys, os, json, importlib.util, struct
os.environ['LOBPACK_THREADS'] = '1'
import numpy as np
def load(path, name):
    sys.path.insert(0, path); import lobpack; mod = lobpack; sys.path.pop(0)
    for k in [k for k in sys.modules if k == 'lobpack' or k.startswith('lobpack.')]: sys.modules[name + k[7:]] = sys.modules.pop(k)
    return mod
new = load(sys.argv[1], 'lpnew'); old = load(sys.argv[2], 'lpold')
assert new.__file__.startswith(sys.argv[1]) and old.__file__.startswith(sys.argv[2])
R = json.load(open('/home/claude/bench/proto/r88/blocks.json'))
NM = {(False, False): 'plain', ('undo', False): 'undo', (False, True): 'plain+refs', ('undo', True): 'undo+refs'}
def marg(s):
    cur = 'plain'
    while True:
        c = []
        if 'undo' not in cur: c.append('undo' if cur == 'plain' else 'undo+refs')
        if 'refs' not in cur: c.append('plain+refs' if cur == 'plain' else 'undo+refs')
        ok = [x for x in c if s[x] < 0.97 * s[cur]]
        if not ok: return cur
        cur = min(ok, key=lambda x: s[x])
enc0 = new.obf6.encode_block; work = {}
def counting(T, *a, **k):
    work['msgs'] = work.get('msgs', 0) + len(T); work['calls'] = work.get('calls', 0) + 1; return enc0(T, *a, **k)
tot = dict(today=0, new=0, exact=0); diffs = []
for n, r in R.items():
    z = np.load(f'/tmp/r88/{n}.npz'); T, ex, nb, na, P, q = z['T'], z['EX'] // 1000, z['nb'], z['na'], z['P'], z['q']
    new.obf6.encode_block = counting; work.clear(); b = new.obf6.write(T, ex, nb, na, P, q); new.obf6.encode_block = enc0; w = dict(work)
    e, _, _ = new.obf6._index(b); lens = [x[1] for x in e]
    ex_choice = [marg({k: r['full'][k][i] for k in r['full']}) for i in range(r['blocks'])]
    ex_size = r['hdr'] + sum(r['full'][c][i] for i, c in enumerate(ex_choice))
    got = []
    for i, ln in enumerate(lens):
        m = [k for k in r['full'] if r['full'][k][i] == ln]; got.append(m[0] if len(m) == 1 else '/'.join(m) or '?')
        if ex_choice[i] not in m: diffs.append((n, i, ex_choice[i], got[-1], ln - r['full'][ex_choice[i]][i]))
    ok = []
    for mod in (new, old):
        d = mod.obf6.read(b, flat=False)
        ok.append(bool(np.array_equal(d['recv_ns'], T) and np.array_equal(d['exch_us'], ex) and np.array_equal(d['n_bids'], nb) and np.array_equal(d['n_asks'], na)
                       and np.array_equal(d['price'], P) and np.array_equal(d['size'], q)))
    refs_blocks = sum(1 for i, ln in enumerate(lens) if 'refs' in got[i])
    print(f"{n:10s} today {r['today']:>9,} new {len(b):>9,} ({100 * (len(b) - r['today']) / r['today']:+.2f}%) exact {ex_size:>9,} ({100 * (ex_size - r['today']) / r['today']:+.2f}%)"
          f"  refs blocks {refs_blocks}/{len(lens)}  encode work {w['msgs'] / len(T):.2f} block-encodes per block ({w['calls']} calls)  read back: this version {ok[0]}, 0.28.0 {ok[1]}  {sorted(set(got))}")
    tot['today'] += r['today']; tot['new'] += len(b); tot['exact'] += ex_size
print(f"ALL       today {tot['today']:,} new {tot['new']:,} ({100 * (tot['new'] - tot['today']) / tot['today']:+.2f}%) exact {tot['exact']:,} ({100 * (tot['exact'] - tot['today']) / tot['today']:+.2f}%)")
print('blocks where the sampled choice differs from exact:', diffs or 'none (0 of 48)')
