# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
# independent: exact capacity-outage enumeration (2-state units, stationary), merit-order LP solved by hand
import itertools
def lole(units,load=100.,peak=130.,hrs=23):
    L=0
    for st in itertools.product((0,1),repeat=len(units)):
        p=1;c=0
        for (cap,q),up in zip(units,st): p*=(1-q) if up else q; c+=cap*up
        L+=p*(hrs*(c<load-1e-6)+(c<peak-1e-6))
    return L
def fill(tot,n,u=15.):
    out=[]
    for _ in range(n): x=min(u,tot);out.append((x,.05));tot-=x
    return out
print('C1/C2 LOLE by eps (built = 60 firm + peakers)')
for eps,tot in ((100,105.7),(60.76,117.665),(50,117.85),(42,119.794)): print(eps,round(lole([(60.,.001)]+fill(tot-60,6)),4))
print('margin: fleet 3x60 + peakers; required firm=(1+m)*130, derate .999/.95; cost brute')
for m in (.3549,.4,.45,.5,.55,.6,.65,.9957):
    need=max(0,(1+m)*130-60*.999-120*.95)/.95
    print(m,'peakers',round(need,2),'LOLE',round(lole([(60.,.001),(60.,.05),(60.,.05)]+fill(need,6)),5),'capex',round(sum(min(15,max(0,need-15*i))*7.3e6*(1+.005*i)*24/8760 for i in range(6))))
