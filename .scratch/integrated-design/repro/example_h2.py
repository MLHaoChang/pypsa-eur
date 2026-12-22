# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway: the hydrogen example of ../spec.md on the P11 prototype (product_outage.py, branch claude/integrated-site-types; put it on PYTHONPATH).
# argv: draws, variant, window in h (48). Variants: base | store | split (same electrolyser power in 4 machines) | spare (split plus one more) | grid (second connection)
import sys,zlib,numpy as np, product_outage as p
# Two faults of the prototype corrected here (second pass and GK A2): a late loss is slightly cheaper than an early one, so
# product is served while the store holds some; outages are rounded to the nearest hour, not outwards. Each unit has its own stream.
class Dispatch(p.Dispatch):
    def model(s,W):
        new=W not in s.models; h=super().model(W)
        if new:
            for t_ in range(W):
                for c in s.shed.values(): h.changeColCost(t_*s.nc+c,s.cost[c]*(1-1e-3*t_/W))
        return h
    def draw(s,k):
        up=np.ones((s.nc,s.H))
        for i,(q,r) in s.rate.items():
            g=np.random.default_rng([k,zlib.crc32(i.encode())]); c=s.names.index(i); t=0.; on=g.random()>=q
            while t<s.H:
                d=g.exponential(r*(1-q)/q if on else r)
                if not on: up[c,int(round(t)):int(round(t+d))]=0.
                t+=d; on=not on
        return up
D,v=int(sys.argv[1]),sys.argv[2]; n=p.network('eh_h2_hub',True); L=n.links; ez=[i for i in L.index if n.buses.carrier.get(L.bus1[i])=='H2' and n.buses.carrier.get(L.bus0[i])!='H2'][0]
size=float(L.p_nom_opt[ez] if L.p_nom_extendable[ez] else L.p_nom[ez])
def add(k,mw): n.add('Link',f'{ez}_x{k}',**{c:L.loc[ez,c] for c in('bus0','bus1','carrier','efficiency','outage_rate_value','mttr_hours')},p_nom=mw)
if v=='store': n.stores.loc[n.stores.index,'e_nom']*=2; n.stores['e_nom_opt']=n.stores.e_nom
if v in('split','spare'):
    for k in range(3+(v=='spare')): add(k,size/4)
    n.links.loc[ez,['p_nom','p_nom_opt']]=size/4; n.links.loc[ez,'p_nom_extendable']=False
if v=='grid':
    g=[i for i in L.index if 'import' in i][0]; n.add('Link',g+'_2',**{c:L.loc[g,c] for c in('bus0','bus1','carrier','efficiency','marginal_cost','outage_rate_value','mttr_hours')},p_nom=float(L.p_nom[g]))
W=int(sys.argv[3]) if len(sys.argv)>3 else 48; d=Dispatch(n,True); r=[]; tot=d.demand[d.buses.index('h2')].sum()
b0=d.run(np.ones((d.nc,d.H)),'now',W)['h2'].sum()/tot
for k in range(D): r.append(1-d.run(d.draw(k),'now',W)['h2'].sum()/tot)
r=np.array(r)*100; print(v,'window',W,'electrolyser',ez,round(size,1),'MW | delivered %.2f ± %.2f %%, worst year %.1f, without failures %.2f'%(r.mean(),1.96*r.std(ddof=1)/D**.5,r.min(),100*(1-b0)))
