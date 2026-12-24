# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""DC chain 46b: the project's power-quality check at the point of connection,
as the app reads it.

``build`` gathers ``pq_check.check``'s inputs for one project and runs it:

- the emission set: the template default from the project's DC load spec and
  hires settings (``pq_check.template_emission_set``);
- the sub-second windows of issue 06, read back through
  ``dc_hires_load.load_windows`` with the digest the project's current inputs
  give (as ``load_smoothing_view.current_manifest`` does). Stale or missing
  windows are never regenerated here: the check runs without them, lists the
  windows as a data gap and so never passes;
- the study basis (``study_chain.study_basis``);
- the point of connection from the open network: the governing PoC's S_k'' and
  voltage (the grid-readiness scorecard's readers), the project's X/R
  (``project_settings.poc_xr``) and I_L by the scorecard's TDD rule (the
  connection's rated import), named as the proxy it is. Without an import the
  check's own fallback applies, with its own source.

Pure and read-only: nothing is written, and the network is only read. The
emission units the DC template's Loads carry (``UNIT_LOADS``) take the
spectrum and topology stated on those Loads first (46c). The verdict is
recorded only by ``pq_record`` (a check record, never a stage): the answer
drops ``criteria_judged`` and says ``record_state`` (none, current, stale or
unknown) and ``recorded`` (true only while the record is current).
``indicative`` and ``demo_units`` say when the verdict rests on the harmonic
screen's demo spectra.
"""

from __future__ import annotations

import pathlib

from services.study_chain import pq_check, pq_record

#: ``windows_state`` values: the 06 windows are current, were made from other
#: inputs (or cannot be read back), or were never generated.
WINDOWS_CURRENT, WINDOWS_STALE, WINDOWS_NONE = "current", "stale", "none"
#: I_L as the import capacity: capacity is at least the maximum demand IEEE 519
#: means, so TDD reads low (optimistic).
IL_IMPORT_PROXY = "import capacity as I_L (assumed, TDD optimistic)"
#: Every key of ``build``'s answer.
KEYS = frozenset(
    {
        "verdict",
        "qualifier",
        "indicative",
        "demo_units",
        "recorded",
        "worst",
        "rows",
        "emissions",
        "flicker",
        "data_gaps",
        "fingerprint",
        "poc",
        "ledger",
        "windows_state",
        "record_state",
    }
)


#: The template's emission units that a network Load carries, by the names the
#: DC template gives its loads (``dc_cooling_plant.IT_LOAD`` / ``COOLING_LOAD``).
#: The auxiliary load has no Load of its own and stays declared linear.
UNIT_LOADS = {"ups_rectifiers": "it_load", "cooling_drives": "cooling"}


#: Why there is no check, by ``site_facts.has_data_centre``: none, not known, or one whose set-up cannot be used.
NO_CHECK = {
    False: "Power quality is checked for data-centre loads only. This project has none.",
    None: "Not checked: the app can't tell whether this project has a data-centre load.",
    True: "Not checked: the project has a data-centre load, but its set-up is missing or cannot be read.",
}


class NotADataCentre(ValueError):
    """The project has no DC load spec, so it has no DC emission set."""


class DataCentreNotKnown(ValueError):
    """The project has no usable DC load spec, and its loads do not say that it needs none."""


class SettingsUnreadable(ValueError):
    """The stored hires settings no longer validate."""


class BasisUnreadable(ValueError):
    """The study basis cannot be read."""


def _windows(project_dir, spec, load, timezone):
    from services import dc_hires_load as H
    from services.dc_cooling_plant import CoolingPlantUnreadable

    if not (pathlib.Path(project_dir) / H.HIRES_DIR / H.MANIFEST).is_file():
        return WINDOWS_NONE, []
    try:
        # cooling=None: the identity the Generate path uses (load_smoothing_view.current_manifest).
        digest = H.inputs_digest(spec, load, timezone=timezone, cooling=None)
    except CoolingPlantUnreadable:
        raise  # refused by name, as current_manifest does
    except (TypeError, ValueError):
        return WINDOWS_STALE, []
    got = H.load_windows(project_dir, digest)
    if got is None:
        return WINDOWS_STALE, []
    return WINDOWS_CURRENT, got[1]


def _carrier(unit: str, n) -> str | None:
    """The network Load that carries emission unit ``unit``; None when the
    unit has none (``UNIT_LOADS``) or the network does not hold it."""
    load = UNIT_LOADS.get(unit)
    return load if n is not None and load in n.loads.index else None


def _stored(n, load: str, attr: str) -> str | None:
    """A Load's stored text attribute; None when absent or blank (NaN too)."""
    if attr not in n.loads.columns:
        return None
    v = n.loads.at[load, attr]
    if v is None or v != v or not str(v).strip():
        return None
    return str(v).strip()


def network_emissions(emissions, n) -> tuple[list[dict], dict[str, str]]:
    """The emission set with each unit's spectrum and topology as the network
    Load that carries it (``UNIT_LOADS``) states them: a stated spectrum
    replaces the demo shape, a stated ``harmonic_source`` the assumed
    topology, and the row's source names the Load. A stated value the harmonic
    screen cannot read takes the unit's emission input away (the check then
    judges it unknown, never on the demo shape) and is returned as
    ``{unit: why}`` for its data gap. Blank attributes leave the row as is."""
    try:
        from gridspine.schema.contracts import ContractError
        from gridspine.static import harmonics as hm
    except ImportError as exc:  # packaging test: gridspine is optional at runtime
        raise pq_check.PqCheckError(
            "the power-quality screens need gridspine, which this build does not have"
        ) from exc

    out, unreadable = [], {}
    for e in emissions:
        load = _carrier(e["unit"], n)
        spectrum = _stored(n, load, "harmonic_spectrum") if load else None
        topology = _stored(n, load, "harmonic_source") if load else None
        if spectrum is None and topology is None:
            out.append(e)
            continue
        try:
            hm.unit_spectrum(topology, spectrum)
        except ContractError:
            # Fixed words, never the parser's text (it echoes the stored value).
            unreadable[e["unit"]] = (
                f"The spectrum or topology stored on network Load {load} cannot be "
                "read. The unit is not judged until it is corrected."
            )
            out.append(
                dict(
                    e,
                    harmonic_source="",
                    harmonic_spectrum=None,
                    source=f"unreadable input on network Load {load} · {e['source']}",
                )
            )
            continue
        stated = [f"harmonic source {topology}"] if topology is not None else []
        if spectrum is not None:
            stated.append("harmonic spectrum")
        out.append(
            dict(
                e,
                harmonic_source=topology or e["harmonic_source"],
                harmonic_spectrum=spectrum,
                source=f"{' and '.join(stated)} from network Load {load} · {e['source']}",
            )
        )
    return out, unreadable


def _has_data_centre(project_dir, n) -> bool | None:
    """``site_facts.has_data_centre``; not known while the template marker is there and cannot be read, or without
    the network."""
    from services import site_facts, template_marker

    marker = template_marker.read_marker(project_dir)
    if n is None or (marker is None and template_marker.present(project_dir)):
        return None
    return site_facts.has_data_centre(marker, n)


def poc_inputs(project_dir, n) -> dict:
    """The point of connection as ``pq_check.check`` takes it; a value the
    project does not hold is left out, so the check lists it as a gap."""
    from services.adequacy import grid_readiness as G
    from services.adequacy.site_peak import import_links
    from services.project_settings import poc_xr

    poc: dict = {}
    if n is not None:
        poc["sk_mva"] = G.poc_sk_mva(n)
        poc["vn_kv"] = G.poc_vn_kv(n)
        links = import_links(n)
        if links:  # the scorecard's TDD rule (grid_readiness _Inputs.connection_mw)
            poc["i_l_mva"] = sum(float(n.links.at[l, "p_nom"]) for l in links)
            poc["i_l_source"] = IL_IMPORT_PROXY
    poc["xr"] = poc_xr(project_dir)
    return {k: v for k, v in poc.items() if v is not None}


def build(project_dir, n, timezone: str | None) -> dict:
    """The app's view of ``checked``: the live read plus ``record_state``, the
    stored check record against this check's fingerprint (46c)."""
    out, state = checked(project_dir, n, timezone)
    got = pq_record.read(project_dir)
    return live(out, state, pq_record.state(got, out["fingerprint"]))


def checked(project_dir, n, timezone: str | None) -> tuple[dict, str]:
    """``(pq_check.check's answer, windows_state)`` on the project's template
    emission set (each unit as its network Load states it,
    ``network_emissions``), its current 06 windows, its study basis and its
    point of connection. Raises ``NotADataCentre``, ``DataCentreNotKnown``, ``SettingsUnreadable`` or
    ``BasisUnreadable`` when an input the check cannot do without is missing."""
    from services import dc_hires_settings, study_chain
    from services.solver.load_smoothing_view import project_spec

    spec = project_spec(project_dir)
    if spec is None:
        has = _has_data_centre(project_dir, n)
        raise (NotADataCentre if has is False else DataCentreNotKnown)(NO_CHECK[has])
    settings = dc_hires_settings.project_settings(project_dir)
    if settings is None:
        raise SettingsUnreadable("the stored load-profile settings no longer validate")
    load = settings[0]
    view = study_chain.study_basis(project_dir)
    if view["basis"] is None:
        raise BasisUnreadable(view["problem"] or "the study basis cannot be read")
    state, windows = _windows(project_dir, spec, load, timezone)
    emissions, unreadable = network_emissions(
        pq_check.template_emission_set(spec, load.aux_share, timezone=timezone), n
    )
    out = pq_check.check(
        emissions,
        windows,
        view["basis"],
        poc_inputs(project_dir, n),
        tan_phi_swing=spec.ai_workload.tan_phi_swing if spec.ai_workload else 0.0,
    )
    out["data_gaps"] = [_spectrum_gap(g, unreadable, n) for g in out["data_gaps"]]
    return out, state


def _spectrum_gap(gap: dict, unreadable: dict, n) -> dict:
    """A unit's spectrum gap: ``unreadable`` with its fixed reason when the
    stored value cannot be read, and ``fix``, the Load field that supplies it,
    when the network holds the Load (the Assets field is the one entry point,
    UX (53) 46c). Other gaps are returned as they are."""
    if not gap["key"].startswith("pq:spectrum:"):
        return gap
    unit = gap["key"].rsplit(":", 1)[-1]
    if unit in unreadable:
        gap = dict(gap, why=unreadable[unit], unreadable=True)
    load = _carrier(unit, n)
    if load is None:
        return gap
    return dict(
        gap,
        fix={
            "section": "loads",
            "panel": None,
            "component": "Load",
            "entity": load,
            "field": "harmonic_spectrum",
        },
    )


def _plain_gap(gap: dict, names: dict) -> dict:
    """A gap keyed to an emission unit (``pq:spectrum:<unit>``) names the unit
    by its label, never its id, which stays in ``key``."""
    unit = gap["key"].rsplit(":", 1)[-1]
    if unit not in names or unit not in gap["label"]:
        return gap
    return dict(gap, label=gap["label"].replace(unit, _mid_sentence(names[unit])))


def _mid_sentence(label: str) -> str:
    """A stage label as it reads inside a sentence: lower case first, unless
    it opens with an acronym ("UPS rectifiers")."""
    if len(label) > 1 and label[1].isupper():
        return label
    return label[:1].lower() + label[1:]


def live(out: dict, windows_state: str, record_state: str = pq_record.NONE) -> dict:
    """``pq_check.check``'s answer as the app reads it: no ``criteria_judged``
    (they are pinned only in the check record), the ``windows_state``, the
    ``record_state`` and ``recorded`` (true only while the record is current),
    and ``indicative`` with the count of units on a demo spectrum."""
    out = {k: v for k, v in out.items() if k != "criteria_judged"}
    i_l_source = (out.get("poc") or {}).get("i_l_source")
    if i_l_source:  # each limit on I_L names where I_L came from (GK A P1)
        out["rows"] = [
            dict(r, source=f"{r['source']} · {i_l_source}")
            if str(r.get("unit", "")).endswith("of I_L")
            else r
            for r in out["rows"]
        ]
    names = {e["unit"]: e.get("label") or e["unit"] for e in out["emissions"]}
    out["data_gaps"] = [_plain_gap(g, names) for g in out["data_gaps"]]
    demo = sum(
        1
        for e in out["emissions"]
        if str(e.get("spectrum_source") or "").startswith("demo")
    )
    out.update(
        recorded=record_state == pq_record.CURRENT,
        record_state=record_state,
        windows_state=windows_state,
        indicative=demo > 0,
        demo_units=demo,
    )
    return out
