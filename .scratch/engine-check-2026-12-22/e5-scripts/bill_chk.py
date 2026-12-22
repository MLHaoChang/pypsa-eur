"""Bills by plain loops against tariff_engine.rate: Europe/Berlin, 15 min, DST, leap year, tiers, ratchet, net."""
import numpy as np,pandas as pd,random,calendar
from zoneinfo import ZoneInfo
from models.commercial import Tariff
from services.commercial.tariff_engine import rate
B=ZoneInfo("Europe/Berlin")
def tariff():
    band=lambda n,r,**k:{"name":n,"rate":r,**k}
    return Tariff.model_validate({"id":"t","name":"t","jurisdiction":"DE","valid_from":"2024-01-01","items":[
     {"id":"e","kind":"energy","unit":"per_kwh","measured_on":"import","settlement":"15min","periods":[band("peak",.31,weekdays=[0,1,2,3,4],start_hour=8,end_hour=20),band("night",.12,start_hour=0,end_hour=6),band("rest",.19)]},
     {"id":"ex","kind":"energy","unit":"per_kwh","measured_on":"export","direction":"revenue","settlement":"15min","periods":[band("all",.07)]},
     {"id":"net","kind":"energy","unit":"per_kwh","measured_on":"net","settlement":"15min","periods":[band("all",.011)]},
     {"id":"ti","kind":"energy","unit":"per_kwh","measured_on":"import","settlement":"15min","periods":[band("all",0.0)],"tiers":[{"threshold":0,"rate":.05},{"threshold":300000,"rate":.03},{"threshold":900000,"rate":.02}]},
     {"id":"d","kind":"demand","unit":"per_kw_month","measured_on":"import","settlement":"h","ratchet":{"share":.8,"lookback_months":3},"periods":[band("win",9.5,months=[11,12,1,2],weekdays=[0,1,2,3,4],start_hour=7,end_hour=21),band("oth",4.0)]},
     {"id":"cap","kind":"capacity","unit":"per_kw_year","measured_on":"peak_import","settlement":"15min","periods":[band("all",55.0)]},
     {"id":"f","kind":"fixed","unit":"per_month","measured_on":"import","periods":[band("all",350.0)]},
     {"id":"fd","kind":"fixed","unit":"per_day","measured_on":"import","periods":[band("all",2.5)]}]})
def brute(ts,imp,exp,hist):
    T=dict.fromkeys(("e","ex","net","ti","d","cap","f","fd"),0.); mv={}; hour={}; q15={}
    for t,i,x in zip(ts,imp,exp):
        l=t.to_pydatetime().astimezone(B); h=l.hour+l.minute/60; k=i*.25*1000
        r=.31 if l.weekday()<5 and 8<=h<20 else .12 if h<6 else .19
        T["e"]+=k*r; T["ex"]-=x*250*.07; T["net"]+=max(i-x,0)*250*.011
        m=(l.year,l.month); a=mv.get(m,0.); 
        for lo,hi,rr in((0,3e5,.05),(3e5,9e5,.03),(9e5,1e18,.02)): T["ti"]+=rr*max(0,min(a+k,hi)-max(a,lo))
        mv[m]=a+k; u=(t.value//3600_000_000_000); w="win" if l.month in(11,12,1,2) and l.weekday()<5 and 7<=l.hour<21 else "oth"
        hour.setdefault((m,w,u),[]).append(i*1000); q15.setdefault(l.year,0.); q15[l.year]=max(q15[l.year],i*1000)
    pk={}
    for (m,w,u),v in hour.items(): pk[m,w]=max(pk.get((m,w),0),sum(v)/len(v))
    for (m,w),p in pk.items():
        pr=[]
        for b in(1,2,3):
            y,mm=m; mm-=b; 
            if mm<1: y,mm=y-1,mm+12
            if ((y,mm),w) in pk: pr.append(pk[(y,mm),w])
            elif (y,mm) in mv: pass
            else: pr.append(hist[f"{y}-{mm:02d}"])
        T["d"]+=(9.5 if w=="win" else 4.)*max(p,.8*max(pr) if pr else 0)
    per_year={}
    for m in mv: per_year.setdefault(m[0],[]).append(m[1])
    for y,p in q15.items(): T["cap"]+=55*p*(8784 if calendar.isleap(y) else 8760)/8760
    T["f"]=350.*len(mv); T["fd"]=2.5*sum(calendar.monthrange(*m)[1] for m in mv); return T
for yr in(2028,2030):
    ts=pd.date_range(f"{yr}-01-01",f"{yr+1}-01-01",freq="15min",tz="Europe/Berlin",inclusive="left"); rng=np.random.default_rng(yr)
    net=1.2+.8*np.sin(np.arange(len(ts))/96*2*np.pi)+rng.normal(0,.7,len(ts)); imp,exp=np.clip(net,0,None),np.clip(-net,0,None); hist={f"{yr-1}-{m}":v for m,v in((10,4100.),(11,3900.),(12,5200.))}
    r=rate(pd.DataFrame({"import_mw":imp,"export_mw":exp},index=ts),tariff(),step_hours=.25,timezone="Europe/Berlin",meter_history=hist); b=brute(ts,imp,exp,hist)
    print(yr,len(ts),r.flags and {k:v for k,v in r.flags.items() if v},r.notes)
    for k in b: print(f"  {k:4s} {r.per_item[k]:16.4f} {b[k]:16.4f} {r.per_item[k]-b[k]:.2e}")
