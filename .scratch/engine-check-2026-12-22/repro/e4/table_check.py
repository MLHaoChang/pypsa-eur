# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# Idea: the table gives E[z] (no stores) exactly, so E[x] = E[z] - E[z-x] <= E[z] - lower end of E[z-x]; z-x >= 0, no event of a whole period needed.
import numpy as np, re
from scipy.stats import chi2
from split_upper import split_upper, fay_feuer_upper
src=open('split_check.py').read().split("for k,(f,mu)")[0]; exec(src)
def ff_low(v,a):
    n=len(v); y=v.mean(); 
    if y<=0: return 0.
    var=(v**2).sum()/n**2; return var/(2*y)*chi2.ppf(a,2*y*y/var)
C["often 40%6h"]=(fixed([(.4,6),(.4,9),(.0003,300)]),None)
for N in (100_000,1_000_000): print("floor of the split at",N,"draws:",round(fay_feuer_upper(0,0,N,T/N,.0125),4))
for k,(f,_) in C.items():
    pool=np.concatenate([f(1_000_000) for _ in range(4)]); Ez=pool.mean()
    for store in (4.,24.,):
        x_=np.maximum(pool-store,0); m=x_.mean(); o=[]
        for n in (500,20000):
            U=np.array([Ez-ff_low((pool-x_)[r.integers(0,len(pool),n)],.025) for _ in range(300)])
            o.append(f"n={n}: below {np.sum(U<m-1e-12):2d}, median {np.median(U):.3f}, <=0.1: {np.sum(U<=.1):3d}")
        print(f"{k:13s} store {store:2.0f} true {m:.4f} | "+" | ".join(o),flush=True)
