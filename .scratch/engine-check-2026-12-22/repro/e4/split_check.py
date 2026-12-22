# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
import numpy as np, sys
from split_upper import split_upper
r=np.random.default_rng(11); T=8760.
def outages(n,q,m,K=6):
    "start,end (n,K) of outages in [0,T], stationary exponential chain"
    up=m*(1-q)/q; t=np.zeros(n); S=np.full((n,K),T);E=S.copy(); down=r.random(n)<q
    first=np.where(down,0.,r.exponential(up,n))
    t=first
    for k in range(K):
        s=np.minimum(t,T); e=np.minimum(s+r.exponential(m,n),T); S[:,k]=s;E[:,k]=e; t=e+r.exponential(up,n)
    return S,E
def A(n):
    S,E=outages(n,.0012,500.); return np.clip(np.minimum(E,1400)-np.maximum(S,1000),0,None).sum(1)
def B(n):
    S,E=outages(n,.0057,500.); U,V=outages(n,.0057,500.); z=np.zeros(n)
    for i in range(6):
        for j in range(6): z+=np.clip(np.minimum(E[:,i],V[:,j])-np.maximum(S[:,i],U[:,j]),0,None)
    return z
def mix(ps):
    def f(n):
        z=np.zeros(n)
        for p,h in ps: z+=(r.random(n)<p)*r.exponential(h,n)
        return np.minimum(z,T)
    return f
def fixed(ps):
    def f(n):
        z=np.zeros(n)
        for p,h in ps: z+=(r.random(n)<p)*h
        return z
    return f
C={"A":(A,.48),"B":(B,.0057**2*T),"5%.1+.28%126":(fixed([(.05,.1),(.0028,126)]),None),"5%.1+.07%126":(fixed([(.05,.1),(.0007,126)]),None),
"30%2+.28%126":(fixed([(.3,2),(.0028,126)]),None),".28%126":(fixed([(.0028,126)]),None),".003%500":(fixed([(3e-5,500)]),None),"exp mix":(mix([(.2,3),(.004,80),(.0002,600)]),None)}
for k,(f,mu) in C.items():
    pool=np.concatenate([f(1_000_000) for _ in range(4)]); mu0=pool.mean(); mu=mu or mu0
    # stores that cut every event short by up to 4 h
    for store in (0,4.):
        x_=np.maximum(pool-store,0); m=x_.mean() if store else mu
        lo=0;ps=0;U=[]
        for s in range(300):
            i=r.integers(0,len(pool),500); u,c=split_upper(x_[i],pool[i],pool[r.integers(0,len(pool),100_000)],pool[r.integers(0,len(pool),20_000)],T); U.append(u)
        U=np.array(U); print(f"{k:14s} store {store:.0f} true {m:.4f} below {np.sum(U<m):3d}/300  <=0.1 goal {np.sum(U<=.1):3d}  median upper {np.median(U):.3f} ({np.median(U)/max(m,1e-9):.2f}x)",flush=True)
