import json, numpy as np, sys
lp=json.load(open('lp.json'))
H=['cb_BTC_09','cb_BTC_21','cb_ETH_09','cb_ETH_21','by_BTC_09','by_BTC_21','by_ETH_10','by_ETH_21']
SZ=['size_sym','dollar_corr','samedollar_corr','escapes','dictionary','samedollar_row','bits_size']
PR=['pos_first','pos','bits_first','bits_pos','ref_bin','bits_ref']
R91={'by_BTC_09':(1265.9,1089.9,6.69/7.15),'cb_ETH_09':(1834.2,1663.6,16.49/16.91)}  # KB today, KB adaptive mixture, static ratio (r91)
out=[]; rows=[]
def P(s): out.append(s)
P('Per hour, bits per row (rows = price-level rows incl. removals); %% = share of lobpack file. "best adaptive" = best of the sequential models in run.py;')
P('"static ctx" = per-600s-block two-pass table estimate with contexts (6 bits/table entry), shown as change vs the same estimate of today\'s symbols.')
summary={}
for h in H:
    try: r=json.load(open(f'res_{h}.json'))
    except FileNotFoundError: continue
    L=lp[h]; st=L['streams']; n=L['rows']; M=L['msgs']; F=L['file']*8
    lp_pr=sum(st.get(k,0) for k in PR)*8; lp_ct=(st['nb']+st['nb_x']+st['na']+st['na_x'])*8
    lp_ns=L['rec_bits']['ns']; lp_gap=st['gap_high']*8+L['rec_bits']['gap']; lp_off=st['delay_high']*8+L['rec_bits']['off']
    lp_tx=st['time_record']*8-sum(L['rec_bits'].values())+st['time_escapes']*8
    lp_sz=sum(st.get(k,0) for k in SZ)*8; lp_ov=F-sum(st.values())*8
    p=r['prices']; c=r['counts']; t=r['times']
    pm={'book (carried)':p['book_carry']['total'],'book (reset per block)':p['book_reset']['total'],'mix book+lp symbols':p['mix_book_lp'],
        'lp symbols order0':p['lp_adapt0'],'lp symbols ctx':p['lp_adapt_ctx']}
    pbest=min(pm,key=pm.get)
    cbest=min(c['adaptive_ctx'],c['adaptive_order0'])
    nsb=min(r['ns']['adaptive_order0'],10*M)
    g1=min(t['gap_order0'],t['gap_prev'],t['gap_prev2'],t['gap_prev_rows']); o1=min(t['off_delay_prev'],t['off_ddelay_prev'],t['off_ddelay_prev_gap'])
    D1=g1+o1; D2=t['exstep_prev']+t['gap_given_exstep']
    tb=min(D1,D2,lp_gap+lp_off)
    st_pr_today=p['lp_static_1']; st_pr=min(p['lp_static_ctx6'],p['book_carry']['static_rank_code'])
    st_ct_today=c['static_1table']; st_ct=c['static_4tables']
    st_t_today=t['static_gap_1']+t['static_delay_1']; st_t=min(t['static_gap_8'],t['static_gap_4'])+min(t['static_delay_1'],t['static_dd_4'],t['static_dd_1'])
    P(f'\n{h}: file {L["file"]:,} B, {M:,} messages, {n:,} rows, {L["kept"]:,} kept, roundtrip {"ok" if L["roundtrip"] else "FAIL"}')
    P(f'  {"stream":30s} {"lobpack b/row":>13s} {"% file":>7s} {"best adaptive":>13s} {"gain %file":>10s}  {"static ctx vs today":>20s}  best model')
    def line(nm,a,b,stt,model):
        P(f'  {nm:30s} {a/n:13.2f} {100*a/F:6.1f}% {b/n if b is not None else float("nan"):13.2f} {100*(a-b)/F if b is not None else float("nan"):9.1f}%  {stt:>20s}  {model}')
    line('prices (level + removed flag)',lp_pr,pm[pbest],'%+.1f%% (%s)'%(100*(st_pr/st_pr_today-1),'rank code' if st_pr==p['book_carry']['static_rank_code'] else 'row idx x prev rem'),pbest)
    line('counts per side',lp_ct,cbest,'%+.1f%%'%(100*(st_ct/st_ct_today-1)),'ctx' if cbest==c['adaptive_ctx'] else 'order0')
    line('receive ns remainder',lp_ns,nsb,'0',f'{r["ns"]["distinct"]} distinct values')
    line('receive gap + exch offset',lp_gap+lp_off,tb,'%+.1f%%'%(100*(st_t/st_t_today-1)),'lobpack today' if tb==lp_gap+lp_off else ('gap|prev + offset model' if D1<=D2 else 'exch step|prev + gap|exch step'))
    P(f'  {"   (receive gap alone)":30s} {lp_gap/n:13.2f} {100*lp_gap/F:6.1f}% {g1/n:13.2f}')
    P(f'  {"   (exch offset alone)":30s} {lp_off/n:13.2f} {100*lp_off/F:6.1f}% {o1/n:13.2f}')
    P(f'  {"time escapes+padding":30s} {lp_tx/n:13.2f} {100*lp_tx/F:6.1f}%')
    if h in R91:
        a,b,sr=R91[h]; line('sizes (r91)',lp_sz,lp_sz*b/a,'%+.1f%% (r91)'%(100*(sr-1)),'r91 mixture')
    else: P(f'  {"sizes (not modelled here)":30s} {lp_sz/n:13.2f} {100*lp_sz/F:6.1f}%')
    P(f'  {"headers, tables, sections":30s} {lp_ov/n:13.2f} {100*lp_ov/F:6.1f}%')
    P(f'  {"total":30s} {F/n:13.2f}')
    bk=p['book_carry']
    P(f'  price detail: lobpack {lp_pr/n:.2f} b/row; book model {bk["total"]/n:.2f} = walk {bk["walk"]/n:.2f} + offsets {bk["offsets"]/n:.2f} + removed flag {bk["removed_flag"]/n:.2f};'
      f' book reset/block {p["book_reset"]["total"]/n:.2f}; mixture {p["mix_book_lp"]/n:.2f}; lp symbols adaptive order0 {p["lp_adapt0"]/n:.2f}, ctx {p["lp_adapt_ctx"]/n:.2f};'
      f' static: today est {st_pr_today/n:.2f}, ctx6 {p["lp_static_ctx6"]/n:.2f}, rank code {bk["static_rank_code"]/n:.2f}')
    ks=bk['kinds']; tot_=sum(ks.values())
    P(f'  rows by kind: existing level {ks["2"]/tot_:.1%} (k=0 {bk["share_k0_existing"]:.0%}, mean levels skipped {bk["mean_k_existing"]:.1f}), new price in a gap {ks["3"]/tot_:.1%}, new best {ks["1"]/tot_:.1%},'
      f' beyond last {ks["4"]/tot_:.2%}; removals of unknown levels {bk["ghost_removals"]:,} of {p["removed"]:,} removals')
    bkk=bk['by_kind']; P('  book bits/row by kind: '+', '.join(f'{nm} {bkk[k][1]/max(bkk[k][0],1):.2f}' for k,nm in (('2','existing'),('3','new in gap'),('1','new best'))))
    summary[h]=dict(F=F,n=n,pr=(lp_pr,pm[pbest]),ct=(lp_ct,cbest),t=(lp_gap+lp_off,tb),ns=(lp_ns,nsb),sz=lp_sz,st_pr=st_pr/st_pr_today-1,st_ct=st_ct/st_ct_today-1,st_t=st_t/st_t_today-1)
P('\nSummary, % of file saved per stream (best adaptive vs lobpack today), and static-ctx change of that stream:')
P(f'  {"hour":10s} {"prices":>8s} {"counts":>8s} {"times":>8s} {"ns":>6s}   {"prices %row":>11s} {"static pr":>9s} {"static ct":>9s} {"static t":>9s}')
for h,s in summary.items():
    g=lambda k:100*(s[k][0]-s[k][1])/s['F']
    P(f'  {h:10s} {g("pr"):7.1f}% {g("ct"):7.1f}% {g("t"):7.1f}% {g("ns"):5.1f}%   {100*(1-s["pr"][1]/s["pr"][0]):10.1f}% {100*s["st_pr"]:8.1f}% {100*s["st_ct"]:8.1f}% {100*s["st_t"]:8.1f}%')
print('\n'.join(out)); open('table.txt','w').write('\n'.join(out)+'\n')
