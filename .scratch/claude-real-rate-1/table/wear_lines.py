"""Issue 05: how well straight lines reproduce the finance step's yearly cell cost."""
r=.0490196; eol=.2; cal=.005; Nref=6000; dref=.8; k=1.5
a=lambda x: r/(1-(1+r)**(-1/x))
da=lambda x:(a(x*1.0001)-a(x*.9999))/(x*.0002)
xs=[1/25,1/15,1/10,1/7,1/5,1/3]
cut=lambda x:max(a(1/25),*(a(x0)+da(x0)*(x-x0) for x0 in xs))
print("life  annuity  lines  error%"); 
for L in (30,25,20,17,15,12,10,8,7,6,5,4,3): x=1/L; t=max(a(1/25),a(x)); print(L,round(t,4),round(cut(x),4),round(100*(cut(x)/t-1),2))
print("depth: straight line at full depth against the curve, cycling part only")
for d in (1,.956,.8,.6,.5,.3,.2): print(d, "+%.0f%%"%(100*((1/d)**(k-1)-1)))
dm=lambda d:(d/dref)**k/Nref
for cyc in (100,200,300,388,500): f=cal+eol*cyc*dm(1.); print("full cycles a year",cyc,"life",round(eol/f,1))
