from services import campus_electrical_service as ce
from routers.campus_electrical import RunSettings
from services.chat_tools_schema import TOOLS
def test_k():
    print("XX tool schema k", next(t for t in TOOLS if t["name"]=="campus_run_study")["input_schema"]["properties"]["k"])
    try: RunSettings(k=5000); print("XX route accepts")
    except Exception as e: print("XX route 422:", e.errors()[0]["msg"])
    known={ce.DEFAULTS["profile"]:"x"}
    print("XX service (what the tool calls) keeps", ce._settings({"k":5000,"pf":None}, known)["k"])
