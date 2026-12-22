# ruff: noqa: E402, E731, F403, F405, F811, F841
import pytest
from services import campus_electrical_service as ce
from services import grid_code_setting as gcs
from services.adequacy import grid_readiness as G
from tests.test_campus_electrical_service import hub, user_and_db  # noqa
from tests.test_campus_scan_and_grid_code_since_run import SETTINGS, _publish


def test_grid_code_changed(hub):
    p = _publish(hub)
    ce.draft(hub)
    ce.run(hub, {**SETTINGS, "profile": "pq_test"})
    gcs.put(hub, "pq_test")
    print(
        "\nBEFORE",
        ce.get_state(hub)["grid_code_changed"],
        G.grid_readiness_for(hub)["count"]["after_run"],
    )
    _publish(
        hub, q_range_demand={**p["q_range_demand"], "value": 0.01}
    )  # tightened, published again
    st = ce.get_state(hub)
    g = G.grid_readiness_for(hub)
    print(
        "REPUBLISHED state.grid_code_changed",
        st["grid_code_changed"],
        "since_run",
        g["profile"]["since_run"]["status"],
    )
    print("  count:", g["count"]["after_run"])
    print("  guided:", g["count"]["text"]["guided"])
    ce.run(hub, {**SETTINGS, "profile": "pq_test"})
    g = G.grid_readiness_for(hub)
    print("AFTER RE-RUN:", g["count"]["text"]["guided"])
    gcs.put(
        hub,
        "sagc_trgc"
        if "sagc_trgc" in ce.profiles(hub)
        else [k for k in ce.profiles(hub) if k != "pq_test"][-1],
    )
    st = ce.get_state(hub)
    g = G.grid_readiness_for(hub)
    print(
        "OTHER CODE SET",
        g["profile"]["id"],
        "changed",
        st["grid_code_changed"],
        g["count"]["text"]["guided"],
    )


def test_invest_refused(hub, monkeypatch):
    _publish(hub)
    ce.draft(hub)
    ce.run(hub, {**SETTINGS, "profile": "generic_assumed"})

    def boom(*a, **k):
        raise ce.ContractError("library refused")

    monkeypatch.setattr(ce.cs, "invest_campus", boom)
    with pytest.raises(Exception) as e:
        ce.run(hub, {**SETTINGS, "invest": True, "profile": "pq_test"})
    st = ce.get_state(hub)
    print(
        "\nREFUSED",
        e.value,
        "settings.profile",
        st["settings"]["profile"],
        "run requirement profile",
        st["results"]["requirement"]["profile"],
        "resolve",
        gcs.resolve(hub)["id"],
        "changed",
        st["grid_code_changed"],
        "since",
        G.grid_readiness_for(hub)["profile"]["since_run"],
    )


def test_nonconverged(hub):
    ce.draft(hub)
    import yaml

    f = ce.campus_dir(hub) / ce.CAMPUS_FILE
    s = yaml.safe_load(f.read_text())
    s["campus"]["pcc"]["sk_max_mva"]["value"] = s["campus"]["pcc"]["sk_min_mva"][
        "value"
    ] = 2000.0
    tr = s["campus"]["transformers"]
    print({k: (v["sn_mva"], v["vk_percent"]) for k, v in tr.items()})
    for sn in (8.0, 10.0, 12.0, 14.0):
        for v in tr.values():
            v["vk_percent"]["value"] = 16.0
            v["sn_mva"]["value"] = sn
        f.write_text(yaml.safe_dump(s, sort_keys=False))
        try:
            st = ce.run(hub, {**SETTINGS, "invest": False})
        except ValueError as e:
            print(sn, "RAW ValueError:", e)
            continue
        r = st["results"]
        conv = [(q["hour"], q["converged"]) for q in r["reactive"]]
        print(sn, conv)
        for c in r["compliance"]:
            print("  ", c["check"], c["status_as_is"], c["value"], c["detail"][:120])
        print("  ", G.grid_readiness_for(hub)["count"]["text"]["guided"])
        if not all(c for _, c in conv):
            break
