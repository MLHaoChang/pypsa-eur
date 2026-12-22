import json,os,sys
from lib import *
from harness import catalogue
def test_d(client):
    from services import chat_tools as ct
    for tid in ['eh_h2_hub_staged','eh_ammonia_staged']:
        n=mk(client,tid)
        def T(name,**a):
            try: r=ct.DISPATCHERS[name](**a); print('TOOL',tid,name,a,'->',json.dumps(r,default=str)[:900],'\n')
            except Exception as e: print('TOOL',tid,name,a,'EXC',type(e).__name__,getattr(e,'status_code',None),str(getattr(e,'detail',e))[:900],'\n')
        T('campus_island_config',project_id=n)
        T('campus_run_island_study',project_id=n)
        T('campus_control_strategy',project_id=n)
        T('campus_control_strategy_card',project_id=n)
        T('campus_apply_control_strategy',project_id=n)
        T('campus_recommend_gfm_settings',project_id=n)
        T('campus_draft_campus',project_id=n)
        T('campus_run_study',project_id=n)
        T('campus_equipment_schedule',project_id=n)
        T('grid_compliance_get',project_id=n)
        T('gridspine_get_config',project_id=n)
        T('gridspine_get_connection_assessments',project_id=n)
        T('gridspine_get_stage_status',project_id=n)
        T('gridspine_run_pipeline',project_id=n)
        T('get_grid_risk_production')
        T('campus_get_emt_judgment',project_id=n)
        T('get_study_chain')
        T('campus_grid_readiness',project_id=n)
