"""Round 88: is the prefix cut-off for price references safe? Every block's 10% prefix is used as if it were the head of its
hour's group, for every block of that hour (8 hours x 6 x 6 = 288 pairs), against exact marginal choice. Sizes only (blocks.json)."""
import json
R = json.load(open('/home/claude/bench/proto/r88/blocks.json'))
def marg(s, avail):
    cur = 'plain' if 'plain' in avail else 'undo'
    while True:
        c = []
        if 'undo' not in cur: c.append('undo' if cur == 'plain' else 'undo+refs')
        if 'refs' not in cur: c.append('plain+refs' if cur == 'plain' else 'undo+refs')
        ok = [x for x in c if x in avail and s[x] < 0.97 * s[cur]]
        if not ok: return cur
        cur = min(ok, key=lambda x: s[x])
def sampled(p, s, cut):
    r = p['undo'] / p['plain']; K = ['undo'] if r < 0.955 else ['plain'] if r > 1.03 else ['plain', 'undo']
    kb = K[0]; rr = p[kb + '+refs'] / p[kb]; refs = rr < cut
    av = set(K) | ({k + '+refs' for k in K} if refs else set())
    if len(K) == 2 and refs and not (s['undo'] < 0.97 * s['plain'] and s['plain+refs'] < 0.97 * s['plain']): av.discard('undo+refs')
    return marg(s, av), len(av)
gap = []; print('prefix ratio minus whole-block ratio, refs over the kind tried first (all 48 blocks):')
for n, r in R.items():
    for b in range(r['blocks']):
        p = {k: r['prefix'][k][b] for k in r['prefix']}; s = {k: r['full'][k][b] for k in r['full']}
        ru = p['undo'] / p['plain']; kb = 'undo' if ru < 0.955 else 'plain'
        gap.append((p[kb + '+refs'] / p[kb] - s[kb + '+refs'] / s[kb], n, b, kb, p[kb + '+refs'] / p[kb], s[kb + '+refs'] / s[kb]))
gap.sort()
print('  min %+.4f (%s block %d, %s: prefix %.4f, block %.4f)' % gap[0]); print('  max %+.4f (%s block %d, %s: prefix %.4f, block %.4f)' % gap[-1])
print('  median %+.4f' % gap[len(gap) // 2][0])
print('deciding ratios (prefix, refs over kind tried first) per hour, every block as head: ',
      {n: (round(min(g[4] for g in gap if g[1] == n), 3), round(max(g[4] for g in gap if g[1] == n), 3)) for n in R})
print('\ncut-off  pairs differing from exact  bytes lost  full encodes per block (mean over the 288 pairs)')
for cut in (0.97, 0.98, 0.985, 0.99, 0.995, 1.0, 1.01):
    bad = 0; lost = 0; enc = 0; npair = 0
    for n, r in R.items():
        for h in range(r['blocks']):
            p = {k: r['prefix'][k][h] for k in r['prefix']}
            for j in range(r['blocks']):
                s = {k: r['full'][k][j] for k in r['full']}; ex = marg(s, set(s)); c, k = sampled(p, s, cut); npair += 1; enc += k
                if c != ex: bad += 1; lost += s[c] - s[ex]
    print(f'  {cut:.3f}   {bad:3d} of {npair}                  {lost:>9,}   {enc / npair:.2f}')
