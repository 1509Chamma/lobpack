"""Round 87 aggregation: tables from out/*.json."""
import json, sys, numpy as np
names = sys.argv[1].split(',')
lg = lambda x: f'2^{int(x).bit_length()-1}' if x else '-'
def front(ds, key):
    pts = sorted(ds, key=lambda d: (d['add_bpe'], d['W'][key])); out = []; best = 1e30
    for d in pts:
        if d['W'][key] < best: out.append(d); best = d['W'][key]
    return out
fmt = lambda d: (f"{d['design']:5s} K={lg(d['K']):5s} K1={lg(d['K1']):5s} P={lg(d['P']):5s} +{d['add_bpe']:.3f} b/ev (ck {d['ck_bpe']:.3f}, pages+table {d['page_bpe']:.3f}) | "
                 f"ck bytes {d['ck_bytes'][0]/1e3:7.1f}/{d['ck_bytes'][1]/1e3:7.1f} KB  replay {d['ev'][0]/1e3:6.1f}k/{d['ev'][1]/1e3:6.1f}k ev  "
                 f"stream {d['sb'][0]/1e3:7.1f}/{d['sb'][1]/1e3:7.1f} KB  orders {d['orders'][0]/1e3:5.1f}k/{d['orders'][1]/1e3:5.1f}k  W {d['W'][0]/1e3:6.1f}k/{d['W'][1]/1e3:6.1f}k")
for nm in names:
    r = json.load(open(f'/home/claude/bench/proto/r87/out/{nm}.json')); ds = r['designs']
    print(f"\n=== {nm}: n={r['n']:,}, live mean {r['live_mean']:.0f} (max {r['live_max']}), file {r['file_bits_per_event']:.2f} bits/event, full checkpoint {r['full_bits_per_live']:.1f} bits/live order")
    print('  checks: deltas verified', r['deltas_verified'], '| replay of every 2^12 segment from rebuilt checkpoints identical:', r['replay_ok'],
          '| segments from own pages only:', r['page_only_ok'], '| time seeks exact:', r['time_seek_ok'])
    print('  chained delta / full by spacing:', ', '.join(f"{lg(int(k))} {v*100:.1f}%" for k, v in r['delta_share_chain'].items()))
    print('  pages + seek table (bits/event): ' + ', '.join(f"{lg(int(P))} {v['over_bpe']:+.3f}+{v['table_bpe']:.3f}" for P, v in r['pages'].items()))
    print('  checkpoint bits/event by K (P = K):   full | two-level best K1 (delta share) | chained best K1 (delta share) | two-level at K1=16K | chained at K1=16K')
    for K in sorted({d['K'] for d in ds}):
        f = [d for d in ds if d['K'] == K and d['P'] == K]
        fu = [d for d in f if d['design'] == 'full'][0]
        tw = [d for d in f if d['design'] == 'two']; ch = [d for d in f if d['design'] == 'chain']
        s = f"   K={lg(K):5s} {fu['ck_bpe']:7.3f} |"
        for g in (tw, ch):
            if g: b = min(g, key=lambda d: d['ck_bpe']); s += f" {b['ck_bpe']:6.3f} @K1={lg(b['K1']):5s} ({b['delta_share']*100:4.1f}%) |"
            else: s += '  - |'
        for g in (tw, ch):
            x = [d for d in g if d['K1'] == 16 * K]; s += f" {x[0]['ck_bpe']:6.3f} |" if x else '   - |'
        print(s)
    for key, lab in ((0, 'median'), (1, 'p95')):
        print(f'  frontier (added bits/event vs {lab} work W):')
        for d in front(ds, key): print('    ' + fmt(d))
    print('  best by budget (min p95 W within the added-bits budget):')
    for bud in (0.1, 0.2, 0.3, 0.5, 1.0, 2.0, round(0.01 * r['file_bits_per_event'], 3), round(0.03 * r['file_bits_per_event'], 3)):
        ok = [d for d in ds if d['add_bpe'] <= bud]
        if ok:
            b = min(ok, key=lambda d: d['W'][1]); fb = [d for d in ok if d['design'] == 'full']; fbb = min(fb, key=lambda d: d['W'][1]) if fb else None
            print(f'   <= {bud:4.2f}: ' + fmt(b) + (f"   [full-only best: K={lg(fbb['K'])} P={lg(fbb['P'])} W p95 {fbb['W'][1]/1e3:.1f}k, {b['W'][1] and fbb['W'][1]/b['W'][1]:.2f}x]" if fbb else '   [full-only: none fits]'))

print('\n=== fixed candidate rules on every stock (added bits/event, W median/p95 in k event-equivalents)')
def pick(ds, design, K, K1, P):
    x = [d for d in ds if d['design'] == design and d['K'] == K and d['K1'] == K1 and d['P'] == P]; return x[0] if x else None
rules = [('full K=2^16 P=2^14', 'full', 1 << 16, None, 1 << 14), ('full K=2^18 P=2^14', 'full', 1 << 18, None, 1 << 14),
         ('two  K=2^16 K1=2^19 P=2^14', 'two', 1 << 16, 1 << 19, 1 << 14), ('chain K=2^16 K1=2^20 P=2^14', 'chain', 1 << 16, 1 << 20, 1 << 14),
         ('chain K=2^15 K1=2^19 P=2^14', 'chain', 1 << 15, 1 << 19, 1 << 14), ('chain K=2^17 K1=2^21 P=2^14', 'chain', 1 << 17, 1 << 21, 1 << 14)]
for nm in names:
    r = json.load(open(f'/home/claude/bench/proto/r87/out/{nm}.json')); ds = r['designs']; line = f'{nm:5s} L={r["live_mean"]:6.0f}:'
    for lab, *a in rules:
        d = pick(ds, *a); line += f' | {lab}: ' + (f"+{d['add_bpe']:.3f} W {d['W'][0]/1e3:.0f}/{d['W'][1]/1e3:.0f}k" if d else '-')
    print(line)
