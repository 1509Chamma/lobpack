import json
from combine import R,H,stream_saving,size_saving
RS={h:json.load(open(f'res_{h}_slot.json')) for h in ['cb_BTC_09','cb_BTC_21']}
PK={'FULL':dict(pos='t3_rem3_prevrm',pos_first='cnt3',nb='prev4',na='nb4',size='AR_bin3_side',E=True),
    'LEAN':dict(pos='t3_remaining3',pos_first='cnt3',nb=None,na='nb4',size='AR_bin3',E=True),
    'SIZES':dict(pos=None,pos_first=None,nb=None,na=None,size='AR_bin3',E=True),
    'PRICES_LEAN':dict(pos='t3_remaining3',pos_first='cnt3',nb=None,na=None,size=None,E=False),
    'E_only':dict(pos=None,pos_first=None,nb=None,na=None,size='none',E=True)}
def pk_bytes(h,p,slotvar=False):
    d={}
    for s in ['pos','pos_first','nb','na']:
        d[s]=stream_saving(h,s,p[s]) if p[s] else 0
    if p['size']:
        if slotvar:
            t=0
            for x,y in zip(R[h]['blocks'],RS[h]['blocks']):
                base=x['size_sym']['none']+x['size_other']
                c=[base,x['size_sym'][p['size']]+x['size_other'],y['size_sym'][p['size']]+y['size_other'],y['size_sym_E'][p['size']]+y['size_other_E'],y['size_sym']['none']+y['size_other']]
                t+=min(c)-base
            d['size']=t
        else: d['size']=size_saving(h,p['size'],E=p['E'])
    else: d['size']=0
    return d
for name,p in PK.items():
    print(f'== package {name}: {p}')
    print('  hour        file B     saved B   %file   pos   first   nb    na    sizes  (bytes; - = smaller)  KB/hour')
    T0=T1=0
    for h in H:
        d=pk_bytes(h,p); F=R[h]['file']; s=sum(d.values()); T0+=F; T1+=s
        print(f"  {h:10s} {F:9d} {s:+9d} {100*s/F:+6.2f}% "+' '.join(f"{d[k]:+7d}" for k in ['pos','pos_first','nb','na','size'])+f"  {s/1024:+.1f}")
    print(f'  all        {T0:9d} {T1:+9d} {100*T1/T0:+6.2f}%')
    if p['size'] and p['size']!='none':
        for h in RS:
            d=pk_bytes(h,p,True); s=sum(d.values()); F=R[h]['file']
            print(f"  {h} with per-block plain/slot choice (slot kinds the writer now declines under its 3% rule): {s:+d} ({100*s/F:+.2f}% of today's file; slot alone is {100*(RS[h]['file']-F)/F:+.2f}%)")
