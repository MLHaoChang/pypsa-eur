import sys, pathlib, pickle, io, json, queue, threading
import pytest
OUT=pathlib.Path(__file__).parent
from tests.test_eh_datacenter_staged_case import *  # fixtures
from tests.test_eh_datacenter_staged_case import staged_solved
for k in list(globals()):
    if k.startswith('test_'): del globals()[k]

def test_dump(staged_solved, client):
    from openpyxl import load_workbook
    import routers.results as R, routers.simulation as S
    n,cfg,state=staged_solved
    from services.results_workbook import build_results_workbook, WorkbookInputs
    from services.results_workbook.registry import workbook_views
    from services.results.finance_case import baseline_plan, build_finance_case, finance_case_hash
    from services.results import baseline as Bl
    n.export_to_netcdf(str(OUT/'staged.nc'))
    pickle.dump(dict(cfg=cfg,ll=state.get('last_lost_load')),open(OUT/'staged.pkl','wb'))
    blob=build_results_workbook(WorkbookInputs(network=n,cfg=cfg,lost_load=state.get('last_lost_load'),result_df=R._result_df,views=[v.view_id for v in workbook_views()],project='P',solver_state=state))
    (OUT/'staged.xlsx').write_bytes(blob)
