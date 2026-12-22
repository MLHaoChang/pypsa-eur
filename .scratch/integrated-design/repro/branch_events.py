# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway check of ../spec.md, "Branch outages inside the simulation". Small cases with one genset, one battery and one
# or two branches, 8760 h. EXACT: the full Markov chain over (genset, branches, state of charge). AFTER: the network plan's
# first form, branch states added to a finished simulation that keeps its battery power. INSIDE: whole branch histories
# drawn, stratified by the number of branch outages in the year, dispatched again hour by hour. Prints, and asserts INSIDE.
import itertools,sys,time
import numpy as np
H=8760; L=10.; P=10.; E=40.; dE=2.           # load, battery power, battery energy, grid of the charge (all flows are multiples)
G=12.                                         # genset, 2 MW of surplus to charge with
def rates(q,r): return q/((1-q)*r),1/r        # p_fail, p_repair per hour: mc.transition_probs
UNIT=(.05,50.)
def tr(lam,r): q=lam*r/(8760+lam*r); return q,r
T=tr(.0062,336.)
# case: branches, and genset MW that reach the load, battery reachable?, for a tuple of branch states (True = up)
CASES={
 'A genset behind one branch':        ([T],   lambda b:(G if b[0] else 0.,True)),
 'B two branches of 6 MW in parallel':([T,T], lambda b:(min(G,6.*sum(b)),True)),
 'C battery behind a branch':         ([T],   lambda b:(G,b[0])),
 'D as B, repair 2000 h, 10x rate':   ([tr(.062,2000.)]*2, lambda b:(min(G,6.*sum(b)),True)),
 'E as A, 1 outage a year of 6 h':    ([tr(1.,6.)], lambda b:(G if b[0] else 0.,True)),
 'F one branch out leaves no surplus to charge; genset out 4 h at a time': ([tr(.05,2000.)], lambda b:(G if b[0] else 10.,True)),
}
UNITS={'F':(.05,4.)}
def step(cap,batt,soc):                       # greedy, as mc._dispatch; arrays
    need=np.maximum(L-cap,0); give=np.minimum(np.minimum(P,soc),need)*batt
    take=np.minimum(np.minimum(P,E-soc),np.maximum(cap-L,0))*batt
    return need-give,soc-give+take,give
def exact(br,net,unit):
    S=list(itertools.product((True,False),repeat=1+len(br))); ks=np.arange(int(E/dE)+1); ch=[unit]+br
    M=np.ones((len(S),len(S))); pi=np.ones(len(S))
    for i,s in enumerate(S):
        for c,(q,r) in enumerate(ch):
            f,g=rates(q,r); pi[i]*=(1-q) if s[c] else q
            for j,t in enumerate(S): M[i,j]*=((1-f) if t[c] else f) if s[c] else (g if t[c] else 1-g)
    x=np.zeros((len(S),len(ks))); x[:,-1]=pi; lole=eue=0.
    D=[]
    for s in S:
        cap,ba=net(s[1:]); cap=cap if s[0] else 0.
        sh,so,_=step(np.full(len(ks),cap),ba,ks*dE); D.append((sh,np.rint(so/dE).astype(int)))
    m=len(ks); A=np.zeros((len(S)*m,)*2)                              # dispatch, then the next hour's states
    for i,(sh,k) in enumerate(D):
        for a in range(m): A[[j*m+k[a] for j in range(len(S))],i*m+a]=M[i]
    v=x.ravel(); sh=np.concatenate([d[0] for d in D])
    for h in range(H): lole+=v@(sh>1e-9); eue+=v@sh; v=A@v
    return lole,eue
def chain(rng,q,r,n):
    f,g=rates(q,r); u=rng.random((H,n)); o=np.empty((H,n),bool); s=u[0]>=q; o[0]=s
    for h in range(1,H): s=(s&(u[h]>=f))|(~s&(u[h]<g)); o[h]=s
    return o
def counts(br,K):                             # exact P(k outages of any branch touch the year), k = 0..K-1 and the rest
    tot=np.array([1.]+[0.]*K)
    for q,r in br:
        f,g=rates(q,r); up=np.zeros(K+1); dn=np.zeros(K+1); up[0]=1-q; dn[1]=q
        for h in range(1,H):
            nd=dn*(1-g); nd[1:]+=up[:-1]*f; nd[K]+=up[K]*f; up,dn=up*(1-f)+dn*g,nd
        p=up+dn; new=np.zeros(K+1)
        for a in range(K+1):
            for b in range(K+1): new[min(a+b,K)]+=tot[a]*p[b]
        tot=new
    return tot
def histories(rng,br,want,k,K):               # `want` year histories with exactly k outages (k = K: K or more), by rejection
    out=[]
    while len(out)<want:
        m=200000; ev=[]
        for q,r in br:
            f,g=rates(q,r); t=np.where(rng.random(m)<q,0,rng.geometric(f,m)); e=[]
            while (t<H).any(): d=rng.geometric(g,m); e.append((t.copy(),np.minimum(t+d,H))); t=np.minimum(t+d+rng.geometric(f,m)-0,1<<40)
            ev.append(e)
        n=sum(((a<H).astype(int) for e in ev for a,_ in e),np.zeros(m,int))
        for i in np.flatnonzero(n==k if k<K else n>=k): out.append([[(a[i],b[i]) for a,b in e if a[i]<H] for e in ev])
    return out[:want]
def run(up,net,bstate):                       # bstate None: every branch up, else (H,n,branches) bool
    n=up.shape[1]; soc=np.full(n,E); sh=np.empty((H,n)); gv=np.empty((H,n)); nb=0 if bstate is None else bstate.shape[2]
    combos=[] if bstate is None else [(c,net(c)) for c in itertools.product((True,False),repeat=nb)]
    full=net((True,)*8 if bstate is None else (True,)*nb) if bstate is None else None
    for h in range(H):
        if bstate is None: cap,ba=full
        else:
            cap=np.zeros(n); ba=np.zeros(n,bool)
            for c,(cc,bb) in combos: m=(bstate[h]==c).all(1); cap[m]=cc; ba[m]=bb
        sh[h],soc,gv[h]=step(np.where(up[h],cap,0.),ba,soc)
    return sh,gv
def main(n=2000,only='',seed=1):
    K=3
    for name,(br,net0) in CASES.items():
        if only and name[0] not in only: continue
        net=lambda b:net0(b[:len(br)]); rng=np.random.default_rng(seed); unit=UNITS.get(name[0],UNIT); ex=exact(br,net,unit); t=time.time()
        up=chain(rng,*unit,n); sh,gv=run(up,net,None); base=((sh>1e-9).sum(0),sh.sum(0))
        # AFTER: every branch state with its stationary probability, battery at the power of the finished run
        a=np.zeros(2)
        for b in itertools.product((True,False),repeat=len(br)):
            p=np.prod([1-q if s else q for (q,_),s in zip(br,b)]); cap,ba=net(b)
            s=np.maximum(L-np.where(up,cap,0.)-gv*ba,0); a+=p*np.array([(s>1e-9).sum()/n,s.sum()/n])
        # INSIDE: E[no branch out] + sum over k of P(k) x E[difference to the same unit draw]
        pk=counts(br,K); est=np.array([base[0].mean(),base[1].mean()]); var=np.array([base[0].var()/n,base[1].var()/n]); dvar=0
        left=0.
        for k in range(1,K+1):
            if pk[k:].sum()*H<1e-2: left=pk[k:].sum()*H; break      # cannot matter: bounded in the upper end, not drawn
            hist=histories(rng,br,n,k,K); bs=np.ones((H,n,len(br)),bool)
            for i,e in enumerate(hist):
                for j,l in enumerate(e):
                    for s0,s1 in l: bs[s0:s1,i,j]=False
            s,_=run(up,net,bs); d=np.array([(s>1e-9).sum(0)-base[0],s.sum(0)-base[1]]); est+=pk[k]*d.mean(1); dvar=dvar+pk[k]**2*d.var(1)/n
        se=np.sqrt(var+dvar)
        print(f'\n{name}: P(k outages in the year) '+' '.join('%.2e'%v for v in pk)+f'  not drawn: at most {left:.1e} h/yr  [{time.time()-t:.0f} s]')
        print('            LOLE h/yr   EENS MWh/yr   network share LOLE, EENS'); b0=exact([],lambda b:net((True,)*8),unit)
        for l,v in (('exact',ex),('after',a),('inside',est)): 
            ref=b0 if l=='exact' else (base[0].mean(),base[1].mean()); print(f'  {l:7s} {v[0]:10.3f} {v[1]:12.2f}   {v[0]-ref[0]:+8.4f} {v[1]-ref[1]:+9.3f}'+(f'   +- {1.96*np.sqrt(dvar)[0]:.4f} {1.96*np.sqrt(dvar)[1]:.3f}' if l=='inside' else ''))
        net_ex=np.array(ex)-b0; net_in=est-[base[0].mean(),base[1].mean()]; assert (abs(net_in-net_ex)<=4*np.sqrt(dvar)+np.array([1,L])*left+1e-9).all(),(net_in,net_ex)
main(int(sys.argv[1]) if len(sys.argv)>1 else 2000,sys.argv[2] if len(sys.argv)>2 else '')
