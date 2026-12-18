import json,sys
for name in sys.argv[1:]:
    r=json.load(open(f'res_{name}.json')); F=r['file']; B=r['blocks']
    print(f"== {name} file {F} rows {r['rows']} kept {r['kept']} slot blocks {sum(b['slot'] for b in B)}/{len(B)} eligE {sum(b['eligE'] for b in B)} switched {sum(b.get('E_switched',0) for b in B)}")
    for s in ['pos','pos_first','nb','na','size_sym']:
        base=sum(b[s]['none'] for b in B)
        out=[]
        for k in B[0][s]:
            if k=='none': continue
            v=sum(b[s][k] for b in B); vc=sum(min(b[s][k],b[s]['none']) for b in B)
            out.append((vc-base,k,v-base))
        out.sort()
        print(f"  {s:10s} base {base:9d}: "+'; '.join(f"{k} {d:+d} ({100*d/base:+.2f}%)" for d,k,_ in out[:14]))
    if any(b['slot'] for b in B):
        # E kind: size total with/without
        base=sum(b['size_sym']['none']+b['size_other'] for b in B)
        e=sum((b['size_sym_E']['none']+b['size_other_E']) if b['slot'] else (b['size_sym']['none']+b['size_other']) for b in B)
        print(f"  sizes total base {base}  +E {e-base:+d} ({100*(e-base)/base:+.2f}% of size bytes, {100*(e-base)/F:+.3f}% of file)")
        for k in B[0]['size_sym']:
            if k=='none':continue
            v=sum(min((b['size_sym_E'][k]+b['size_other_E']) if b['slot'] else 1e18, b['size_sym'][k]+b['size_other'], b['size_sym']['none']+b['size_other']) for b in B)
            print(f"     +E & {k:14s} {v-base:+8.0f} ({100*(v-base)/F:+.3f}% of file)",end='')
        print()
