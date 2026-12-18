"""Direction 4 quick check: does price-time priority make executions predictable? For every execution (E, C), is the executed
order the front of the FIFO queue at the best price on its side, and what is its recency rank among all live orders?"""
import sys, numpy as np, heapq, os
from collections import defaultdict, deque
EV=np.dtype([('ts','<u8'),('ref','<u8'),('new_ref','<u8'),('shares','<u4'),('price','<u4'),('type','u1'),('side','u1')])
loc=sys.argv[1]; p=f'/home/claude/bench/data/itch/ev/{loc}.ev'; e=np.fromfile(p,EV)
info={}; levels={0:defaultdict(list),1:defaultdict(list)}; seq=0; live_seq=[]  # live arrival seqs for rank
import bisect
from sortedcontainers import SortedList
alive=SortedList(); front=0; tot=0; best=0; ranks=[]; ranks_front=[]
for ev in e.tolist():
    ts,ref,nref,sh,px,t,sd=ev
    if t in (65,70):
        s=1 if sd==66 else 0; info[ref]=[seq,s,px,sh]; levels[s][px].append(seq); alive.add(seq); seq+=1
    elif t==85:
        q,s,ppx,_=info.pop(ref); levels[s][ppx].remove(q); alive.remove(q)
        info[nref]=[seq,s,px,sh]; levels[s][px].append(seq); alive.add(seq); seq+=1
    elif t==68:
        q,s,ppx,_=info.pop(ref); levels[s][ppx].remove(q); alive.remove(q)
    else:
        q,s,ppx,rem=info[ref]
        if t in (69,67):
            tot+=1
            L=levels[s]; bp=max(k for k in L if L[k]) if s==1 else min(k for k in L if L[k])
            isfront= L[ppx][0]==q; isbest= ppx==bp
            if isfront and isbest: front+=1
            r=len(alive)-1-alive.index(q); ranks.append(r)
            if isfront and isbest: ranks_front.append(r)
        rem-=sh; info[ref][3]=rem
        if rem<=0:
            info.pop(ref); levels[s][ppx].remove(q); alive.remove(q)
r=np.array(ranks); rf=np.array(ranks_front)
lb=lambda x: np.mean(np.log2(x+1)*2+1)  # Elias-gamma-like cost proxy
print(f'locate {loc}: executions {tot} ({tot/len(e):.2%} of events); front of queue at best price {front/tot:.1%}; '
      f'recency rank median {np.median(r):.0f}, p90 {np.percentile(r,90):.0f}; proxy bits all {lb(r):.2f}, front-of-queue ones {lb(rf):.2f}')
