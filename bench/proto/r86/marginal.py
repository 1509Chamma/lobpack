import json
H=['cb_ETH_09','cb_ETH_21','cb_BTC_09','cb_BTC_21','by_BTC_09','by_BTC_21','by_ETH_10','by_ETH_21']
T=0;M=0;E=0
for n in H:
    r=json.load(open(f'out_{n}.json'));L=r['L600'];S=L['size_matrix'];nb=L['blocks'];tot=L['hdr'];ch=[]
    for b in range(nb):
        def sz(k,rf): return min(S[f'{k}/{s}/{rf}'][b] for s in ('delay','step'))
        cur=('plain','norefs');cs=sz(*cur)
        while True:
            cands=[]
            if cur[0]=='plain': cands.append(('undo',cur[1]))
            if cur[1]=='norefs': cands.append((cur[0],'refs'))
            ok=[c for c in cands if sz(*c)<0.97*cs]
            if not ok: break
            cur=min(ok,key=lambda c:sz(*c));cs=sz(*cur)
        tot+=cs;ch.append('+'.join(cur))
    T+=r['today'];M+=tot;E+=L['exact_all_nothr']
    print(f"{n:10} today {r['today']:8d} marginal-3% {tot:8d} ({100*(tot-r['today'])/r['today']:+.2f}%) exact {100*(L['exact_all_nothr']-r['today'])/r['today']:+.2f}%  {set(ch)}")
print('ALL',T,M,f'{100*(M-T)/T:+.2f}%',f'exact {100*(E-T)/T:+.2f}%')
