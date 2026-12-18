import numpy as np, sys
D='full/'
rows=[l.rstrip('\n').split('\t') for l in open(D+'stocks.tsv')]; h=rows[0]; rows=rows[1:]
col=lambda k: np.array([float(r[h.index(k)]) for r in rows])
sym=[r[1] for r in rows]; dec=col('decile').astype(int); top=col('top').astype(int); n=col('n'); peak=col('peak'); peak_s=col('peak_s')
HB=1<<20; H=np.fromfile(D+'hist.bin',dtype=np.uint32).reshape(35,HB+1).astype(np.int64)
out=[]; P=lambda *a: out.append(' '.join(str(x) for x in a))
def hm(t): return '%02d:%02d:%02d'%(t//3600,(t%3600)//60,t%60)
summ=dict(l.split() for l in open(D+'summary.txt'))
gp=int(summ['global_peak']); gts=float(summ['global_peak_ts_s'])
P('Q1 WORKING SET'); P(f"messages {int(summ['messages']):,}; book events {int(n.sum()):,} over {len(n)} stocks; refs never unresolved: {int(col('miss').sum())}; live orders at end of feed: {summ['end_live']}")
P(f"global live-order peak {gp:,} at {hm(gts)} ET; full checkpoint of it at 35 bits/order = {gp*35/8/1e6:.1f} MB")
o=np.argsort(-peak)
P(f"largest per-stock peak {int(peak[o[0]]):,} ({sym[o[0]]}) = {peak[o[0]]/gp*100:.2f}% of global peak; sum of per-stock peaks {int(peak.sum()):,} = {peak.sum()/gp:.2f}x global peak")
P("per-stock peak live orders, percentiles over 8,695 stocks: " + ', '.join(f"p{q} {np.percentile(peak,q):.0f}" for q in (10,25,50,75,90,99)) + f", max {peak.max():.0f}")
P("stocks with peak > 10k: %d, > 50k: %d, > 100k: %d" % ((peak>1e4).sum(),(peak>5e4).sum(),(peak>1e5).sum()))
P("top 10 per-stock peaks: " + ', '.join(f"{sym[i]} {int(peak[i]):,} @{hm(peak_s[i])}" for i in o[:10]))
cur=[l.split('\t') for l in open(D+'curve.tsv') if not l.startswith('end')]; cur={int(a):(int(b),int(c)) for a,b,c in cur}
P("global live curve (time ET: live orders, stocks with >=1 live order):")
for t in [4*3600,6*3600,7*3600,8*3600,9*3600,int(9.5*3600),int(9.5*3600)+300,int(9.75*3600),10*3600,11*3600,12*3600,13*3600,14*3600,15*3600,int(15.5*3600),15*3600+3300,16*3600,16*3600+300,17*3600,18*3600,19*3600,int(19.9*3600)]:
    if t in cur: P(f"  {hm(t)}  {cur[t][0]:>9,}  {cur[t][1]:>5}")
# peak time distribution of stocks
P("per-stock peak time: share of stocks peaking before 09:30 %.1f%%, 09:30-10:00 %.1f%%, 10:00-15:30 %.1f%%, 15:30-16:00 %.1f%%, after 16:00 %.1f%%" % tuple(100*np.mean(m) for m in [peak_s<34200,(peak_s>=34200)&(peak_s<36000),(peak_s>=36000)&(peak_s<55800),(peak_s>=55800)&(peak_s<57600),peak_s>=57600]))
# Q2
P(''); P('Q2 CHECKPOINT SURVIVAL (delta = 1 bit per previous live order + 35 bits per new; full = 35 bits per live order)')
def grp(mask,k):
    nz=col('nz'+k); ok=mask&(nz>=1)
    if ok.sum()==0: return None
    ps=col('ssurv'+k)[ok]/nz[ok]; pd=col('dbits'+k)[ok]/np.maximum(col('fbits'+k)[ok],1)
    pooled_s=col('snum'+k)[ok].sum()/col('sden'+k)[ok].sum(); pooled_d=col('dbits'+k)[ok].sum()/col('fbits'+k)[ok].sum()
    mL=col('sumL'+k)[ok]/col('nck'+k)[ok]
    return ok.sum(), np.median(ps), np.percentile(ps,10), np.percentile(ps,90), pooled_s, np.median(pd), pooled_d, np.median(mL)
elig=n>=2**15
P(f"stocks with >= 2^15 events: {elig.sum()} (holding {n[elig].sum()/n.sum()*100:.1f}% of book events); with >= 2^17 (two 2^16 checkpoints): {(n>=2**17).sum()}")
P("survival per stock = mean over its checkpoint pairs (as r80); pooled = sum survivors / sum live over all pairs of the group; delta = sum delta bits / sum full bits")
for k,lab in (('14','2^14'),('16','2^16')):
    P(f" checkpoints every {lab} of the stock's own events, by MARKET activity decile (D1 = least active 10% of all 8,695 stocks):")
    P("  decile | stocks | events range       | med survival (p10-p90) | pooled surv | med delta/full | pooled delta/full | med mean live")
    for d in range(10):
        m=(dec==d)&elig; g=grp(m,k)
        if g is None: continue
        P(f"  D{d+1:<5}| {g[0]:6d} | {int(n[dec==d].min()):>8,}-{int(n[dec==d].max()):>9,} | {g[1]*100:5.1f}% ({g[2]*100:4.1f}-{g[3]*100:4.1f}) | {g[4]*100:9.1f}% | {g[5]*100:12.1f}% | {g[6]*100:15.1f}% | {g[7]:10.0f}")
    g=grp(elig,k); P(f"  all    | {g[0]:6d} |                    | {g[1]*100:5.1f}% ({g[2]*100:4.1f}-{g[3]*100:4.1f}) | {g[4]*100:9.1f}% | {g[5]*100:12.1f}% | {g[6]*100:15.1f}% | {g[7]:10.0f}")
    # deciles within eligible
    ei=np.where(elig)[0]; oo=ei[np.argsort(n[ei],kind='stable')]; edec=np.full(len(n),-1); edec[oo]=(np.arange(len(oo))*10)//len(oo)
    P(f" same, by activity decile WITHIN the eligible stocks (E1 least active):")
    for d in range(10):
        m=edec==d; g=grp(m,k)
        if g is None: continue
        P(f"  E{d+1:<5}| {g[0]:6d} | {int(n[m].min()):>8,}-{int(n[m].max()):>9,} | {g[1]*100:5.1f}% ({g[2]*100:4.1f}-{g[3]*100:4.1f}) | {g[4]*100:9.1f}% | {g[5]*100:12.1f}% | {g[6]*100:15.1f}% | {g[7]:10.0f}")
# event-weighted shares
for k in ('14','16'):
    nz=col('nz'+k); ok=elig&(nz>=1); pd=col('dbits'+k)/np.maximum(col('fbits'+k),1)
    P(f" K=2^{k}: share of eligible stocks' events in stocks with delta/full <= 10%: {n[ok&(pd<=.1)].sum()/n[ok].sum()*100:.1f}%, <= 20%: {n[ok&(pd<=.2)].sum()/n[ok].sum()*100:.1f}%, <= 50%: {n[ok&(pd<=.5)].sum()/n[ok].sum()*100:.1f}%; stocks with delta/full > 100% (delta bigger than full): {(ok&(pd>1)).sum()}")
# Q3 ranks
def pct(hh,q):
    c=np.cumsum(hh); return int(np.searchsorted(c, q*c[-1]))
def rstat(hh):
    t=hh.sum(); return f"{t:>12,} | {pct(hh,.5):6d} | {pct(hh,.9):6d} | {pct(hh,.99):7d}{'+' if pct(hh,.99)>=HB else ''} | {hh[:65].sum()/t*100:5.1f}% | {hh[:129].sum()/t*100:5.1f}% | {hh[:1025].sum()/t*100:5.1f}%"
P(''); P('Q3 RECENCY RANK of the referenced order among the stock live orders (1 = newest), E/C/X/D/U events')
P("  group   |      events  | median |    p90 |     p99 | <=64   | <=128  | <=1024")
mk=H[:10].sum(0); P("  market  | "+rstat(mk))
for d in range(10): P(f"  D{d+1:<7}| "+rstat(H[d]))
for i,t in enumerate('ECXDU'): P(f"  type {t}  | "+rstat(H[30+i]))
sd64=col('sd64').sum()/col('nref').sum(); sd128=col('sd128').sum()/col('nref').sum()
P(f"  for comparison, add-sequence distance (orders added since, dead or alive) <=64: {sd64*100:.1f}%, <=128: {sd128*100:.1f}% market-wide")
# top 20
P(''); P('TOP 20 STOCKS BY BOOK EVENTS')
P(" sym   |     events |  peak live | mean live@2^14 | surv 2^14 | delta 2^14 | surv 2^16 | delta 2^16 | rank p50/p90/p99 | <=64  | <=128")
for i in sorted(np.where(top>=0)[0], key=lambda i: top[i]):
    f=lambda k: col(k)[i]
    s14=f('ssurv14')/f('nz14'); d14=f('dbits14')/f('fbits14'); s16=f('ssurv16')/f('nz16'); d16=f('dbits16')/f('fbits16'); hh=H[10+top[i]]
    P(f" {sym[i]:<6}| {int(n[i]):>10,} | {int(peak[i]):>10,} | {f('sumL14')/f('nck14'):>14,.0f} | {s14*100:8.1f}% | {d14*100:9.1f}% | {s16*100:8.1f}% | {d16*100:9.1f}% | {pct(hh,.5):>4}/{pct(hh,.9):>4}/{pct(hh,.99):>6} | {hh[:65].sum()/hh.sum()*100:4.1f}% | {hh[:129].sum()/hh.sum()*100:4.1f}%")
open(D+'agg.txt','w').write('\n'.join(out)+'\n'); print('\n'.join(out))
