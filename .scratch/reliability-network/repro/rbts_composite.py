# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway measurement script for ../spec.md. Prints; asserts nothing.
# The branch data (B) were typed from memory: source them from the 1989 RBTS paper before any test uses them.
# RBTS composite, constant peak: DC min-shed per distinct (branch state, G1, G2), against published full enumeration
import itertools,time,numpy as np
from collections import defaultdict
from scipy.optimize import linprog
B=[(1,3,.18,85,1.5),(2,4,.6,71,5),(1,2,.48,71,4),(3,4,.12,71,1),(3,5,.12,71,1),(1,3,.18,85,1.5),(2,4,.6,71,5),(4,5,.12,71,1),(5,6,.12,71,1)]
qb=[l*10/8760 for *_,l in B]
def dist(us):
    d={0:1.}
    for c,q in us:
        e=defaultdict(float)
        for k,p in d.items(): e[k+c]+=p*(1-q); e[k]+=p*q
        d=e
    return d
G1=dist([(40,.03),(40,.03),(20,.025),(10,.02)]); G2=dist([(40,.02)]+[(20,.015)]*4+[(5,.01)]*2)
D={2:20,3:85,4:40,5:20,6:20}
def shed(up,g1,g2,lim=True):
    # vars: g1,g2, theta1..6, shed2..6
    n=2+6+5; c=np.r_[np.zeros(8),np.ones(5)]; A=np.zeros((6,n)); b=np.zeros(6); Au=[];bu=[]
    A[0,0]=1;A[1,1]=1
    for k,(d,v) in enumerate(D.items()): A[d-1,8+k]=1; b[d-1]=v
    for i in up:
        f,t,x,r,_=B[i]; y=100/x
        A[f-1,2+f-1]-=y;A[f-1,2+t-1]+=y;A[t-1,2+t-1]-=y;A[t-1,2+f-1]+=y
        row=np.zeros(n);row[2+f-1]=y;row[2+t-1]=-y; Au+= [row,-row]; bu+=[r,r]
    bd=[(0,g1),(0,g2)]+[(-10,10)]*6+[(0,v) for v in D.values()]
    r=linprog(c,A_ub=np.array(Au) if Au else None,b_ub=bu if Au else None,A_eq=A,b_eq=b,bounds=bd,method='highs')
    return r.fun if r.status==0 else None
t=time.time(); st=[]
for m in range(512):
    pb=np.prod([qb[i] if m>>i&1 else 1-qb[i] for i in range(9)])
    for (g1,p1),(g2,p2) in itertools.product(G1.items(),G2.items()): st.append((pb*p1*p2,m,g1,g2))
st.sort(reverse=True); tot=sum(s[0] for s in st)
plc=ed=cov=0;n=0;bad=0
for p,m,g1,g2 in st:
    if time.time()-t>50: break
    s=shed([i for i in range(9) if not m>>i&1],g1,g2); n+=1; cov+=p
    if s is None: bad+=1; continue
    if s>1e-4: plc+=p; ed+=p*s
    if n in (50,200,1000,5000): print(n,'covered',cov,'PLC %',plc*100,'EDNS',ed,round(time.time()-t,1),'s')
print('states',len(st),'judged',n,'bad',bad,'covered',cov,'rest',tot-cov,'PLC % ',plc*100,'published 0.9475169 | EDNS MW',ed,'published 0.11676')
hl=sum(p1*p2 for g1,p1 in G1.items() for g2,p2 in G2.items() if g1+g2<185); print('generation only PLC %',hl*100)
