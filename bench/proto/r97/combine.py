import json,sys
H=['by_BTC_09','by_BTC_21','by_ETH_10','by_ETH_21','cb_BTC_09','cb_BTC_21','cb_ETH_09','cb_ETH_21']
R={h:json.load(open(f'res_{h}.json')) for h in H}
def stream_saving(h,s,k,choose=True):
    B=R[h]['blocks']; return sum((min(b[s][k],b[s]['none']) if choose else b[s][k])-b[s]['none'] for b in B)
def size_saving(h,k,E=True,choose=True):
    B=R[h]['blocks']; t=0
    for b in B:
        base=b['size_sym']['none']+b['size_other']; opts=[b['size_sym'][k]+b['size_other']]
        if E and b['slot']: opts+= [b['size_sym_E'][k]+b['size_other_E'], b['size_sym_E']['none']+b['size_other_E']]
        t+=(min(opts+[base]) if choose else opts[-2] if (E and b['slot']) else opts[0])-base
    return t
out=[]
if __name__=='__main__':
    print('Ranking options per stream by total saving over the 8 dev hours (per-block choice), % of that stream:')
    for s in ['pos','pos_first','nb','na','size_sym']:
        tot_base=sum(sum(b[s]['none'] for b in R[h]['blocks']) for h in H)
        rk=sorted(((sum(stream_saving(h,s,k) for h in H),k) for k in R[H[0]]['blocks'][0][s] if k!='none'))
        print(f'  {s:10s} base {tot_base}: '+'; '.join(f'{k} {100*v/tot_base:+.2f}%' for v,k in rk[:8]))
    tb=sum(sum(b['size_sym']['none']+b['size_other'] for b in R[h]['blocks']) for h in H)
    rk=sorted(((sum(size_saving(h,k) for h in H),k) for k in R[H[0]]['blocks'][0]['size_sym'] if k!='none'))
    print(f'  sizes+E    base {tb} (all size streams): '+'; '.join(f'{k} {100*v/tb:+.2f}%' for v,k in rk[:8]))
    print('  sizes E only: '+' '.join(f"{h} {100*size_saving(h,'none')/R[h]['file']:+.3f}%" for h in H))
