import warnings,logging; warnings.filterwarnings('ignore'); logging.disable(50)
from project_templates import eh_templates as T
from services.dc_load_profile import dynamic_envelope
from services.solver.envelope_floors import floors_from_envelope
for tid in ('eh_datacenter','eh_datacenter_staged'):
    env=dynamic_envelope(T.dc_load_spec(tid,{})); m=env['max']
    for ramp in (4.0,):
        f=floors_from_envelope(env,ramp)
        # exactly what IntentComparisonSection.tsx:204-206 posts once any of swing/amp/period is typed
        s=m['swing_mw']*1.05
        typed={'phases':[{'swing_mw':s,'oscillation':{'amplitude_mw':m['oscillation_amplitude_mw'],'period_s':m['oscillation_period_s']}}],'max':{**m,'swing_mw':s}}
        print(tid,'ramp',ramp,'swing',round(m['swing_mw'],2),'->',{k:round(v,3) for k,v in f.items()},'| typed swing +5%',round(s,2),{k:round(v,3) for k,v in floors_from_envelope(typed,ramp).items()}, 'checkpoint',env['phases'][-1]['checkpoint'])
