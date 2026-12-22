from h import *
def test_m(client):
    from services.adequacy import island_config as ic
    try:
        import gridspine; print(">> gridspine", gridspine.__file__)
    except Exception as e: print(">> gridspine", e)
    p=make(client,"eh_microgrid_staged")["name"]
    from services.adequacy import island_config
    s=study(client); print(">>",s["report"]["cost_at_target_eur"])
