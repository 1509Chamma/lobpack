import sys, struct, bisect
f=open(sys.argv[1],'rb'); N=int(sys.argv[2]); rec=struct.Struct('<QQQIIBB')
live={}; seqs=[]; seq=0; nref=le64=le128=0; n=0
while n<N:
    b=f.read(34)
    if len(b)<34: break
    ts,ref,nr,sh,px,t,sd=rec.unpack(b); t=chr(t); n+=1
    if t in 'AF':
        seq+=1; live[ref]=[seq,sh]; seqs.append(seq); continue
    o=live.get(ref)
    if o:
        r=len(seqs)-bisect.bisect_left(seqs,o[0])  # 1 = newest
        nref+=1; le64+=r<=64; le128+=r<=128
        if t in 'ECX':
            o[1]-=sh
            if o[1]<=0: del live[ref]; seqs.pop(bisect.bisect_left(seqs,o[0]))
        else: del live[ref]; seqs.pop(bisect.bisect_left(seqs,o[0]))
    if t=='U':
        seq+=1; live[nr]=[seq,sh]; seqs.append(seq)
print(n,nref,le64/nref,le128/nref, 'refs/events',nref/n)
