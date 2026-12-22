import warnings,logging; warnings.filterwarnings('ignore'); logging.disable(50)
from project_templates import eh_templates as T
from services.study_chain import pq_check as Q
from services import dc_cooling_plant as C
from services.dc_load_profile import _basis_snapshots, pue, ambient_c
import numpy as np
from models.dc_hires_spec import HiresLoadSettings
share=HiresLoadSettings(seed=0).aux_share
for tid in ('eh_datacenter','eh_datacenter_staged'):
  for plant in (None,{}):
    raw=T.dc_load_preset(tid)
    spec=T.dc_load_spec(tid,{'cooling':plant} if plant is not None else {})
    it=max(p.it_mw for p in spec.phases)
    em=Q.template_emission_set(spec,share,timezone=T._dc_timezone(tid))
    mw={e['unit']:round(e['rated_mva']*Q.TEMPLATE_PF,3) for e in em}
    if plant is None: fac=it*spec.pue_at_design
    else:
      i=C.largest_phase(spec); a,b=C.no_storage_parts(spec,i,_basis_snapshots(spec),it,T._dc_timezone(tid)); fac=b.max()
    print(tid,'plant' if plant is not None else 'PUE','IT',it,'facility at design/peak',round(float(fac),3),'emission set',mw,'sum',round(sum(mw.values()),3), 'loss share',spec.ups_distribution_loss_share)
    from services.study_chain import basis as B
    from services.adequacy import grid_readiness as G
    n=getattr(T,'build_'+tid)()
    try: sk,vn=G.poc_sk_mva(n),G.poc_vn_kv(n)
    except Exception as e: sk,vn=None,None
    import copy
    fixed=copy.deepcopy(em)
    ov=(1+0.0)
    loss=it*spec.ups_distribution_loss_share; nonit=float(fac)-it-loss
    for e in fixed:
        if e['unit']=='cooling_drives': e['rated_mva']=(1-share)*nonit/Q.TEMPLATE_PF
        if e['unit']=='auxiliary': e['rated_mva']=share*nonit/Q.TEMPLATE_PF
    il=float(n.links.at['grid_import','p_nom'])
    basis=B.default_basis(None,None)
    print('  sk',sk,'vn',vn,'il',il)
    globals().setdefault('L',[]).append((tid,em,fixed,sk,vn,il))
    import pandas as pd
    for s in (sk or 0, 1500.,2000.,2500.,3000.):
      if not s: continue
      p={'sk_mva':s,'vn_kv':vn or 132.,'xr':5.,'i_l_mva':il,'i_l_source':'x'}
      r=[Q.check(x,[],basis,p) for x in (em,fixed)]
      f=lambda o:{q['id']:(round(q['value'],3),q['limit'],q['verdict']) for q in o['rows'] if q['value'] is not None}
      a,b=map(f,r); 
      print('  Sk',s,'worst now/fixed',[ (o['worst'] or {}).get('id') for o in r],{k:(a[k],b[k]) for k in a if a[k][2]!=b[k][2] or k==(r[0]['worst'] or {}).get('id')})
