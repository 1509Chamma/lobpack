import json,glob,collections
H=['cb_ETH_09','cb_ETH_21','cb_BTC_09','cb_BTC_21','by_BTC_09','by_BTC_21','by_ETH_10','by_ETH_21']
R={n:json.load(open(f'out_{n}.json')) for n in H}
def pct(a,b): return 100*(a-b)/b
print('== 10-min blocks: bytes and % against today')
print(f"{'hour':10} {'today':>9} {'fullinfo':>9} {'ex_pu3':>7} {'ex_pu0':>7} {'ex_noref':>8} {'ex_all3':>7} {'ex_all0':>7} {'fixhr':>7} {'stream':>7}  ok")
tot=collections.Counter()
for n in H:
    r=R[n];L=r['L600'];t=r['today'];fx=min(L['fixed'].values())
    vals=[L['fullinfo_rule'],L['exact_pu_step_thr3'],L['exact_pu_step_nothr'],L['exact_all_norefs_nothr'],L['exact_all_thr3'],L['exact_all_nothr'],fx,L['perstream_bound']]
    for k,v in zip(['today','fi','pu3','pu0','noref','all3','all0','fix','ps'],[t]+vals): tot[k]+=v
    print(f"{n:10} {t:9d} {pct(vals[0],t):+9.2f} "+' '.join(f"{pct(v,t):+7.2f}" for v in vals[1:6])+f" {pct(fx,t):+7.2f} {pct(vals[7],L['exact_pu_step_nothr']):+7.2f}  {r['today_ok'] and L['exact_all_nothr_ok'] and L['exact_pu_step_thr3_ok']}")
t=tot['today'];print('ALL       ',t,' '.join(f"{pct(tot[k],t):+7.2f}" for k in ['fi','pu3','pu0','noref','all3','all0','fix']))
print('\n== chosen combos (exact_all_nothr) and step-estimate loss, prefix ratio, block undo/plain ratios')
for n in H:
    L=R[n]['L600'];print(n,collections.Counter(L['exact_all_nothr_choice']).most_common(),'| thr3:',collections.Counter(L['exact_all_thr3_choice']).most_common())
    print('   today kind',L['fullinfo_kind'],'prefix',L['prefix_ratio'],'block u/p',L['block_ratio_undo_plain'],'step est wrong',L['step_est_wrong'],'loss B',L['step_est_loss_bytes'])
    fx=L['fixed'];b=min(fx,key=fx.get);print('   best fixed',b,fx[b])
print('\n== best single fixed combo across all hours (sum)')
agg=collections.Counter()
for n in H:
    for k,v in R[n]['L600']['fixed'].items(): agg[k]+=v
for k,v in sorted(agg.items(),key=lambda x:x[1])[:6]: print(f'  {k:24} {v:10d} {pct(v,tot["today"]):+.2f}%')
for n in H:
    best=min(agg,key=agg.get);print(f'  {n}: global-best fixed {best} vs exact_all0 {pct(R[n]["L600"]["fixed"][best],R[n]["L600"]["exact_all_nothr"]):+.2f}%')
print('\n== block length (exact_all_nothr and exact_pu_step_thr3), % against 10 min same rule')
for k in ['exact_pu_step_thr3','exact_all_nothr']:
    print(k);tl=collections.Counter()
    for n in H:
        b=R[n]['L600'][k];row=[]
        for L in (300,600,1200,1800,3600): v=R[n][f'L{L}'][k];tl[L]+=v;row.append(f"{pct(v,b):+6.2f}")
        print(f'  {n:10}',' '.join(row),' blocks',[R[n][f"L{L}"]["blocks"] for L in (300,600,1200,1800,3600)])
    print('  ALL       ',' '.join(f"{pct(tl[L],tl[600]):+6.2f}" for L in (300,600,1200,1800,3600)))
