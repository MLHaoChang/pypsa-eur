"""Shot projects: a campus file drafted at the first solve, then a new solve."""

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "pypsa-gui/backend"), str(ROOT)]
from db.models import User  # noqa: E402
from db.session import SessionLocal  # noqa: E402
from services import (  # noqa: E402
    campus_electrical_service as ce,
)
from services import (  # noqa: E402
    campus_follow as cf,
)
from services import (  # noqa: E402
    project_registry as pr,
)
from sqlalchemy import select  # noqa: E402
from tests.test_campus_electrical_service import hub_network  # noqa: E402


def net(
    bess=10.0,
    pv2=2.0,
    gens=(),
    tie=None,
    b2=False,
    solved=True,
    tie_c=False,
    line="feeder",
    hours=2.0,
):
    n = hub_network(priced=True)
    n.storage_units.loc["bess", ["p_nom_extendable", "p_nom_opt"]] = [True, bess]
    n.storage_units["max_hours"] = hours
    if pv2:
        n.add(
            "Generator",
            "pv2",
            bus="mv",
            carrier="solar",
            p_nom_extendable=True,
            p_nom_opt=pv2,
        )
    if b2:
        n.add("Bus", "b2", v_nom=20.0, carrier="AC")
        n.add("Line", line, bus0="mv", bus1="b2", s_nom=20.0, r=0.1, x=0.2, length=2.0)
    for name, bus, mw in gens:
        n.add("Generator", name, bus=bus, carrier="diesel", p_nom=mw, p_nom_opt=mw)
    n.storage_units["p_nom_max"] = 100.0
    n.generators.loc[n.generators.p_nom_extendable, "p_nom_max"] = 100.0
    if tie is not None:
        n.add(
            "Link",
            "tie_b",
            bus0="grid",
            bus1="mv",
            p_nom=30.0,
            p_max_pu=tie,
            p_min_pu=0.0,
        )
    for df in (n.generators, n.storage_units):
        df.loc[df.p_nom_extendable & ~(df.capital_cost > 0), "capital_cost"] = 1000.0
    if tie_c:
        n.add(
            "Link",
            "tie_c",
            bus0="grid",
            bus1="mv",
            p_nom=30.0,
            p_max_pu=0.0,
            p_min_pu=0.0,
        )
    return n


def put(p, n):
    n.export_to_netcdf(str(pr.ensure_project_dir(p) / "network.nc"))


def edit(p, f):
    path = ce.campus_dir(p) / ce.CAMPUS_FILE
    s = yaml.safe_load(path.read_text())
    f(s["campus"])
    ce.save_campus(p, yaml.safe_dump(s, sort_keys=False))


def typed(mw):
    return lambda c: c["units"]["BESS"].update(
        p_mw={"value": mw, "source": "datasheet"},
        s_mva={"value": 1.2 * mw, "source": "datasheet"},
    )


with SessionLocal() as db:
    user = db.scalar(select(User).where(User.email == "admin@example.com"))

    def make(name, first, second, change=None, record=True, left_out=None):
        p = pr.create_root(db, user, name)
        put(p, first)
        ce.draft(p)
        if change:
            edit(p, change)
        if not record:
            (ce.campus_dir(p) / cf.RECORD_FILE).unlink()
        if left_out:
            r, _ = cf.read_record(p)
            cf.write_record(p, r["campus"], {"left_out": left_out})
        put(p, second)
        print(name, p.id)
        try:
            for x in cf.plan(p, ce._network(p)).lines:
                print("  ", x["check"], x["text"])
        except Exception as e:
            print("  REFUSED", e)

    make(
        "Every kind 3",
        net(pv2=3.0),
        net(bess=20.0, pv2=0, gens=[("genset_new", "mv", 30.0)], tie=0.0),
        typed(4.0),
    )
    make(
        "Refused 3",
        net(gens=[("genset_new", "mv", 30.0)]),
        net(gens=[("genset_new", "mv", 30.0)]),
        lambda c: c["units"].pop("GENSET_NEW"),
    )
    make(
        "Older project 3",
        net(),
        net(bess=20.0, gens=[("genset_new", "mv", 30.0)]),
        record=False,
    )
    make(
        "Older with ties 3",
        net(tie=1.0),
        net(
            tie=0.0,
            b2=True,
            gens=[("genset_new", "b2", 30.0), ("genset_old", "b2", 5.0)],
            tie_c=True,
        ),
        record=False,
    )
    six = [(x, "mv", mw) for x, mw in zip("abcdef", (1.0, 2.0, 3.0, 4.0, 50.0, 0.5))]
    make("Six left out 3", net(), net(gens=six), left_out={"units": list("abcdef")})
    make(
        "Typed kind 3",
        net(),
        net(bess=20.0),
        lambda c: c["units"]["PV2"].update(kind="wind"),
    )
    make("One old value 4", net(), net(pv2=0), record=False)
    make("One updated value 6", net(), net(hours=4.0), record=False)
    make(
        "Refused bus 4",
        net(b2=True),
        net(b2=True, line="on"),
        left_out={"cables": ["on"]},
    )
    db.commit()
