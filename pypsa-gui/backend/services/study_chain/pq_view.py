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
  (``project_settings.poc_xr``) and I_L as the scorecard's TDD row takes it
  (the connection's rated import, with the same source words).

Pure and read-only: nothing is written, and the network is only read.
"""

from __future__ import annotations

import pathlib

from services.study_chain import pq_check

#: ``windows_state`` values: the 06 windows are current, were made from other
#: inputs (or cannot be read back), or were never generated.
WINDOWS_CURRENT, WINDOWS_STALE, WINDOWS_NONE = "current", "stale", "none"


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
        poc["sk_mva"] = G._poc_sk_mva(n)
        poc["vn_kv"] = G._poc_vn_kv(n)
        links = import_links(n)
        if links:
            poc["i_l_mva"] = sum(float(n.links.at[l, "p_nom"]) for l in links)
            poc["i_l_source"] = G._TDD_IL_IMPORT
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
    out["windows_state"] = state
    return out
