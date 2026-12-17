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
verdict is a live read until the stage is recorded (issue 46c): it is never a
judged criterion, so the response drops ``criteria_judged`` and says
``recorded: false``. ``indicative`` and ``demo_units`` say when the verdict
rests on the harmonic screen's demo spectra.
"""

from __future__ import annotations

import pathlib

from services.study_chain import pq_check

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
    }
)


class NotADataCentre(ValueError):
    """The project has no DC load spec, so it has no DC emission set."""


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
    """``pq_check.check`` on the project's template emission set, its current
    06 windows, its study basis and its point of connection, plus
    ``windows_state``. Raises ``NotADataCentre``, ``SettingsUnreadable`` or
    ``BasisUnreadable`` when an input the check cannot do without is missing."""
    from services import dc_hires_settings, study_chain
    from services.solver.load_smoothing_view import project_spec

    spec = project_spec(project_dir)
    if spec is None:
        raise NotADataCentre("the project has no data-centre load")
    settings = dc_hires_settings.project_settings(project_dir)
    if settings is None:
        raise SettingsUnreadable("the stored load-profile settings no longer validate")
    load = settings[0]
    view = study_chain.study_basis(project_dir)
    if view["basis"] is None:
        raise BasisUnreadable(view["problem"] or "the study basis cannot be read")
    state, windows = _windows(project_dir, spec, load, timezone)
    emissions = pq_check.template_emission_set(spec, load.aux_share, timezone=timezone)
    out = pq_check.check(
        emissions,
        windows,
        view["basis"],
        poc_inputs(project_dir, n),
        tan_phi_swing=spec.ai_workload.tan_phi_swing if spec.ai_workload else 0.0,
    )
    return live(out, state)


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


def live(out: dict, windows_state: str) -> dict:
    """``pq_check.check``'s answer as a live read: no ``criteria_judged``
    (nothing is recorded), ``recorded: false``, the ``windows_state``, and
    ``indicative`` with the count of units on a demo spectrum."""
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
        recorded=False,
        windows_state=windows_state,
        indicative=demo > 0,
        demo_units=demo,
    )
    return out
