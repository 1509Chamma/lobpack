"""Builds the r95 tables from res_<hour>_b{2,3,130}.json."""
import json
H='by_BTC_09 by_BTC_21 by_ETH_10 by_ETH_21 cb_BTC_09 cb_BTC_21 cb_ETH_09 cb_ETH_21'.split()
R94={'cb_BTC_09':8.13,'cb_BTC_21':8.25,'cb_ETH_09':5.26,'cb_ETH_21':5.18,'by_BTC_09':4.13,'by_BTC_21':4.18,'by_ETH_10':3.65,'by_ETH_21':3.60}
R91={'cb_ETH_09':1663.6e3,'by_BTC_09':1089.9e3}
IDEAL_FILE={'cb_ETH_09':-9.5,'by_BTC_09':-14.5}
L=[]; p=L.append
p('A. Whole file, bytes per hour (archive = lobpack other streams + adaptive price+size streams + 8 B per block for lengths; fast = no mixing)')
p('%-10s %9s %10s %10s %7s %7s %10s %7s'%('hour','rows','lobpack B','archive B','change','mix','price-only','ideal'))
for h in H:
    a=json.load(open(f'res_{h}_b2.json')); m=json.load(open(f'res_{h}_b3.json')); po=json.load(open(f'res_{h}_b130.json')); lp=a['lobpack']
    pof=lp['file']-lp['price']+po['arc_price']+po['arc_size']+36*len(po['blocks'])+1*len(po['blocks'])+8*len(po['blocks'])
    pof=lp['file']-lp['price']+po['arc_bytes']+8*len(po['blocks'])
    idl=('%+.1f%%'%IDEAL_FILE[h]) if h in IDEAL_FILE else '-'
    p('%-10s %9d %10d %10d %+6.1f%% %+6.1f%% %+9.1f%% %7s'%(h,a['rows'],lp['file'],a['archive_file'],100*(a['archive_file']/lp['file']-1),100*(m['archive_file']/lp['file']-1),100*(pof/lp['file']-1),idl))
p('')
p('B. Streams: real bytes against lobpack today and against the idealised estimates (r94 prices, r91 sizes), fast coder')
p('%-10s %10s %10s %7s %8s %8s %8s | %10s %10s %7s %10s %7s'%('hour','lp price','arc price','change','lp b/row','arc b/row','r94 ideal','lp size','arc size','change','r91 ideal','vs ideal'))
for h in H:
    a=json.load(open(f'res_{h}_b2.json')); lp=a['lobpack']; n=a['rows']
    r91=R91.get(h);
    p('%-10s %10d %10d %+6.1f%% %8.2f %8.2f %8.2f | %10d %10d %+6.1f%% %10s %7s'%(h,lp['price'],a['arc_price'],100*(a['arc_price']/lp['price']-1),8*lp['price']/n,8*a['arc_price']/n,R94[h],
      lp['size'],a['arc_size'],100*(a['arc_size']/lp['size']-1),('%d'%r91) if r91 else '-',('%+.1f%%'%(100*(a['arc_size']/r91-1))) if r91 else '-'))
p('(arc price/size bytes are the two range-coder streams; the 32 B side-range header, 4 B split length and 1 B variant byte per block are in "archive B" above.)')
p('')
p('C. Speed, ns per row, one thread, best of 3 (fast) / best of 2 (mix) per block, whole hour; lobpack = obf6.read of the same file in the same process, best of 3')
p('%-10s %8s %8s %8s %8s %9s %9s %8s %s'%('hour','dec fast','enc fast','dec mix','dec price','enc select','lp read','slowdown','load (1/5/15 min) at end'))
for h in H:
    a=json.load(open(f'res_{h}_b2.json')); m=json.load(open(f'res_{h}_b3.json')); po=json.load(open(f'res_{h}_b130.json'))
    p('%-10s %8.0f %8.0f %8.0f %8.0f %9.0f %9.1f %7.0fx  %s'%(h,a['dec_ns_row'],a['enc_ns_row'],m['dec_ns_row'],po['dec_ns_row'],a['select_ns_row'],a['lobpack_read_ns_row'],a['dec_ns_row']/a['lobpack_read_ns_row'],' '.join('%.2f'%x for x in a['load'])))
p('("dec price" = price streams adaptive, sizes left to lobpack (their decode time not included); "enc select" = trying 4 size-chain variants per block and keeping the smallest.)')
p('')
p('D. Variant chosen per block (fast): '+'; '.join('%s %s'%(h,sorted(set(json.load(open(f"res_{h}_b2.json"))["block_flags"]))) for h in H))
p('   flags: 2 = all size options on; 82 = no copy-by-distance and no same-dollar (Bybit); bit 0 = mixing.')
print('\n'.join(L)); open('tables.txt','w').write('\n'.join(L)+'\n')
