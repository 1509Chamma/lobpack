import os,sys,json
os.environ['OBF_THREADS']='1';sys.path.insert(0,'/home/claude');sys.path.insert(0,'/home/claude/bench')
import numpy as np, harness as h
from obf import obf6
from exact import args,cuts
for n in ['cb_ETH_09','cb_ETH_21','cb_BTC_09','cb_BTC_21','by_BTC_09','by_BTC_21','by_ETH_10','by_ETH_21']:
    _,t=h.tables(n);T,ex,nb,na,P,q=args(t);J=np.r_[0,np.cumsum(nb+na)];cut=cuts(T,600);i=0
    e=cut[i]+(cut[i+1]-cut[i])//10;m=slice(cut[i],e);j=slice(J[cut[i]],J[e])
    f=lambda sl,rf:len(obf6.encode_block(T[m],ex[m],nb[m],na[m],P[j],q[j],19,None,rf,sl,None)[0])
    pr={k:f(*k) for k in [(False,False),(False,True),('undo',False),('undo',True)]}
    R=json.load(open(f'out_{n}.json'))['L600']['size_matrix']
    full=[ (R['plain/%s/refs'%s][b]/R['plain/%s/norefs'%s][b]) for b in range(6) for s in (['delay'] if n.startswith('cb') else ['step'])]
    fullu=[ (R['undo/%s/refs'%s][b]/R['undo/%s/norefs'%s][b]) for b in range(6) for s in (['delay'] if n.startswith('cb') else ['step'])]
    print(n,'prefix refs/norefs plain %.4f undo %.4f'%(pr[(False,True)]/pr[(False,False)],pr[('undo',True)]/pr[('undo',False)]),'| full blocks plain',[round(x,4) for x in full],'undo',[round(x,4) for x in fullu])
    if n.startswith('cb_BTC'):
        for k in ['plain/delay/norefs','undo/delay/norefs','plain/delay/refs','undo/delay/refs','slot/delay/refs']: print('   ',k,sum(R[k]))
