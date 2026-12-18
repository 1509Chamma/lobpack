import json
lg = lambda x: f'2^{int(x).bit_length()-1}' if x else '-'
for K1m in (8, 16, 32):
    print(f'rule: chained deltas, P=2^14, K = 2^15 if live<1k, 2^16 if live<16k, else 2^17; K1 = {K1m}K (capped 2^22 and by the file)')
    for nm in 'AA,IWM,SPY,QQQ,AAPL'.split(','):
        r = json.load(open(f'out/{nm}.json')); ds = r['designs']; Lm = r['live_mean']
        K = 1 << 15 if Lm < 1024 else (1 << 16 if Lm < 16384 else 1 << 17); P = 1 << 14
        c = [d for d in ds if d['design'] == 'chain' and d['K'] == K and d['P'] == P and d['K1']]
        d = min(c, key=lambda d: abs(d['K1'] - K1m * K)) if c else None
        best = min([x for x in ds if x['add_bpe'] <= d['add_bpe'] + 1e-9], key=lambda x: x['W'][1])
        fo = [x for x in ds if x['design'] == 'full' and x['add_bpe'] <= d['add_bpe'] + 1e-9]; fo = min(fo, key=lambda x: x['W'][1]) if fo else None
        print(f"  {nm:5s} L={Lm:6.0f} K={lg(K)} K1={lg(d['K1'])}: +{d['add_bpe']:.3f} b/ev ({d['add_bpe']/r['file_bits_per_event']*100:.2f}% of file), ck bytes {d['ck_bytes'][0]/1e3:.1f}/{d['ck_bytes'][1]/1e3:.1f} KB, "
              f"replay {d['ev'][0]/1e3:.1f}/{d['ev'][1]/1e3:.1f}k ev, stream {d['sb'][0]/1e3:.0f}/{d['sb'][1]/1e3:.0f} KB, W {d['W'][0]/1e3:.0f}/{d['W'][1]/1e3:.0f}k | best any design at that size W p95 {best['W'][1]/1e3:.0f}k ({best['design']} K={lg(best['K'])} K1={lg(best['K1'])} P={lg(best['P'])})"
              + (f" | best full-only at that size W p95 {fo['W'][1]/1e3:.0f}k (K={lg(fo['K'])})" if fo else ' | no full-only design that small'))
