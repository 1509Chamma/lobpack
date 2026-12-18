import json
from combine import R,H
from package2 import C,s_sav,z_sav
RS={h:json.load(open(f'res_{h}_slot.json')) for h in ['cb_BTC_09','cb_BTC_21']}
def pmap(h,k):  # pos with map, option possibly only in C
    t=0
    for b,c in zip(R[h]['blocks'],C[h]):
        o=[b['pos']['none'],c['pos|'+k][0]]+([b['pos'][k]] if k in b['pos'] else []); t+=min(o)-b['pos']['none']
    return t
PK={'A_chainfree':'t4_rem3','B_full':'t3_rem3_prevrm','B2_full24':'t4_rem3_prevrm'}
rows=[]
for nm,pk in PK.items():
    print(f'== {nm}: pos {pk} (+map), pos_first side_cnt3 (+map), na by min(nb,3), nb by previous nb, sizes AR x bin3 x side (+map) + E kind')
    print('  hour         file B   saved B   %file  KB/h |   pos   first    na    nb   sizes')
    T0=T1=0
    for h in H:
        d=dict(pos=pmap(h,pk),first=s_sav(h,'pos_first','side_cnt3'),na=s_sav(h,'na','nb4'),nb=s_sav(h,'nb','prev4'),sizes=z_sav(h,'AR_bin3_side'))
        s=sum(d.values()); F=R[h]['file']; T0+=F; T1+=s
        print(f"  {h:10s} {F:9d} {s:+9d} {100*s/F:+6.2f}% {s/1000:+6.1f} | "+' '.join(f'{v:+7d}' for v in d.values()))
    print(f'  all        {T0:9d} {T1:+9d} {100*T1/T0:+6.2f}%  (mean {T1/8/1000:+.1f} KB per hour)')
