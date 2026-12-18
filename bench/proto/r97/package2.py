"""packages with context maps: per block min(today, plain split, context-mapped split); sizes also with E."""
import json
from combine import R,H
C={h:json.load(open(f'cmap_{h}.json')) for h in H}
def s_sav(h,s,k,usemap=True):
    t=0
    for b,c in zip(R[h]['blocks'],C[h]):
        o=[b[s]['none'],b[s][k]]+([c[f'{s}|{k}'][0]] if usemap else []); t+=min(o)-b[s]['none']
    return t
def z_sav(h,k,usemap=True,E=True):
    t=0
    for b,c in zip(R[h]['blocks'],C[h]):
        base=b['size_sym']['none']+b['size_other']; o=[base,b['size_sym'][k]+b['size_other']]
        if usemap: o.append(c[f'size_sym|{k}'][0]+b['size_other'])
        if E and b['slot']:
            o+=[b['size_sym_E']['none']+b['size_other_E'],b['size_sym_E'][k]+b['size_other_E']]
            if usemap: o.append(c[f'size_symE|{k}'][0]+b['size_other_E'])
        t+=min(o)-base
    return t
def z_sav_x(h,k):   # sizes contexts that only exist with a map (not in step2)
    t=0
    for b,c in zip(R[h]['blocks'],C[h]):
        base=b['size_sym']['none']+b['size_other']; o=[base,c[f'size_sym|{k}'][0]+b['size_other']]
        if b['slot']: o+=[b['size_sym_E']['none']+b['size_other_E'],c[f'size_symE|{k}'][0]+b['size_other_E']]
        t+=min(o)-base
    return t
if __name__=='__main__':
    TOT=sum(R[h]['file'] for h in H)
    print('Per stream, sum over 8 hours (bytes; % of all files): plain split vs with context map')
    for s,k in [('pos','t3_rem3_prevrm'),('pos','t4_rem3_prevrm'),('pos','t3_remaining3'),('pos','t4_rem3'),('pos_first','cnt3'),('pos_first','side_cnt3'),('na','nb4'),('nb','prev4')]:
        a=sum(s_sav(h,s,k,False) for h in H) if k in R[H[0]]['blocks'][0][s] else None; b_=sum(s_sav(h,s,k,True) for h in H) if k in R[H[0]]['blocks'][0][s] else None
        print(f'  {s:9s} {k:16s} split {a:+8d} ({100*a/TOT:+.3f}%)  +map {b_:+8d} ({100*b_/TOT:+.3f}%)' if a is not None else f'  {s} {k} n/a')
    for k in ['AR_bin3','AR_bin3_side']:
        a=sum(z_sav(h,k,False) for h in H); b_=sum(z_sav(h,k,True) for h in H); print(f'  sizes+E   {k:16s} split {a:+8d} ({100*a/TOT:+.3f}%)  +map {b_:+8d} ({100*b_/TOT:+.3f}%)')
    for k in ['AR_bin5_side','AR_bin5_H2_side','AR_bin3_prm_side']:
        b_=sum(z_sav_x(h,k) for h in H); print(f'  sizes+E   {k:16s} map only {b_:+8d} ({100*b_/TOT:+.3f}%)')
    # map groups used
    import numpy as np
    for k in ['pos|t3_rem3_prevrm','pos|t3_remaining3','size_sym|AR_bin3_side','size_symE|AR_bin3_side']:
        g=[c[k][1] for h in H for c in C[h] if k in c]; print(f'  tables after merging, {k}: mean {np.mean(g):.1f}, range {min(g)}-{max(g)}')
