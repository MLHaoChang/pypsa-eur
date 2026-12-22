# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""E1: independent LP, rebuilt from typed inputs without PyPSA or app code (HiGHS through scipy).

Reads the pickles `e1_dump.py` writes to `out/`. Limits: no island rows, no commitment."""
import pickle,sys,numpy as np,pandas as pd,scipy.sparse as sp
from scipy.optimize import linprog
def crf(r,L): return r if np.isinf(L) else (1/L if r==0 else r/(1-(1+r)**-L))
class LP:
    def __init__(s): s.c=[];s.lb=[];s.ub=[];s.er=[];s.ec=[];s.ev=[];s.eb=[];s.ur=[];s.uc=[];s.uv=[];s.ubv=[];s.n=0;s.tag={}
    def var(s,name,k,lb=0,ub=np.inf,c=0):
        i=np.arange(s.n,s.n+k); s.n+=k; s.lb+=list(np.broadcast_to(lb,k).astype(float)); s.ub+=list(np.broadcast_to(ub,k).astype(float)); s.c+=list(np.broadcast_to(c,k).astype(float)); s.tag[name]=i; return i
    def eq(s,terms,b):
        k=len(b); r0=len(s.eb); r=np.arange(r0,r0+k)
        for i,v in terms: s.er+=list(r); s.ec+=list(np.broadcast_to(i,k)); s.ev+=list(np.broadcast_to(v,k).astype(float))
        s.eb+=list(np.asarray(b,float)); return r
    def le(s,terms,b):
        k=len(b); r0=len(s.ubv); r=np.arange(r0,r0+k)
        for i,v in terms: s.ur+=list(r); s.uc+=list(np.broadcast_to(i,k)); s.uv+=list(np.broadcast_to(v,k).astype(float))
        s.ubv+=list(np.asarray(b,float)); return r
    def solve(s):
        A=sp.csr_matrix((s.ev,(s.er,s.ec)),shape=(len(s.eb),s.n)); G=sp.csr_matrix((s.uv,(s.ur,s.uc)),shape=(len(s.ubv),s.n)) if s.ubv else None
        s.sol=linprog(s.c,A_ub=G,b_ub=s.ubv or None,A_eq=A,b_eq=s.eb,bounds=np.c_[s.lb,s.ub],method="highs"); return s.sol
def build(o,extra=None,rate="nominal",useper=True):
    p=o['pre']; cfg=o['cfg']; S=p['snapshots']; T=len(S); w=p['w']; per=[int(x) for x in p['periods']]
    multi=bool(per) and cfg['multi_investment_periods']; r=cfg['discount_rate']; infl=cfg['inflation_rate']
    P=np.array([s[0] for s in S]) if multi else np.zeros(T,int); PL=per if multi else [0]
    if multi:
        yrs=p['ipw']['years']; 
        if cfg['auto_discount_periods']:
            rr=(1+r)/(1+infl)-1; W={q:yrs[q]*(1+rr)**-(q-per[0]) for q in per}
        else: W={q:p['ipw']['objective'][q] for q in per}
    else: W={0:1.}
    wt=np.array([W[q] for q in P]); wo=w['objective'].values*wt; hs=w['stores'].values
    ny=np.mean([w['objective'].values[P==q].sum() for q in PL])/8760
    L=LP(); nb=list(p['buses'].index); bal={b:[] for b in nb}
    def num(d,x,df=0.):
        v=d.get(x,df); 
        try: v=float(v)
        except Exception: return df
        return df if np.isnan(v) else v
    def ser(c,k,a,df):
        t=p[c+'_t'].get(a)
        return t[k].values.astype(float) if t is not None and k in t else np.full(T,num(p[c].loc[k],a,df))
    def act(d):
        if not bool(d.get('active',True)): return np.zeros(T,bool)
        if not multi: return np.ones(T,bool)
        by=num(d,'build_year'); lt=num(d,'lifetime',np.inf); return (P>=by)&(P<by+lt)
    def cap(c,k,d,nom='p_nom'):
        A=act(d); wa=sum(W[q] for q in PL if A[P==q].any()); ov=d.get('overnight_cost',np.nan)
        rate_=num(d,'discount_rate',r); lt=num(d,'lifetime',np.inf)
        if np.isinf(lt): lt=cfg['default_lifetime'] if num(d,'overnight_cost')!=0 else lt
        ann=num(d,'overnight_cost')*crf(rate_,lt) if ov==ov else num(d,'capital_cost')
        cc=(ann+num(d,'fom_cost'))*ny
        fixed=cc*num(d,nom)*wa
        if bool(d[nom+'_extendable']): return L.var((c,k,'cap'),1,num(d,nom+'_min'),num(d,nom+'_max',np.inf),cc*wa)[0],A,cc,wa
        return None,A,cc,wa
    def bound(x,cv,pn,lo,hi,A):
        "lo*cap <= x <= hi*cap"
        t=np.arange(T)
        if cv is None: 
            L.lb=np.array(L.lb);L.ub=np.array(L.ub); L.lb[x]=lo*pn*A; L.ub[x]=hi*pn*A; L.lb=list(L.lb);L.ub=list(L.ub)
        else:
            L.lb=np.array(L.lb); L.lb[x]=np.where(lo<0,-np.inf,0); L.ub=np.array(L.ub); L.ub[x]=np.where(A,np.inf,0); L.lb[x]=np.where(A,L.lb[x],0); L.lb=list(L.lb);L.ub=list(L.ub)
            m=A; L.le([(x[m],1.),(cv,-hi[m])],np.zeros(m.sum()))
            if (lo!=0).any(): L.le([(x[m],-1.),(cv,lo[m])],np.zeros(m.sum()))
    # load
    dem={b:np.zeros(T) for b in nb}
    for k,d in p['loads'].iterrows():
        f=np.ones(T)
        if multi and (cfg['load_scalers_by_carrier'] or cfg['load_scalers']):
            for q in per:
                m=cfg['load_scalers_by_carrier']; ck=[a for a in m if a.lower()==str(d['carrier']).lower() or (a=='electrical' and str(d['carrier']).lower() in('','ac','electricity'))]
                f[P==q]=(m[ck[0]].get(str(q)) if ck and m[ck[0]].get(str(q)) is not None else cfg['load_scalers'].get(str(q),1.))
        s=ser('loads',k,'p_set',0.)*f; dem[d['bus']]+=s
        if cfg['voll']>0: x=L.var(('shed',k),T,0,np.clip(s,0,None),cfg['voll']*wo); bal[d['bus']].append((x,1.))
    co2=p['carriers'].get('co2_emissions',pd.Series(dtype=float))
    for k,d in p['generators'].iterrows():
        cv,A,cc,wa=cap('generators',k,d); mc=ser('generators',k,'marginal_cost',0.); e=float(co2.get(d['carrier'],0) or 0)
        cp=np.array([float((cfg['co2_price_per_period'] or {}).get(str(q),cfg['co2_price'])) for q in P]) if multi else cfg['co2_price']
        mc=mc+np.maximum(e,0)*cp/num(d,'efficiency',1.)
        x=L.var(('generators',k),T,0,0,mc*wo); bound(x,cv,num(d,'p_nom'),ser('generators',k,'p_min_pu',0.),ser('generators',k,'p_max_pu',1.),A); bal[d['bus']].append((x,num(d,'sign',1.)))
        ld=(x,); 
        for a,sg in(('ramp_limit_up',1),('ramp_limit_down',-1)):
            v=num(d,a,np.nan)
            if v==v and v<1:
                t=np.arange(1,T); t=t[P[t]==P[t-1]]; 
                if cv is None: L.le([(x[t],sg),(x[t-1],-sg)],np.full(len(t),v*num(d,'p_nom')))
                else: L.le([(x[t],sg),(x[t-1],-sg),(cv,-v)],np.zeros(len(t)))
        for a,sg in(('e_sum_max',1),('e_sum_min',-1)):
            v=num(d,a,np.inf*sg)
            if np.isfinite(v): print('e_sum',k,a,v)
    for k,d in p['links'].iterrows():
        cv,A,cc,wa=cap('links',k,d); x=L.var(('links',k),T,0,0,ser('links',k,'marginal_cost',0.)*wo); bound(x,cv,num(d,'p_nom'),ser('links',k,'p_min_pu',0.),np.minimum(ser('links',k,'p_max_pu',1.),p['links_t']['eh_energization_mw'][k].values/num(d,'p_nom')) if k in p['links_t'].get('eh_energization_mw',{}) else ser('links',k,'p_max_pu',1.),A)
        bal[d['bus0']].append((x,-1.))
        for a in[c for c in d.index if c.startswith('bus') and c[3:].isdigit() and int(c[3:])>0]:
            if d[a] in p['buses'].index: bal[d[a]].append((x,ser('links',k,'efficiency'+('' if a=='bus1' else a[3:]),1.)))
        for a,sg in(('ramp_limit_up',1),('ramp_limit_down',-1)):
            v=num(d,a,np.nan)
            if v==v and v<1:
                t=np.arange(1,T); t=t[P[t]==P[t-1]]
                if cv is None: L.le([(x[t],sg),(x[t-1],-sg)],np.full(len(t),v*num(d,'p_nom')))
                else: L.le([(x[t],sg),(x[t-1],-sg),(cv,-v)],np.zeros(len(t)))
    def soc(e,A,cyc,e0,keep,terms,infl_,cycper=True):
        for q in PL:
            t=np.where((P==q)&A)[0]
            if not len(t): continue
            prev=np.r_[t[-1],t[:-1]]; hd=keep[t]**hs[t]; b=np.zeros(len(t)); b+=infl_[t]*hs[t]
            tt=t
            if not cyc: b[0]+=e0*hd[0]; hd=hd.copy(); hd[0]=0
            L.eq([(e[tt],1.),(e[prev],-hd)]+[(x[tt],-v[tt]*hs[tt]) for x,v in terms],b)
    for k,d in p['storage_units'].iterrows():
        cv,A,cc,wa=cap('storage_units',k,d); mh=num(d,'max_hours',1.); pn=num(d,'p_nom')
        dis=L.var(('storage_units',k,'dis'),T,0,0,ser('storage_units',k,'marginal_cost',0.)*wo); ch=L.var(('storage_units',k,'ch'),T); e=L.var(('storage_units',k,'soc'),T)
        bound(dis,cv,pn,np.zeros(T),ser('storage_units',k,'p_max_pu',1.),A); bound(ch,cv,pn,np.zeros(T),-ser('storage_units',k,'p_min_pu',-1.),A); bound(e,cv,pn,np.zeros(T),np.full(T,mh),A)
        ini=ser('storage_units',k,'inflow',0.); terms=[(ch,ser('storage_units',k,'efficiency_store',1.)),(dis,-1/ser('storage_units',k,'efficiency_dispatch',1.))]
        if ini.any(): sp_=L.var(('storage_units',k,'spill'),T,0,ini); terms.append((sp_,-np.ones(T)))
        soc(e,A,bool(d['cyclic_state_of_charge']),num(d,'state_of_charge_initial'),1-ser('storage_units',k,'standing_loss',0.),terms,ini)
        bal[d['bus']]+= [(dis,1.),(ch,-1.)]
    for k,d in p['stores'].iterrows():
        cv,A,cc,wa=cap('stores',k,d,'e_nom'); x=L.var(('stores',k),T,-np.inf,np.inf,ser('stores',k,'marginal_cost',0.)*wo); L.lb=np.array(L.lb);L.ub=np.array(L.ub);L.lb[x]=np.where(A,-np.inf,0);L.ub[x]=np.where(A,np.inf,0);L.lb=list(L.lb);L.ub=list(L.ub)
        e=L.var(('stores',k,'soc'),T); bound(e,cv,num(d,'e_nom'),ser('stores',k,'e_min_pu',0.),ser('stores',k,'e_max_pu',1.),A)
        soc(e,A,bool(d['e_cyclic']),num(d,'e_initial'),1-ser('stores',k,'standing_loss',0.),[(x,-np.ones(T))],np.zeros(T)); bal[d['bus']].append((x,1.))
    L.balrow={}
    for b in nb: 
        if bal[b]: L.balrow[b]=L.eq([(x,v) for x,v in bal[b]],dem[b])
        elif dem[b].any(): print('unserved bus',b)
    L.wo=wo; L.P=P; L.W=W; L.PL=PL
    if extra: extra(L,p,cfg)
    return L
def caps(L,o):
    q=o['post']; R=[]
    for c,nm in(('generators','p_nom'),('links','p_nom'),('storage_units','p_nom'),('stores','e_nom')):
        for k,d in q[c].iterrows():
            if d[nm+'_extendable']: R.append((c,k,L.sol.x[L.tag[c,k,'cap']][0],d[nm+'_opt'] if k in o['pre'][c].index else None))
    return pd.DataFrame(R,columns=['c','name','ind','app'])
def terms(L,p,cfg):
    """Day/night energy tariff on the grid link, load-side batteries held out of trading, and the hybrid's
    import and export prices."""
    c=np.array(L.c); ub=np.array(L.ub); cm=cfg['commercial'] or {}; tf=cm.get('import_tariff')
    if tf:
        ts=pd.DatetimeIndex([x[1] if isinstance(x,tuple) else x for x in p['snapshots']]).tz_localize('UTC').tz_convert(cm.get('timezone') or 'UTC')
        for it in tf['items']:
            assert it['kind']=='energy',it
            night=next(q for q in it['periods'] if q['start_hour'] is None); day=next((q for q in it['periods'] if q['start_hour'] is not None),dict(night,start_hour=0,end_hour=24))
            if it['measured_on']=='export': assert day['rate']==night['rate']==0; continue
            c[L.tag['links',cm['poc_link']]]+=np.where((ts.hour>=day['start_hour'])&(ts.hour<day['end_hour']),day['rate'],night['rate'])*1000*L.wo
    for k,d in p['storage_units'].iterrows():
        if d.get('eh_bess_role')=='load_side': ub[L.tag['storage_units',k,'dis']]=0; ub[L.tag['storage_units',k,'ch']]=0
    lt=p.get('links_t',{})
    if 'grid_import' in lt.get('ic_import_price',()): c[L.tag['links','grid_import']]+=(lt['ic_import_price']['grid_import'].values)*L.wo
    if 'grid_export' in lt.get('ic_export_price',()): c[L.tag['links','grid_export']]-=lt['ic_export_price']['grid_export'].values*L.wo
    L.c=list(c); L.ub=list(ub)
def run(t):
    o=pickle.load(open(f'out/{t}.pkl','rb')); L=build(o,extra=terms); L.solve(); a=o['post']['objective']+(o['post']['obj_const'] or 0); print('##',t,'rebuild',L.sol.fun,'engine',a,'relative gap',(L.sol.fun-a)/a); return o,L
if __name__=="__main__":
    for t in sys.argv[1:]:
        o,L=run(t); 
        if L.sol.x is not None: print(caps(L,o).to_string())
