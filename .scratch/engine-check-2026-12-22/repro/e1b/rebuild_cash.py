# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Rebuild every period's operating cash of the finance case from the solved network alone (numpy and pandas;
no app code computes a figure). Usage: python rebuild_cash.py <dir with the pickles of dump_case.py> <template>..."""
import pickle
import sys

import numpy as np
import pandas as pd

FRAMES = (("Generator", "generators", "p_nom"), ("Link", "links", "p_nom"), ("StorageUnit", "storage_units", "p_nom"),
          ("Store", "stores", "e_nom"))


def series(q, c, a, k, default=0.0):
    t = q.get(c + "_t", {}).get(a)
    if t is not None and k in t:
        return t[k].to_numpy(float)
    v = q[c].at[k, a] if a in q[c] else default
    return np.full(len(q["snapshots"]), default if v is None or v != v else float(v))


def size(q, c, k, nom):
    return float(q[c].at[k, nom + "_opt" if q[c].at[k, nom + "_extendable"] else nom])


def rebuild(o):
    """{period: {stream: owner-signed EUR per operating year}}, and MWh per generator."""
    q, cm = o["post"], o["cfg"]["commercial"]
    snaps, w = q["snapshots"], q["w"]["objective"].to_numpy(float)
    multi = isinstance(snaps, pd.MultiIndex)
    per = np.array([s[0] for s in snaps]) if multi else np.zeros(len(snaps), int)
    ts = pd.DatetimeIndex([s[1] for s in snaps] if multi else snaps).tz_localize("UTC").tz_convert(cm.get("timezone") or "UTC")
    imp = series(q, "links", "p0", cm["poc_link"]).clip(0)
    exp = series(q, "links", "p0", cm["export_link"]).clip(0) if cm.get("export_link") else np.zeros(len(w))
    out, mwh, fuel_t = {}, {}, {}
    for p in np.unique(per):
        m = per == p
        row = dict.fromkeys(("bill_energy", "bill_demand", "export", "wholesale_import", "contracts", "fom", "opex"), 0.0)
        for it in (cm.get("import_tariff") or {}).get("items", []):
            flow = {"import": imp, "export": exp}.get(it["measured_on"], imp)
            rate = np.full(len(w), np.nan)
            for pr in sorted(it["periods"], key=lambda x: x.get("start_hour") is None):
                hit = np.isnan(rate)
                if pr.get("start_hour") is not None:
                    hit &= (ts.hour >= pr["start_hour"]) & (ts.hour < pr["end_hour"])
                if pr.get("months"):
                    hit &= np.isin(ts.month, pr["months"])
                rate = np.where(hit, pr["rate"], rate)
            if it["kind"] == "energy":
                row["bill_energy"] -= float((w * flow * rate * 1000)[m].sum()) * (1 if it["direction"] == "cost" else -1)
            else:
                months = ts.strftime("%Y-%m").to_numpy()
                row["bill_demand"] -= sum(flow[m & (months == mo)].max() * 1000 * rate[m & (months == mo)].max()
                                          for mo in np.unique(months[m]))
        lt = q["links_t"]
        if "ic_export_price" in lt:
            row["export"] = float((w * exp * lt["ic_export_price"][cm["export_link"]].to_numpy(float))[m].sum())
        if "ic_import_price" in lt:
            row["wholesale_import"] = -float((w * imp * lt["ic_import_price"][cm["poc_link"]].to_numpy(float))[m].sum())
        for c in cm.get("contracts") or []:
            row["contracts"] += contract(q, c, w, m)
        for comp, c, nom in FRAMES:
            for k, d in q[c].iterrows():
                life = d.get("lifetime", np.inf)
                alive = not multi or (d["build_year"] <= p < d["build_year"] + life)
                if alive:
                    fom = d.get("fom_cost", 0.0)
                    row["fom"] -= (0.0 if fom != fom else float(fom)) * size(q, c, k, nom) * w[m].sum() / (8784 if w[m].sum() == 8784 else 8760)
                if c == "links":
                    x = series(q, c, "p0", k)
                elif c == "storage_units":
                    x = series(q, c, "p", k).clip(0)
                else:
                    x = series(q, c, "p", k)
                row["opex"] -= float((w * np.abs(x) * series(q, c, "marginal_cost", k))[m].sum())
                if c == "generators":
                    mwh[(int(p), k)] = float((w * x)[m].sum())
        out[int(p)] = row
    return out, mwh


def contract(q, c, w, m):
    """A PPA's yearly cash from the contract text: + when the plant owner sells, - when the site buys."""
    hours = w[m].sum()
    year = int(pd.Series(w, index=pd.DatetimeIndex(q["snapshots"]).year).groupby(level=0).sum().idxmax())
    grow = (1 + c.get("indexation_pct_per_year", 0) / 100) ** (year - (c.get("base_year") or year))
    sign = 1 if c["seller"] != "market" else -1
    refs = q.get("buses_t", {}).get("ic_ref_price")
    ref = refs["ic:contract:" + c["id"]].to_numpy(float) if refs is not None else None
    if c["kind"] == "baseload":
        return sign * float(((c["price"] * grow - ref) * c["baseload_mw"] * w)[m].sum())
    assert c["type"] == "ppa" and c["kind"] == "pay_as_produced", c
    g = (sum(series(q, "generators", "p", a) for a in c["asset_ids"]) * c.get("share", 1.0) * w)[m]
    price = np.full(len(g), c["price"] * grow)
    if c.get("settlement") == "financial":
        g = np.where(c["suspend_on_negative_price"] & (ref[m] < 0), 0, g)
        price = price - ref[m]
    if c.get("pricing") == "market_plus_premium":
        price = np.clip(ref[m] + c["premium_eur_per_mwh"] * grow, c["floor"], c["cap"])
    if c.get("volume_cap_mwh_per_year"):
        left, kept = c["volume_cap_mwh_per_year"] * hours / 8760, []
        for x in g:
            kept.append(min(x, left))
            left -= kept[-1]
        g = np.array(kept)
    return sign * float((price * g).sum())


def real_case(o):
    """The run's own case: solving for a break-even price or for the island unit runs the engine again on a changed copy."""
    return [c for c, _op in o["cases"] if not any("breakeven" in ln.key for T in c.templates for ln in T.lines)][-1]


def booked(case):
    """The finance case's lines in the same groups; the two degradation lines of a generator net to 0 in year 1."""
    out = {}
    for t in case.templates:
        row = dict.fromkeys(("bill_energy", "bill_demand", "export", "wholesale_import", "contracts", "fom", "opex"), 0.0)
        for ln in t.lines:
            k = ln.key
            g = ("contracts" if ln.source == "contract" else "export" if k.startswith("export_price") else
                 "wholesale_import" if k.startswith("import_price") else "bill_energy" if k.startswith("bill:") else
                 "fom" if k.startswith("asset:fom") else "opex" if k.startswith("asset:") else
                 "nets" if "degradation" in k else "other:" + k)
            if ln.amount is None:
                row["NONE " + k] = None
                continue
            row[g] = row.get(g, 0.0) + ln.amount
        out[t.first_year] = row
    return out


if __name__ == "__main__":
    for t in sys.argv[2:]:
        o = pickle.load(open(f"{sys.argv[1]}/{t}.pkl", "rb"))
        if not o["cases"]:
            print("##", t, "no finance case:", o["ic_start"], o["ic"].get("error_code"), o["ic"].get("error"))
            continue
        case = real_case(o)
        mine, mwh = rebuild(o)
        eng = booked(case)
        print("##", t, "owner", case.owner, "periods", list(mine))
        for (p, a), (_y, b) in zip(sorted(mine.items()), sorted(eng.items())):
            for k in {**a, **b}:
                x, y = a.get(k), b.get(k)
                if x or y or y is None:
                    ok = x is not None and y is not None and abs(x - y) <= 1e-6 * max(1, abs(x)) + 0.01
                    print(f"  {p} {k:18} rebuilt {x if x is None else round(x, 2)!s:>18} finance {y if y is None else round(y, 2)!s:>18} {'equal' if ok else 'DIFFERS'}")
        gap = max((abs(v - mwh[(list(mine)[i], g)]) for i, T in enumerate(sorted(case.templates, key=lambda T: T.first_year)[:len(mine)])
                   for g, v in T.energy_mwh.items()), default=0)
        print("  generation, largest gap MWh", round(gap, 6))
        for a in case.assets:
            c, nom = next((c, nom) for comp, c, nom in FRAMES if comp == a.component) if a.component in ("Generator", "Link", "StorageUnit", "Store") else (None, None)
            if c is None or a.overnight_cost is None:
                print("  capex", a.name, a.overnight_cost)
                continue
            d = o["post"][c].loc[a.name]
            oc = d.get("overnight_cost", np.nan)
            mine_new = (size(o["post"], c, a.name, nom) - (float(d[nom]) if d[nom + "_extendable"] else 0)) * oc
            if a.overnight_cost and not abs(mine_new - a.overnight_cost) < 1 + 1e-6 * abs(a.overnight_cost):
                print(f"  capex {a.name}: added size x price {mine_new:.0f}, finance {a.overnight_cost:.0f}, start size {d[nom]}, final {size(o['post'], c, a.name, nom)}")
