# issue 07: a second tank per EUR of tank, stated 30y -> worn life L, 25y study from COD, nominal 7 %, 2 % escalation
from services.finance.replacements import annuity as a, annuity_pv_factor as pva
i,g=.07,.02
for st,L in((30,12),(30,10),(30,7),(30,25)):
  for yrs in (20,25,30):
    def npv(life):
        k=1;v=0;last=0
        while k*life<yrs: v+=(1+g)**(k*life-1)/(1+i)**(k*life); last=k; k+=1   # paid in last service year; PV at capex year
        base=(1+g)**(last*life-1) if last else 1.
        return v-base*a(i,life)*pva(i,last*life+life-yrs)/(1+i)**yrs
    print("life",L,"study",yrs,"extra PV per EUR of tank %.2f"%(npv(L)-npv(st)))
