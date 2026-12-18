import numpy as np
D='full/'
rows=[l.rstrip('\n').split('\t') for l in open(D+'stocks.tsv')]; h=rows[0]; rows=rows[1:]
col=lambda k: np.array([float(r[h.index(k)]) for r in rows])
n=col('n'); out=[]; P=out.append
P("Q2b SURVIVAL BY BOOK DEPTH (mean live orders at the stock's checkpoints), stocks with >= 2^15 events (2^16: >= 2^17)")
for k,K in (('14',2**14),('16',2**16)):
    nz=col('nz'+k); ok=(n>=2**15)&(nz>=1); mL=col('sumL'+k)/np.maximum(col('nck'+k),1)
    ps=col('ssurv'+k)/np.maximum(nz,1); pd=col('dbits'+k)/np.maximum(col('fbits'+k),1)
    P(f" K=2^{k}: mean live | stocks | events share | med survival (p10-p90) | pooled surv | med delta/full | pooled delta/full | median K/live")
    for lo,hi in ((0,128),(128,256),(256,512),(512,1024),(1024,2048),(2048,4096),(4096,8192),(8192,1e9)):
        m=ok&(mL>=lo)&(mL<hi)
        if m.sum()==0: continue
        P(f"   {int(lo):>5}-{('max' if hi>1e8 else str(int(hi))):<5} | {m.sum():6d} | {n[m].sum()/n[ok].sum()*100:10.1f}% | {np.median(ps[m])*100:5.1f}% ({np.percentile(ps[m],10)*100:4.1f}-{np.percentile(ps[m],90)*100:4.1f}) | {col('snum'+k)[m].sum()/col('sden'+k)[m].sum()*100:9.1f}% | {np.median(pd[m])*100:12.1f}% | {col('dbits'+k)[m].sum()/col('fbits'+k)[m].sum()*100:15.1f}% | {np.median(K/mL[m]):8.0f}")
    r=np.corrcoef(np.log(mL[ok]),ps[ok])[0,1]; r2=np.corrcoef(np.log(n[ok]),ps[ok])[0,1]
    P(f"   correlation of per-stock survival with log(mean live) {r:.2f}, with log(events) {r2:.2f}")
open(D+'agg2.txt','w').write('\n'.join(out)+'\n'); print('\n'.join(out))
