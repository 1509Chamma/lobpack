import numpy as np, ctypes as ct
L=ct.CDLL('/home/claude/bench/proto/r95/libarc_cnt.so')
L.arc_code.restype=ct.c_long
L.arc_code.argtypes=[ct.c_int,ct.c_long,ct.c_void_p,ct.c_void_p,ct.c_void_p,ct.c_void_p,ct.c_void_p,ct.c_long,ct.c_long,ct.c_int,ct.c_void_p]
for name,fl in (('by_BTC_09',82),('cb_ETH_09',2),('cb_BTC_09',2)):
    d=np.load(f'/home/claude/bench/proto/r94/cache/{name}.npz'); T,nb,na,P,q=d['T'],d['nb'],d['na'],d['P'],d['q']
    c=(T-T[0])//(600*10**9); cut=np.r_[0,np.flatnonzero(np.diff(c))+1,len(T)]; J=np.r_[0,np.cumsum(nb+na)]
    m0,m1=cut[0],cut[1]; j0,j1=J[m0],J[m1]
    nbb=np.ascontiguousarray(nb[m0:m1],np.uint32); nab=np.ascontiguousarray(na[m0:m1],np.uint32); Pb=np.ascontiguousarray(P[j0:j1]); qb=np.ascontiguousarray(q[j0:j1])
    buf=np.zeros((j1-j0)*16+4096,np.uint8); part=np.zeros(3,np.int64)
    ct.c_long.in_dll(L,'NCB').value=0; ct.c_long.in_dll(L,'NRAW').value=0
    L.arc_code(0,m1-m0,nbb.ctypes.data,nab.ctypes.data,Pb.ctypes.data,qb.ctypes.data,buf.ctypes.data,len(buf),0,fl,part.ctypes.data)
    n=j1-j0; print(name,'block0 rows',n,'binary decisions/row %.1f raw bits/row %.1f walk steps/row %.2f'%(ct.c_long.in_dll(L,'NCB').value/n,ct.c_long.in_dll(L,'NRAW').value/n,part[2]/n))
