"""
PSS/E case import: a ``.raw`` file becomes a ``pypsa.Network`` (owner decision IMPORTS-1).

``read_psse(paths, options)`` reads one RAW file with ``psse_raw_parse`` and maps
its records onto PyPSA components. This module is the only one in the PSS/E
import that imports ``pypsa`` (engine cage, owner ruling 2026-11-17).

**Mapping.** Values are converted by ``psse_raw_parse`` (see its docstring for
the PSS/E conventions and their source).

- Bus: ``v_nom`` = BASKV, ``v_mag_pu_set`` = VM, or VS of a generator that holds
  it. The bus is named by its RAW NAME when that is unique and not blank,
  otherwise ``"<NAME> #<number>"`` or ``"Bus <number>"``. The PSS/E number, area,
  zone, owner and bus type stay as columns.
- Load: P and Q at 1.0 pu voltage (constant power + current + admittance parts);
  the parts stay as columns and a load with voltage-dependent parts is listed in
  ``assumed``.
- Fixed shunt: a ``ShuntImpedance`` in siemens. Switched shunt: a
  ``ShuntImpedance`` held at its initial setting BINIT (listed in ``assumed``);
  its blocks and control band stay as columns.
- Generator: ``p_set`` = PG, ``q_set`` = QG, ``p_nom`` = PT (MBASE when PT is the
  9999 "no limit" default, listed in ``assumed``). Control: the first in-service
  machine on the swing bus is ``Slack``; a machine on a generator or swing bus
  with QT > QB is ``PV``; any other is ``PQ``. Q limits, MBASE, VS, the regulated
  bus and the source impedance stay as columns. A machine regulating a remote
  bus is modelled holding its own terminal (``assumed``).
- Branch: a ``Line`` in ohms and siemens on the from-bus base. The line-end
  shunts GI/BI/GJ/BJ become ``ShuntImpedance`` rows at each end, so they stay
  exact. A branch joining buses of different base kV becomes a 1:1 transformer
  (``assumed``). A branch with R = X = 0 gets X = THRSHZ (0.0001 pu).
- Two-winding transformer: a ``Transformer`` from the winding-1 bus, ``r``/``x``
  on ``s_nom``, ``tap_ratio`` the ideal ratio at bus0, ``phase_shift`` = ANG1.
  The magnetising admittance is an exact ``ShuntImpedance`` at the winding-1 bus,
  never split across both ends (GK A ruling, 2026-11-17).
- Three-winding transformer: a star bus (``v_nom`` = winding-1 bus kV, start
  voltage VMSTAR) and one ``Transformer`` per winding from its bus to the star.
- Areas, zones and owners: bus columns, and their tables in ``psse_case.json``.
- Everything else in the file is listed in ``unmapped`` by the reader.

**Alongside the .raw** (one each, never alone; GK A plan GO D1-D7):

- ``.dyr``: read by ``psse_dyr_parse`` into the ``psse_dynamics.json`` sidecar,
  one entry per record, matched to its generator by bus number and machine ID
  and carrying the machine base and bus kV (see ``dynamics``).
- ``.con``: read by ``contingency_list.read_contingency_list`` onto the network
  under the RAW's identity (``PsseNetIndex``) into ``psse_contingencies.json``;
  every element it does not map is an unmapped row with its line.

``s_nom`` is the PSS/E rating RATEA (v33) or RATE1 (v35/v36). A zero rating
means unrated. A line with RATEA/RATE1 = 0 takes the first positive later rating
(RATEB, RATEC; RATE2..RATE12), else the never-binding bound of
``gridspine.ingest.ratings``: ceil(max(10 × L, the voltage-class floor of its
higher-voltage end)) MVA, where L is Σ |S| of the in-service loads floored at
SBASE. Such a line is listed in ``assumed`` and marked ``s_nom_source`` =
"assumed"; the column exists only when a line is, and the other lines read "file".
Only "assumed" means assumed: a row added later (empty or NaN) is not. A
transformer without a rating takes its
impedance base SBASE1-2 as ``s_nom``, listed in ``assumed``.
"""

from __future__ import annotations

import dataclasses
import json
import math
import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pandas as pd
import pypsa

from gridspine.handoff.contingencies import conmap_path
from gridspine.ingest.contingency_list import (
    _marked,
    _NetIndex,
    read_contingency_list,
)
from gridspine.ingest.frequency import set_frequency
from gridspine.ingest.import_result import (
    Assumed,
    ImportFormatError,
    ImportReport,
    ImportResult,
    Unmapped,
)
from gridspine.ingest.load_pf import FROM_FILE, Q_SET_SOURCE
from gridspine.ingest.psse_dyr_parse import (
    LAYOUTS,
    machine_id,
    parameters,
    read_dyr_text,
)
from gridspine.ingest.psse_raw_parse import (
    RawCase,
    branch_physical,
    load_at_nominal,
    read_raw_text,
    shunt_siemens,
    transformer_windings,
)
from gridspine.ingest.ratings import (
    assumed_rating_mva,
    default_marginal_costs,
    source_column,
    total_load_mva,
)
from gridspine.producers import inactive_parts
from gridspine.schema.contracts import ContractError

inactive_parts.install()

FORMAT_ID = "psse"
THRSHZ = 1e-4  # PSS/E's zero-impedance threshold, pu
#: Plain names of the transformer control modes COD (1..5), for ``assumed`` text.
_CONTROL = {
    1: "voltage",
    2: "reactive power flow",
    3: "active power flow (phase shift)",
    4: "DC line",
    5: "asymmetric active power flow",
}


def _rating_label(col: str) -> str:
    """The plain label of a rating column: RATEB -> "B", RATE3 -> "3"."""
    return col.removeprefix("RATE")


_NO_LIMIT = 9999.0
_BUS_TYPE = {1: "load bus", 2: "generator bus", 3: "swing bus", 4: "isolated"}


def read_psse(paths: Sequence[Path], options: Mapping[str, Any]) -> ImportResult:
    paths = [Path(p) for p in paths]
    raw, dyr, con, conmap, others = _split(paths)
    try:
        case = read_raw_text(_text(raw), version=options.get("version"))
    except ContractError as exc:
        raise ImportFormatError(f"{raw.name}: {exc}") from exc
    try:
        net, counts, assumed, warnings = build_network(case)
    except ContractError as exc:
        raise ImportFormatError(f"{raw.name}: {exc}") from exc
    unmapped = [Unmapped(item, reason) for item, reason in case.unmapped]
    unmapped += [
        Unmapped(p.name, "not a PSS/E file this import reads (.raw, .dyr, .con)")
        for p in others
    ]
    warnings = case.warnings + warnings
    sidecars = {"psse_case.json": case_summary(case)}
    if dyr is not None:
        side, um, warn, n_rec = dynamics(dyr.name, _text(dyr), net, raw.name)
        sidecars["psse_dynamics.json"] = side
        unmapped += um
        warnings += warn
        counts["Dynamic records"] = n_rec
    if con is not None:
        raw_names = (
            {
                int(i): str(nm).strip()
                for i, nm in zip(case.tables["bus"]["I"], case.tables["bus"]["NAME"])
            }
            if "NAME" in case.tables["bus"]
            else {}
        )
        side, um, n_con = contingencies(con.name, _text(con), net, raw_names, conmap)
        sidecars["psse_contingencies.json"] = side
        unmapped += um
        counts["Contingencies"] = n_con
    assumed = [Assumed(*a) for a in case.assumed] + assumed
    report = ImportReport(
        source_format=FORMAT_ID,
        source_files=[p.name for p in paths],
        counts=counts,
        unmapped=unmapped,
        assumed=assumed,
        warnings=warnings,
    )
    return ImportResult(network=net, report=report, sidecars=sidecars)


def _split(paths):
    """
    ``(raw, dyr | None, con | None, conmap | None, others)``; refuses what
    cannot be read as one case. ``conmap`` is ``<con stem>.conmap.csv`` when
    it is among ``paths``, else the one beside the ``.con``, else None.
    """
    by_ext: dict[str, list[Path]] = {".raw": [], ".dyr": [], ".con": []}
    others = []
    for p in paths:
        by_ext.get(p.suffix.lower(), others).append(p)
    raws = by_ext[".raw"]
    if len(raws) != 1:
        extra = [p.name for p in by_ext[".dyr"] + by_ext[".con"]]
        why = (
            f"; {', '.join(extra)} is read onto the .raw case it belongs to, so add that .raw file"
            if extra and not raws
            else ""
        )
        raise ImportFormatError(
            f"a PSS/E import needs exactly one .raw file, got {len(raws)}: "
            f"{', '.join(p.name for p in paths) or 'none'}{why}"
        )
    for ext in (".dyr", ".con"):
        if len(by_ext[ext]) > 1:
            raise ImportFormatError(
                f"a PSS/E import takes at most one {ext} file, got "
                f"{len(by_ext[ext])}: {', '.join(p.name for p in by_ext[ext])}"
            )
    dyr, con = (by_ext[ext][0] if by_ext[ext] else None for ext in (".dyr", ".con"))
    conmap = None
    if con is not None:
        given = [p for p in others if p.name == conmap_path(con).name]
        others = [p for p in others if p not in given]
        conmap = given[0] if given else _label_map(con)
    return raws[0], dyr, con, conmap, others


def _text(path: Path) -> str:
    try:
        return path.read_text(encoding="latin-1")
    except OSError as exc:
        raise ImportFormatError(
            f"{path.name}: cannot be read ({exc.strerror})"
        ) from exc


def case_summary(case: RawCase) -> dict:
    """The case header and the area, zone and owner tables, JSON-ready."""

    def rows(name, cols):
        t = case.tables.get(name)
        if t is None or not len(t):
            return []
        return [
            {
                c: (
                    int(r[c])
                    if isinstance(r[c], int | float) and c in ("I", "ISW")
                    else r[c]
                )
                for c in cols
            }
            for r in t.to_dict("records")
        ]

    out = {
        "psse_version": case.version,
        "system_base_mva": case.sbase,
        "base_frequency_hz": case.basfrq,
        "title": case.title,
        "areas": rows("area", ["I", "ARNAME", "ISW", "PDES", "PTOL"]),
        "zones": rows("zone", ["I", "ZONAME"]),
        "owners": rows("owner", ["I", "OWNAME"]),
    }
    json.dumps(out, allow_nan=False)
    return out


def _names(t, num_key, name_key, fallback):
    """Unique display names: the RAW name when unique and not blank."""
    names = [str(n).strip() for n in t[name_key]] if name_key in t else [""] * len(t)
    seen = pd.Series(names).value_counts()
    out = []
    for num, nm in zip(t[num_key], names):
        if nm and seen[nm] == 1:
            out.append(nm)
        elif nm:
            out.append(f"{nm} #{num}")
        else:
            out.append(f"{fallback} {num}")
    return out


def build_network(case: RawCase):
    """``(network, counts, assumed, warnings)`` from a read case."""
    n = pypsa.Network()
    n.name = case.title or "PSS/E import"
    sb = case.sbase
    assumed: list[Assumed] = []
    warnings: list[str] = []
    t = case.tables
    unstated = any(
        parameter == "base frequency (Hz)" for _, parameter, *_ in case.assumed
    )
    if warning := set_frequency(n, case.basfrq, assumed=unstated):
        warnings.append(warning)

    _refuse_repeats(t["load"], "load")
    _refuse_repeats(t["generator"], "generator")
    _refuse_repeats(t["branch"], "branch")

    # ---------------------------------------------------------- buses
    bus = t["bus"]
    names = _names(bus, "I", "NAME", "Bus")
    bname = dict(zip(bus["I"], names))
    kv = dict(zip(bus["I"], bus["BASKV"]))
    ide = dict(zip(bus["I"], bus["IDE"]))
    area_name = _lookup(t.get("area"), "ARNAME")
    zone_name = _lookup(t.get("zone"), "ZONAME")
    owner_name = _lookup(t.get("owner"), "OWNAME")
    n.add(
        "Bus",
        names,
        v_nom=bus["BASKV"].values,
        v_mag_pu_set=bus["VM"].values,
        carrier="AC",
    )
    n.buses.loc[names, "psse_number"] = bus["I"].values
    n.buses.loc[names, "bus_type"] = [_BUS_TYPE.get(i, f"type {i}") for i in bus["IDE"]]
    n.buses.loc[names, "area"] = [area_name.get(a, str(a)) for a in bus["AREA"]]
    n.buses.loc[names, "zone"] = [zone_name.get(z, str(z)) for z in bus["ZONE"]]
    n.buses.loc[names, "owner"] = [owner_name.get(o, str(o)) for o in bus["OWNER"]]
    n.buses.loc[names, "v_ang_start_deg"] = bus["VA"].values
    n.buses["psse_number"] = n.buses["psse_number"].astype(int)
    isolated = {b for b, i in ide.items() if i == 4}
    if isolated:
        warnings.append(
            f"{len(isolated)} bus(es) marked isolated in the file; everything "
            "connected to them is imported switched off"
        )

    def live(bus_no, status):
        return bool(status) and bus_no not in isolated

    # ---------------------------------------------------------- loads
    ld = t["load"]
    if len(ld):
        lnames = [f"Load {bname[b]} {i}" for b, i in zip(ld["I"], ld["ID"])]
        p, q = load_at_nominal(ld)
        n.add(
            "Load",
            lnames,
            bus=[bname[b] for b in ld["I"]],
            p_set=p.values,
            q_set=q.values,
            active=[live(b, s) for b, s in zip(ld["I"], ld["STATUS"])],
            **{Q_SET_SOURCE: FROM_FILE},
        )
        for col, src in (
            ("p_constant_power_mw", "PL"),
            ("q_constant_power_mvar", "QL"),
            ("p_constant_current_mw", "IP"),
            ("q_constant_current_mvar", "IQ"),
            ("p_constant_admittance_mw", "YP"),
            ("q_constant_admittance_mvar", "YQ"),
        ):
            n.loads.loc[lnames, col] = ld[src].values
        n.loads.loc[lnames, "psse_id"] = ld["ID"].values
        for nm, r in zip(lnames, ld.to_dict("records")):
            if any(r[k] for k in ("IP", "IQ", "YP", "YQ")):
                assumed.append(
                    Assumed(
                        nm,
                        "voltage dependence",
                        "taken at 1.0 pu",
                        "the load has constant-current or constant-admittance parts; "
                        "they are added to its demand at nominal voltage",
                    )
                )

    # ---------------------------------------------------------- shunts
    shunts = []  # (name, bus_no, g_S, b_S, active, kind)
    for r in t["fixed_shunt"].to_dict("records"):
        g, b = shunt_siemens(kv[r["I"]], r["GL"], r["BL"])
        shunts.append(
            (
                f"Shunt {bname[r['I']]} {r['ID']}",
                r["I"],
                g,
                b,
                live(r["I"], r["STATUS"]),
                "fixed",
            )
        )
    for k, r in enumerate(t["switched_shunt"].to_dict("records")):
        sid = r.get("ID", str(k + 1))
        nm = f"Switched shunt {bname[r['I']]} {sid}"
        g, b = shunt_siemens(kv[r["I"]], 0.0, r["BINIT"])
        shunts.append((nm, r["I"], g, b, live(r["I"], r["STAT"]), "switched"))
        reg = abs(r.get("SWREG", r.get("SWREM", 0)) or 0)
        remote = (
            f"; the file has it regulate remote bus {reg}"
            if reg not in (0, r["I"])
            else ""
        )
        assumed.append(
            Assumed(
                nm,
                "susceptance setting",
                float(r["BINIT"]),
                "held at its initial switched-shunt setting (Mvar at 1.0 pu); "
                "voltage-controlled switching is not modelled" + remote,
            )
        )

    # ---------------------------------------------------------- generators
    gen = t["generator"]
    if len(gen):
        gnames = [f"Gen {bname[b]} {i}" for b, i in zip(gen["I"], gen["ID"])]
        controls, p_nom, p_min = [], [], []
        slack_taken = set()
        for nm, r in zip(gnames, gen.to_dict("records")):
            on = live(r["I"], r["STAT"])
            typ = ide[r["I"]]
            if typ == 3 and on and r["I"] not in slack_taken:
                controls.append("Slack")
                slack_taken.add(r["I"])
            elif typ in (2, 3) and r["QT"] > r["QB"]:
                controls.append("PV")
            else:
                controls.append("PQ")
            if 0 < r["PT"] < _NO_LIMIT:
                pn = r["PT"]
            else:
                pn = r["MBASE"]
                assumed.append(
                    Assumed(
                        nm,
                        "rated power (MW)",
                        float(pn),
                        f"the file gives a maximum output of {r['PT']:g} MW, which is "
                        "no usable limit, so the machine base power is used",
                    )
                )
            p_nom.append(pn)
            p_min.append(r["PB"] / pn if (pn > 0 and r["PB"] > -_NO_LIMIT) else 0.0)
            reg = r["IREG"]
            if controls[-1] != "PQ" and reg not in (0, r["I"]):
                assumed.append(
                    Assumed(
                        nm,
                        "regulated bus",
                        bname[r["I"]],
                        f"the file regulates remote bus {reg}; the machine holds "
                        "its own terminal at its voltage setpoint",
                    )
                )
        n.add(
            "Generator",
            gnames,
            bus=[bname[b] for b in gen["I"]],
            control=controls,
            p_nom=p_nom,
            p_set=gen["PG"].values,
            q_set=gen["QG"].values,
            p_min_pu=p_min,
            active=[live(b, s) for b, s in zip(gen["I"], gen["STAT"])],
        )
        for col, src in (
            ("q_max_mvar", "QT"),
            ("q_min_mvar", "QB"),
            ("v_set_pu", "VS"),
            ("machine_base_mva", "MBASE"),
            ("source_r_pu", "ZR"),
            ("source_x_pu", "ZX"),
            ("p_max_mw", "PT"),
            ("p_min_mw", "PB"),
            ("regulated_bus", "IREG"),
            ("q_share_percent", "RMPCT"),
            ("wind_control_mode", "WMOD"),
        ):
            n.generators.loc[gnames, col] = gen[src].values
        n.generators.loc[gnames, "psse_id"] = gen["ID"].values
        for nm, ctl, r in zip(gnames, controls, gen.to_dict("records")):
            if ctl != "PQ" and live(r["I"], r["STAT"]):
                n.buses.at[bname[r["I"]], "v_mag_pu_set"] = r["VS"]

    # ---------------------------------------------------------- branches
    br = t["branch"]
    rate_cols = (
        [f"RATE{k}" for k in range(1, 13)]
        if case.version >= 35
        else ["RATEA", "RATEB", "RATEC"]
    )
    rate1 = rate_cols[0]
    # the bound an unrated line takes (gridspine.ingest.ratings): total load
    # floored at SBASE, so a load-free case still scales with its base
    load_mva = total_load_mva(n.loads)
    assumed_lines: list[str] = []
    n_lines = n_branch_tr = 0
    if len(br):
        branch_names = _branch_names(br, bname, case.version)
        for nm, r in zip(branch_names, br.to_dict("records")):
            i, j = r["I"], r["J"]
            on = live(i, r["ST"]) and live(j, r["ST"])
            x = r["X"]
            if r["R"] == 0 and x == 0:
                x = THRSHZ
                assumed.append(
                    Assumed(
                        nm,
                        "reactance (pu)",
                        THRSHZ,
                        "R = X = 0 in the file (a zero-impedance jumper); PSS/E's "
                        f"zero-impedance threshold ({THRSHZ:g} pu) is used",
                    )
                )
                r = {**r, "X": x}
            rate = r[rate1]
            if kv[i] != kv[j]:
                s_nom = rate if rate > 0 else sb
                n.add(
                    "Transformer",
                    nm,
                    bus0=bname[i],
                    bus1=bname[j],
                    s_nom=s_nom,
                    model="pi",
                    r=r["R"] * s_nom / sb,
                    x=r["X"] * s_nom / sb,
                    b=r["B"] * sb / s_nom,
                    tap_ratio=1.0,
                    active=on,
                )
                n.transformers.at[nm, "psse_circuit"] = r["CKT"]
                if rate <= 0:
                    assumed.append(
                        Assumed(
                            nm,
                            "thermal rating (MVA)",
                            sb,
                            f"the file gives no thermal rating; the system base power "
                            f"({sb:g} MVA) is used as the transformer base, so set a real "
                            "rating",
                        )
                    )
                assumed.append(
                    Assumed(
                        nm,
                        "branch type",
                        "1:1 transformer",
                        f"joins buses of {kv[i]:g} kV and {kv[j]:g} kV; a line has one voltage, "
                        "so the branch is a 1:1 transformer with its per-unit impedance",
                    )
                )
                n_branch_tr += 1
                phys = branch_physical(case, r)
            else:
                phys = branch_physical(case, r)
                s_nom = rate
                if rate <= 0:
                    s_nom, why = _line_rating(r, rate_cols, load_mva, sb, kv[i], kv[j])
                    assumed_lines.append(nm)
                    assumed.append(Assumed(nm, "thermal rating (MVA)", s_nom, why))
                n.add(
                    "Line",
                    nm,
                    bus0=bname[i],
                    bus1=bname[j],
                    r=phys["r_ohm"],
                    x=phys["x_ohm"],
                    b=phys["b_siemens"],
                    s_nom=s_nom,
                    active=on,
                    length=r["LEN"],
                )
                n.lines.at[nm, "psse_circuit"] = r["CKT"]
                n_lines += 1
            for end, bno in (("from", i), ("to", j)):
                g, b = phys[f"g_{end}_siemens"], phys[f"b_{end}_siemens"]
                if g or b:
                    # line-end shunts are on the from-bus base; re-base to this end's kV
                    scale = (kv[i] / kv[bno]) ** 2
                    shunts.append(
                        (
                            f"{nm} {end}-end shunt",
                            bno,
                            g * scale,
                            b * scale,
                            on,
                            "line end",
                        )
                    )

    # ---------------------------------------------------------- transformers
    tr = t["transformer"]
    n2 = n3 = 0
    used_labels = set(n.lines.index) | set(n.transformers.index)
    for r in tr.to_dict("records"):
        three = bool(r["K"])
        label = r["NAME"].strip() or (
            f"Transformer {r['I']}-{r['J']}-{r['K']} {r['CKT']}"
            if three
            else f"Transformer {r['I']}-{r['J']} {r['CKT']}"
        )
        base, k = label, 1
        while label in used_labels:
            k += 1
            label = f"{base} ({k})"
        used_labels.add(label)
        windings = transformer_windings(case, r)
        if three:
            star = f"{label} star"
            n.add("Bus", star, v_nom=kv[r["I"]], v_mag_pu_set=r["VMSTAR"], carrier="AC")
            n.buses.at[star, "psse_number"] = 0
            n.buses.at[star, "bus_type"] = "three-winding star point"
            n.buses.at[star, "v_ang_start_deg"] = r["ANSTAR"]
            n3 += 1
        else:
            n2 += 1
        for k in range(1, 4 if three else 2):
            cod = r.get(f"COD{k}", 0)
            if cod > 0:  # a negative code is control switched off in the file
                angle = abs(cod) == 3
                assumed.append(
                    Assumed(
                        label,
                        f"winding {k} {'phase angle (deg)' if angle else 'tap ratio'}",
                        float(r[f"ANG{k}"] if angle else r[f"WINDV{k}"]),
                        f"automatic {_CONTROL.get(abs(cod), 'tap or phase')} control "
                        f"(control mode {cod}) of winding {k} is not modelled; held at "
                        "the file's setting",
                    )
                )
        for w in windings:
            nm = label if not three else f"{label} winding {w['winding']}"
            to = bname[w["to"]] if w["to"] is not None else star
            on = (
                w["in_service"]
                and live(w["bus"], 1)
                and (w["to"] is None or live(w["to"], 1))
            )
            s_nom = w["rate_mva"]
            if s_nom <= 0:
                base_key = (
                    "SBASE1-2"
                    if w["winding"] in (0, 1)
                    else ("SBASE2-3" if w["winding"] == 2 else "SBASE3-1")
                )
                s_nom = r[base_key]
                assumed.append(
                    Assumed(
                        nm,
                        "rating (MVA)",
                        float(s_nom),
                        "the file gives no thermal rating; its winding impedance base "
                        f"power ({s_nom:g} MVA) is used",
                    )
                )
            n.add(
                "Transformer",
                nm,
                bus0=bname[w["bus"]],
                bus1=to,
                s_nom=s_nom,
                model="pi",
                r=w["r_pu"] * s_nom / sb,
                x=w["x_pu"] * s_nom / sb,
                g=0.0,
                b=0.0,
                tap_ratio=w["tap"],
                tap_side=0,
                phase_shift=w["shift_deg"],
                active=on,
            )
            n.transformers.at[nm, "psse_circuit"] = r["CKT"]
            n.transformers.at[nm, "vector_group"] = r.get("VECGRP", "")
            if w["g_pu"] or w["b_pu"]:
                k1 = kv[w["bus"]]
                shunts.append(
                    (
                        f"{label} magnetising",
                        w["bus"],
                        w["g_pu"] * sb / k1**2,
                        w["b_pu"] * sb / k1**2,
                        on,
                        "magnetising",
                    )
                )

    if shunts:
        sn = _unique([s[0] for s in shunts])
        shunts = [(nm, *s[1:]) for nm, s in zip(sn, shunts)]
        n.add(
            "ShuntImpedance",
            sn,
            bus=[bname[s[1]] for s in shunts],
            g=[s[2] for s in shunts],
            b=[s[3] for s in shunts],
            active=[s[4] for s in shunts],
        )
        n.shunt_impedances.loc[sn, "shunt_kind"] = [s[5] for s in shunts]
    sw = t["switched_shunt"]
    if len(sw):
        swn = [s[0] for s in shunts if s[5] == "switched"]
        n.shunt_impedances.loc[swn, "v_high_pu"] = sw["VSWHI"].values
        n.shunt_impedances.loc[swn, "v_low_pu"] = sw["VSWLO"].values
        n.shunt_impedances.loc[swn, "control_mode"] = sw["MODSW"].values
        n.shunt_impedances.loc[swn, "blocks_mvar"] = [
            "; ".join(
                f"{int(r[f'N{k}'])}x{r[f'B{k}']:g}" for k in range(1, 9) if r[f"N{k}"]
            )
            for r in sw.to_dict("records")
        ]

    if assumed_lines:  # marks a rating results must not read as real
        n.lines["s_nom_source"] = source_column(n.lines.index, assumed_lines)
    # RAW carries no cost data
    assumed += [Assumed(*a) for a in default_marginal_costs(n.generators)]

    lone = _lone_buses(n)
    if lone:
        warnings.append(
            f"{len(lone)} bus(es) have no in-service connection and no generator "
            f"({', '.join(lone)}); PyPSA's power flow "
            "cannot solve such a bus on its own, so switch it out of the study or connect it"
        )

    counts = {
        "Buses": len(bus),
        "Loads": len(ld),
        "Generators": len(gen),
        "Lines": n_lines,
        "Branches imported as transformers": n_branch_tr,
        "Two-winding transformers": n2,
        "Three-winding transformers": n3,
        "Fixed shunts": len(t["fixed_shunt"]),
        "Switched shunts": len(sw),
        "Areas": len(t.get("area", [])),
        "Zones": len(t.get("zone", [])),
        "Owners": len(t.get("owner", [])),
    }
    counts = {k: int(v) for k, v in counts.items() if v}
    return n, counts, assumed, warnings


def _line_rating(r, rate_cols, load_mva, sb, kv_from, kv_to):
    """
    ``(s_nom, why)`` for a line whose first rating is 0: the first positive
    later rating, else the never-binding bound (SBASE ``sb`` floors the load).
    """
    for col in rate_cols[1:]:
        if r[col] > 0:
            return float(r[col]), (
                f"the normal rating is 0; rating {_rating_label(col)} = {r[col]:g} MVA "
                "is used, the first rating the file gives. Set the normal rating "
                "before you read loading"
            )
    bound = assumed_rating_mva(max(load_mva, sb), kv_from, kv_to)
    return bound, (
        "the file gives no thermal rating (a normal rating of 0 means unrated), so a "
        f"bound that never binds is used: 10 × the total load {load_mva:.1f} MVA (at "
        f"least the system base power, {sb:g} MVA), or the {max(kv_from, kv_to):g} kV "
        "class floor if higher. "
        "Set a real rating before you read loading"
    )


def _lone_buses(n):
    """
    Buses that form an island of one with no active generator (PyPSA 1.x's
    single-bus power flow needs a generator there).
    """
    n.determine_network_topology()
    sizes = n.buses["sub_network"].value_counts()
    gen_buses = set(n.generators.loc[n.generators["active"], "bus"])
    return [
        b
        for b, sub in n.buses["sub_network"].items()
        if sizes[sub] == 1 and b not in gen_buses
    ]


def _refuse_repeats(t, what):
    """
    Refuse a record whose PSS/E identity repeats an earlier one: ``(I, ID)`` for a
    load or generator, ``(I, J, CKT)`` in either direction for a branch. PSS/E
    rejects such a case; importing it would give both records one name, so one
    would be lost (issue 03).
    """
    seen = {}
    for r in t.to_dict("records") if len(t) else []:
        if what == "branch":
            key = (min(r["I"], r["J"]), max(r["I"], r["J"]), r["CKT"])
            desc = f"branch {r['I']}-{r['J']} circuit {r['CKT']!r}"
        else:
            key = (r["I"], r["ID"])
            desc = f"{what} {r['ID']!r} at bus {r['I']}"
        if key in seen:
            raise ContractError(
                f"RAW line {r['_line']}: {desc} repeats the one at RAW line {seen[key]}; "
                "PSS/E identifies each by it, so give the record its own ID"
            )
        seen[key] = r["_line"]


def _unique(names):
    """Names made unique in order: a repeat gets " (2)", " (3)", ..."""
    seen, out = {}, []
    for nm in names:
        k = seen.get(nm, 0) + 1
        seen[nm] = k
        out.append(nm if k == 1 else f"{nm} ({k})")
    return out


def _lookup(t, col):
    if t is None or not len(t):
        return {}
    return {int(i): (str(nm).strip() or str(int(i))) for i, nm in zip(t["I"], t[col])}


def _branch_names(br, bname, version):
    out = []
    for r in br.to_dict("records"):
        nm = str(r.get("NAME", "") or "").strip() if version >= 35 else ""
        out.append(nm or f"Line {bname[r['I']]} - {bname[r['J']]} {r['CKT']}")
    dup = pd.Series(out).duplicated(keep=False)
    return [
        f"{nm} ({r['I']}-{r['J']} {r['CKT']})" if d else nm
        for nm, d, r in zip(out, dup, br.to_dict("records"))
    ]


# ---------------------------------------------------------------- dynamics (.dyr)
_LIST_CAP = 5


def _capped(items, cap=_LIST_CAP):
    items = list(items)
    more = len(items) - cap
    return ", ".join(items[:cap]) + (f" and {more} more" if more > 0 else "")


def _finite(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def dynamics(name: str, text: str, n, raw_name: str):
    """
    ``(psse_dynamics.json, unmapped, warnings, record count)`` for a ``.dyr``
    read onto the imported network ``n``.

    A record is matched to the generator with its bus number and machine ID
    (``psse_dyr_parse.machine_id``, GK A D3). Its parameters are per unit on the
    machine base, so each record carries ``mbase`` and the bus ``bus_kv`` from the
    RAW (D2). A record on a bus with no generator (a load or FACTS model) is kept
    with ``generator`` null and counted in one warning (#1353). A record on an
    unknown bus, or naming a machine ID its bus does not have, is unmapped.
    """
    try:
        records = read_dyr_text(text)
    except ContractError as exc:
        raise ImportFormatError(f"{name}: {exc}") from exc
    num = n.buses["psse_number"].astype(int)
    bus_at = {int(v): b for b, v in num.items() if v > 0}
    gens = n.generators
    machine, ids_at = {}, defaultdict(list)
    if len(gens):
        for g, b, mid in zip(gens.index, gens["bus"], gens["psse_id"]):
            key = (int(num[b]), machine_id(mid))
            machine[key] = g
            ids_at[key[0]].append(key[1])
    rows, unmapped, no_gen = [], [], []
    unknown = defaultdict(list)
    for r in records:
        bus = bus_at.get(r.bus)
        gen = machine.get((r.bus, r.machine))
        item = f"{name} line {r.line}: {r.model} at bus {r.bus} machine {r.machine!r}"
        row = {
            "line": r.line,
            "bus": r.bus,
            "bus_name": bus,
            "machine": r.machine,
            "generator": gen,
            "mbase": _finite(gens.at[gen, "machine_base_mva"]) if gen else None,
            "bus_kv": _finite(n.buses.at[bus, "v_nom"]) if bus else None,
            "model": r.model,
        }
        try:
            named, why = parameters(r)
        except ContractError as exc:
            raise ImportFormatError(f"{name}: {exc}") from exc
        if named is None:
            row["values"] = list(r.values)
            if r.model in LAYOUTS:
                unmapped.append(Unmapped(item, f"{why}; kept as ordered values"))
            else:
                unknown[r.model].append(r.line)
        else:
            row["parameters"] = named
        if bus is None:
            unmapped.append(Unmapped(item, f"bus {r.bus} is not in {raw_name}"))
        elif gen is None and ids_at[r.bus]:
            have = ", ".join(repr(i) for i in ids_at[r.bus])
            unmapped.append(
                Unmapped(
                    item, f"bus {r.bus} has no machine {r.machine!r} (it has {have})"
                )
            )
        elif gen is None:
            no_gen.append(r)
        rows.append(row)
    for model, lines in sorted(unknown.items()):
        unmapped.append(
            Unmapped(
                f"{name}: model {model}",
                f"no parameter names for this model; {len(lines)} record(s) kept as "
                f"ordered values (line {_capped(str(x) for x in lines)})",
            )
        )
    warnings = []
    if no_gen:
        per_model = pd.Series([r.model for r in no_gen]).value_counts().sort_index()
        warnings.append(
            f"{len(no_gen)} dynamic record(s) in {name} sit on a bus with no generator "
            f"and are kept unlinked ({', '.join(f'{m}: {c}' for m, c in per_model.items())}); "
            f"lines {_capped(f'{r.line} (bus {r.bus})' for r in no_gen)}"
        )
    side = {"format": 1, "source": name, "records": rows}
    return side, unmapped, warnings, len(records)


# ---------------------------------------------------------------- contingencies (.con)
#: The .con reader's reason codes in words for the import report.
_CON_REASON = {
    "unknown_bus": "the bus is not in the .raw case",
    "ambiguous_bus": "more than one bus has this name in the .raw case; use its number",
    "unknown_branch": "no branch joins these buses in the .raw case",
    "unknown_circuit": "no branch with this circuit joins these buses",
    "unknown_machine": "the bus has no machine with this ID",
    "unsupported": "a PSS/E command this import does not map",
    "not_representable": "its elements are not one outage the app screens",
    "partial": "matched, but its contingency is left out because another element is unmapped",
}
_SAFE = re.compile(r"[^A-Za-z0-9_-]")


@dataclasses.dataclass(frozen=True)
class _Branch:
    from_bus: str
    to_bus: str
    ckt: str
    element_type: str
    element_index: int


class PsseNetIndex(_NetIndex):
    """
    The imported network under the RAW's identity, for ``read_contingency_list``.

    Buses are their RAW numbers as text; a quoted bus name in the ``.con`` is
    matched against the RAW NAME, so a renamed bus (RAW-NAMES-1) is found by its
    number and a name shared by several buses is ambiguous. A branch is a line or
    two-winding transformer ``(I, J, CKT)``; a machine is ``(I, ID)``. ``element``
    maps each id the reader returns to its PyPSA component and name.
    """

    def __init__(self, n, raw_names: Mapping[int, str]):
        num = n.buses["psse_number"].astype(int)
        name = {b: str(int(v)) for b, v in num.items() if v > 0}
        self.num_of = {name[b]: int(num[b]) for b in name}
        self.name_at_num = {v: k for k, v in self.num_of.items()}
        self.element: dict[str, tuple[str, str]] = {}
        self.by_raw_name = defaultdict(list)
        for b, k in name.items():
            self.by_raw_name[raw_names.get(int(k), b)].append(k)
            self._add(k, "Bus", b)
        gens = n.generators
        self.slack = {
            name[b] for b in gens.loc[gens["control"] == "Slack", "bus"] if b in name
        }
        self.branch, self.pair = {}, set()
        for comp, df in (("Line", n.lines), ("Transformer", n.transformers)):
            ckts = df["psse_circuit"] if "psse_circuit" in df else [None] * len(df)
            for pos, (el, b0, b1, ckt) in enumerate(
                zip(df.index, df["bus0"], df["bus1"], ckts)
            ):
                if b0 not in name or b1 not in name or not isinstance(ckt, str):
                    continue  # a three-winding star leg, or no RAW circuit
                ckt = ckt.strip()
                row = _Branch(name[b0], name[b1], _SAFE.sub("_", ckt), comp, pos)
                for f, t in ((row.from_bus, row.to_bus), (row.to_bus, row.from_bus)):
                    if (f, t, ckt) in self.branch:
                        raise ContractError(
                            f"branch {row.from_bus}-{row.to_bus} circuit {ckt!r} is in the .raw twice"
                        )
                    self.branch[(f, t, ckt)] = row
                    self.pair.add((f, t))
                self._add(f"{row.from_bus}-{row.to_bus}-{row.ckt}", comp, el)
        self.machine = {}
        for g, b, mid in zip(gens.index, gens["bus"], gens.get("psse_id", [])):
            if b in name:
                mid = machine_id(mid)
                uid = f"{name[b]}-{_SAFE.sub('_', mid)}"
                self.machine[(int(name[b]), mid)] = (uid, "gen")
                self._add(uid, "Generator", g)

    def _add(self, eid, component, name):
        if self.element.setdefault(eid, (component, name)) != (component, name):
            raise ContractError(
                f"{component} {name!r} and {self.element[eid][0]} {self.element[eid][1]!r} "
                f"read as one contingency element {eid!r}"
            )

    def bus(self, token):
        if isinstance(token, int):
            name = self.name_at_num.get(token)
            return (name, None) if name else (None, "unknown_bus")
        hits = self.by_raw_name.get(token, [])
        if len(hits) > 1:
            return None, "ambiguous_bus"
        return (hits[0], None) if hits else (None, "unknown_bus")


def _label_map(con: Path):
    """The label map beside a ``.con`` written by ``write_con``, or None."""
    path = conmap_path(con)
    return path if path.exists() else None


def contingencies(name: str, text: str, n, raw_names: Mapping[int, str], conmap=None):
    """
    ``(psse_contingencies.json, unmapped, contingency count)`` for a ``.con``
    read with ``contingency_list.read_contingency_list`` onto ``n``. Every
    element the reader leaves out is an unmapped row with its line (GK A D6).
    """
    mark = _marked(text)
    if mark is not None and conmap is None:
        raise ImportFormatError(
            f"{name}: written with a label map; import {conmap_path(name).name} "
            "together with the .con"
        )
    try:
        idx = PsseNetIndex(n, raw_names)
        got = read_contingency_list(text, idx, fmt="con", conmap=conmap)
    except ContractError as exc:
        raise ImportFormatError(f"{name}: {exc}") from exc
    rows = []
    for rec in got.contingencies.to_dict("records"):
        ids = [str(e) for e in rec["element_ids"]]
        rows.append(
            {
                "contingency_id": rec["contingency_id"],
                "kind": rec["kind"],
                "order": int(rec["order"]),
                "element_ids": ids,
                "elements": [
                    {"component": idx.element[e][0], "name": idx.element[e][1]}
                    for e in ids
                ],
            }
        )
    unmatched = [
        {
            "contingency_id": r["contingency_id"],
            "line": int(r["line"]),
            "element": r["element"],
            "reason": r["reason"],
        }
        for r in got.unmatched.to_dict("records")
    ]
    unmapped = [
        Unmapped(
            f"{name} line {u['line']}: {u['element']}",
            _CON_REASON[u["reason"]]
            + (f" (contingency {u['contingency_id']})" if u["contingency_id"] else ""),
        )
        for u in unmatched
    ]
    side = {"format": 1, "source": name, "contingencies": rows, "unmatched": unmatched}
    return side, unmapped, len(rows)
