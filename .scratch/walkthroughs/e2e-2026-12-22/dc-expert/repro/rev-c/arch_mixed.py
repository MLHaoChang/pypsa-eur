import warnings,logging,json,tempfile,pathlib; warnings.filterwarnings('ignore'); logging.disable(50)
from project_templates import eh_templates as T
from services import dc_architecture as A
from services.dc_load_update import update_dc_load
def show(tag,d):
    o=A.compare_project(d,T,energy_price_per_mwh=80.0); own=next(v for v in o['variants'] if v['own'])
    print(f"{tag:34s} own: it_mw(capex) {o['it_mw']:.1f}  IT GWh {own['it_mwh']/1e3:.1f}  facility GWh {own['facility_mwh']/1e3:.1f}  effPUE {own['effective_pue']:.3f}  delta vs own", {v['architecture']:round(v['npv_delta']['central']/1e6,2) for v in o['variants'] if not v['own']},'|',o['summary']['cheapest_text'], '| basis key', 'basis' in o and o['basis'].get('network_saved_at'))
tid='eh_datacenter'
for patch in ({'pue_at_design':1.5},{'phases':[{'it_mw':18.0}]}):
    d=pathlib.Path(tempfile.mkdtemp(dir='.'))
    spec=T.dc_load_spec(tid,{})
    n=T.BUILDERS[tid](load_spec=spec); n.export_to_netcdf(d/'network.nc')
    T.write_sidecars(d,tid,None,load_spec=spec)
    m=json.loads((d/T.META_FILE).read_text()); m['dc_load']=T.dc_load_meta(tid,spec); (d/T.META_FILE).write_text(json.dumps(m,default=str))
    show('before',d)
    update_dc_load(d,T,patch,n)               # what PUT /dc-load does: marker on disk, network in memory
    show(f'after {patch}, not saved',d)
    n.export_to_netcdf(d/'network.nc'); show('after saving the network',d)
