"""
The AI-training load profile and its dynamic envelope (DC grid readiness 01).

Two outputs from one `DataCentreLoadSpec` with an `AiWorkloadSpec`:

* ``hourly_profile``: the facility load per snapshot for PyPSA,
  IT MW × u(t) × PUE(T(t)). u(t) is the hourly mean utilisation (the full
  step less the checkpoint dips' duty, the idle hours at the idle share); the
  oscillation has zero mean and stays out. PUE(T) = ``pue_at_design`` +
  slope × max(0, T − ``pue_design_temp_c``); UPS and distribution losses are
  inside PUE. The ambient T is keyed to the snapshot dates.
* ``dynamic_envelope``: per phase, the sub-hourly behaviour the LP never sees
  (max ΔP/Δt, swing, checkpoint dip, oscillation band). Every value is
  IT-side at the POC, before any UPS/BESS smoothing (grid readiness 03 and 04
  apply that), without the cooling overhead. Grid readiness 02 and gridspine
  read it back with ``read_envelope``.

Time basis (the profile_gen rule, `profile_gen.apply.resolve_time_basis`):
with ``commercial.timezone`` set the naive snapshots are UTC and are shifted
to that zone's wall clock before the diurnal terms map; otherwise they are the
site clock, recorded as assumed.

Every default is assumed; ``SOURCES`` says where its order of magnitude comes
from. Nothing here is a measured or vendor figure.
"""
from __future__ import annotations


import numpy as np
import pandas as pd

from models.dc_compute_spec import WorkloadMixSpec
from models.flex_archetypes import AiWorkloadSpec, DataCentreLoadSpec, DcPhase
from services import dc_layout, dc_rack_breakdown
from services.dc_workload_shapes import shape_utilisation

#: The key in a project's ``eh_template.json`` that carries the spec, the
#: envelope and their ledger.
META_KEY = "dc_load"
ENVELOPE_SCHEMA = 1

_LLAMA3 = ("Meta, 'The Llama 3 Herd of Models' (2024), §3.3.4: synchronised "
           "power swings of tens of MW across a training cluster")
_STABILISATION = ("Choukse et al., 'Power Stabilization for AI Training Datacenters', "
                  "arXiv:2508.14318 (2025): job-synchronised swings, checkpoint dips, "
                  "oscillation in the sub-hertz to hertz range")
_NERC = ("NERC, 'Characteristics and Risks of Emerging Large Loads' white paper "
         "(2025): large-load ramps and oscillations as a grid-reliability concern")

#: Where each assumed default's order of magnitude comes from.
SOURCES: dict[str, str] = {
    "full_share": f"assumed; {_STABILISATION}",
    "idle_share": f"assumed; {_STABILISATION}",
    "ramp_s": f"assumed; {_LLAMA3}",
    "checkpoint_interval_s": f"assumed; {_LLAMA3}",
    "checkpoint_duration_s": f"assumed; {_LLAMA3}",
    "oscillation_amplitude_share": f"assumed; {_STABILISATION}",
    "oscillation_period_s": f"assumed; {_STABILISATION}; {_NERC}",
    "tan_phi_swing": ("assumed; reactive swing of the load as tan φ of its real swing, to be replaced "
                      "by vendor data (IEC TR 61000-3-7 treats flicker through ΔP and ΔQ)"),
    "workload_mix": ("assumed; illustrative diurnal request load of an inference service "
                     "(trough overnight, peak in the evening), a training share for mixed "
                     "campuses (its training part keeps the training idle window; inference and flat "
                     "have none) and a constant share for flat; no measured fleet data"),
    "compute": ("as entered; IT MW = accelerators × kW per accelerator (host share included) × "
                "utilisation, reported beside the typed IT MW, never read by a solve"),
    "waste_heat_export": "as entered; accepted and stored, read by no solve (waste heat export is not modelled)",
    # Kept verbatim: SOURCES is stored in every marker, so a spec without these keys
    # must write the same bytes as before (DC 05e). No ledger row reads the first three.
    "workload_shift_window_h": "as entered; accepted and stored, moves no load (workload shifting is not modelled)",
    "genset_power_mw": "as entered; accepted and stored, the backup fleet size comes from the template, not this value",
    "genset_fuel_price_ref": "as entered; accepted and stored, fuel is priced by the backup block's fuel_price_per_mwh_fuel",
    "genset_extra": "as entered; only the first genset is read by the backup proof, later ones are accepted and stored",
    "idle_hours_per_day": "assumed; illustrative daily restart/maintenance window",
    "pue": "assumed; PUE at or below the design temperature, slope above it",
    "architecture": ("assumed; conversion-loss chain from the defaults pack's power-architecture "
                     "rows; the PUE stated is this architecture's"),
    "ambient": "assumed; temperate (Central European) site, no weather data",
    "rack_kw": "assumed or as entered; carried into the envelope only",
    "project_start": ("assumed (the staged example's financial close) or as entered; the origin "
                      "of the time-to-power months, read by no solve"),
    "connection_date": ("as entered; first power for the time-to-power months, "
                        "read by no solve"),
    "load_split": ("as entered or assumed (75 % critical); the template has one critical "
                   "and one non-critical DC load"),
}


class DcLoadError(ValueError):
    """A spec the template cannot apply. ``field`` names the input."""

    def __init__(self, message: str, field: str):
        super().__init__(message)
        self.field = field


def _local_index(snapshots: pd.DatetimeIndex, timezone: str | None) -> pd.DatetimeIndex:
    if timezone:
        return snapshots.tz_localize("UTC").tz_convert(timezone).tz_localize(None)
    return snapshots


def time_basis(timezone: str | None) -> str:
    return (f"UTC snapshots, mapped on the {timezone} clock (commercial.timezone)"
            if timezone else "site clock (assumed)")


def ambient_c(spec: DataCentreLoadSpec, snapshots, timezone: str | None = None) -> np.ndarray:
    """The assumed ambient temperature (°C) on each snapshot."""
    t = _local_index(pd.DatetimeIndex(snapshots), timezone)
    hod = t.hour.to_numpy() + t.minute.to_numpy() / 60.0
    doy = t.dayofyear.to_numpy()
    peak_day = getattr(spec, "ambient_peak_day", 200)
    return (spec.ambient_annual_mean_c
            + spec.ambient_seasonal_amplitude_k * np.cos(2 * np.pi * (doy - peak_day) / 365.0)
            + spec.ambient_diurnal_amplitude_k * np.cos(2 * np.pi * (hod - 15.0) / 24.0))


#: Climate-zone presets chosen from |latitude| when no weather data is read
#: (assumed, order of magnitude of zone-typical air temperature): the upper
#: latitude bound, then mean °C, seasonal K, diurnal K.
CLIMATE_ZONES: tuple[tuple[float, str, float, float, float], ...] = (
    (15.0, "tropical", 27.0, 1.5, 5.0),
    (25.0, "hot (arid or subtropical)", 27.0, 10.0, 8.0),
    (35.0, "subtropical", 21.0, 9.0, 6.0),
    (45.0, "warm temperate", 15.0, 9.0, 5.0),
    (60.0, "temperate", 10.0, 9.0, 5.0),
    (90.0, "cold", 3.0, 11.0, 4.0),
)


def climate_preset(latitude: float) -> dict:
    """The ambient fields of the climate zone of ``latitude`` (the southern
    hemisphere's seasonal peak is in January, day 17)."""
    a = abs(float(latitude))
    zone = next(z for z in CLIMATE_ZONES if a <= z[0] or z is CLIMATE_ZONES[-1])
    return {"ambient_annual_mean_c": zone[2], "ambient_seasonal_amplitude_k": zone[3],
            "ambient_diurnal_amplitude_k": zone[4],
            "ambient_peak_day": 17 if latitude < 0 else 200, "zone": zone[1]}


def ambient_basis(spec: DataCentreLoadSpec, snapshots, timezone: str | None = None) -> dict:
    """What the PUE's ambient rests on, for the card: the source, the annual
    mean, the design-day peak (the hottest hour of the snapshots), and the
    resulting peak PUE and peak facility MW of the largest phase. With the
    cooling plant on (DC 13) the peaks are the plant's with no storage
    dispatch (``facility_parts``), never the PUE at design."""
    temp = ambient_c(spec, snapshots, timezone)
    it_mw = max(p.it_mw for p in spec.phases)
    if spec.cooling is None:
        facility = hourly_profile(spec, snapshots, it_mw, timezone)
        peak_pue = float(pue(spec, temp).max())
    else:
        from services.dc_cooling_plant import peak_pue as plant_peak_pue

        it, rest = facility_parts(spec, snapshots, it_mw, timezone)
        facility = it + rest
        peak_pue = plant_peak_pue(it, facility)
    return {"source": spec.ambient_source, "entered": list(spec.ambient_entered),
            "site_latitude": spec.site_latitude,
            "mean_c": spec.ambient_annual_mean_c,
            "design_day_peak_c": float(temp.max()),
            "peak_pue": peak_pue,
            "peak_facility_mw": float(facility.max())}


def pue(spec: DataCentreLoadSpec, temp_c: np.ndarray) -> np.ndarray:
    excess = np.maximum(0.0, np.asarray(temp_c, dtype=float) - spec.pue_design_temp_c)
    return spec.pue_at_design + spec.pue_temperature_slope_per_k * excess


def workload(spec: DataCentreLoadSpec) -> AiWorkloadSpec:
    return spec.ai_workload or AiWorkloadSpec()


def training_utilisation(w: AiWorkloadSpec) -> float:
    """The hourly mean while training: the full step less the checkpoint duty."""
    duty = w.checkpoint_duration_s / w.checkpoint_interval_s
    return w.full_share - (w.full_share - w.idle_share) * duty


def local_hours(snapshots, timezone: str | None = None) -> np.ndarray:
    """The hour of day of each snapshot on the clock the diurnal terms map to."""
    return _local_index(pd.DatetimeIndex(snapshots), timezone).hour.to_numpy()


def training_idle(spec: DataCentreLoadSpec, hod: np.ndarray) -> np.ndarray:
    """Whether the training load sits in its daily idle window at each hour of day."""
    w = workload(spec)
    return ((np.asarray(hod) - w.idle_start_hour) % 24) < w.idle_hours_per_day


def utilisation(spec: DataCentreLoadSpec, snapshots, timezone: str | None = None) -> np.ndarray:
    """u(t), the hourly mean share of IT MW."""
    w = workload(spec)
    hod = local_hours(snapshots, timezone)
    training = np.where(training_idle(spec, hod), w.idle_share, training_utilisation(w))
    return shape_utilisation(spec.utilisation, hod, training=training,
                             mix=spec.workload_mix or WorkloadMixSpec())


def hourly_profile(spec: DataCentreLoadSpec, snapshots, it_mw: float,
                   timezone: str | None = None) -> np.ndarray:
    """The facility load (MW) on each snapshot: IT MW × u(t) × PUE(T(t))."""
    u = utilisation(spec, snapshots, timezone)
    return it_mw * u * pue(spec, ambient_c(spec, snapshots, timezone))


def least_critical_share(spec: DataCentreLoadSpec) -> float:
    """The facility-load share that carries the IT load with its UPS and
    distribution losses at the design PUE, where that share is highest
    (``pue`` never falls below its design value)."""
    return (1.0 + spec.ups_distribution_loss_share) / spec.pue_at_design


def check_critical_load(spec: DataCentreLoadSpec) -> None:
    """Refuse a set-up whose critical bus cannot hold the IT load with its losses
    (E6-04): a PUE below 1 + the losses, or a typed share below
    ``least_critical_share``. The cooling plant reads neither."""
    if spec.cooling is not None:
        return
    least = least_critical_share(spec)
    if least > 1.0 + 1e-9:
        raise DcLoadError(
            f"dc_load.pue_at_design: {spec.pue_at_design:g} is below what the IT load and its "
            f"UPS and distribution losses need (at least "
            f"{1.0 + spec.ups_distribution_loss_share:g}). Raise the PUE.",
            "dc_load.pue_at_design")
    if spec.critical_share is not None and spec.critical_share < least - 1e-9:
        # Rounded up, so the stated minimum itself is accepted.
        percent = np.ceil(least * 1000.0 - 1e-9) / 10.0
        raise DcLoadError(
            f"dc_load.critical_share: {spec.critical_share * 100:g} % of the facility load is less "
            f"than the IT load with its losses at a PUE of {spec.pue_at_design:g} (at least "
            f"{percent:g} %). Raise it, or leave it empty to follow the IT load.",
            "dc_load.critical_share")


def critical_and_rest(spec: DataCentreLoadSpec, snapshots, it_mw: float,
                      timezone: str | None = None) -> tuple[np.ndarray, np.ndarray]:
    """The facility load on the critical bus and the rest, without the cooling
    plant: the typed share of it, or the IT load with its UPS and distribution
    losses. The two add up to ``hourly_profile``."""
    facility = hourly_profile(spec, snapshots, it_mw, timezone=timezone)
    if spec.critical_share is not None:
        return spec.critical_share * facility, (1.0 - spec.critical_share) * facility
    it = it_mw * utilisation(spec, snapshots, timezone)
    critical = (1.0 + spec.ups_distribution_loss_share) * it
    return critical, facility - critical


def hourly_parts(spec: DataCentreLoadSpec, snapshots, it_mw: float,
                 timezone: str | None = None) -> tuple[np.ndarray, np.ndarray]:
    """``hourly_profile`` split in two (DC chain 06): the IT load, IT MW × u(t),
    and the rest of the facility, IT × (PUE(T(t)) − 1): cooling, auxiliaries and
    the losses PUE carries. The overhead is taken as the profile less the IT
    load, so the two parts add back to ``hourly_profile`` itself."""
    it = it_mw * utilisation(spec, snapshots, timezone)
    return it, hourly_profile(spec, snapshots, it_mw, timezone) - it


def facility_parts(spec: DataCentreLoadSpec, snapshots, it_mw: float,
                   timezone: str | None = None, phase: int | None = None
                   ) -> tuple[np.ndarray, np.ndarray]:
    """The facility load in two parts, IT and the rest, for the readers that
    take a peak or an hourly facility figure. Without the cooling plant,
    ``hourly_parts``. With it (DC 13, GK A S2-2), the rest is the UPS and
    distribution losses plus the plant's electricity with no storage dispatch,
    for phase ``phase`` (default: the largest), never the PUE at design or the
    annual PUE; ``dc_cooling_plant.CoolingPlantUnreadable`` when the plant's
    figures cannot be computed."""
    if spec.cooling is None:
        return hourly_parts(spec, snapshots, it_mw, timezone)
    from services import dc_cooling_plant

    index = dc_cooling_plant.largest_phase(spec) if phase is None else phase
    it, facility = dc_cooling_plant.no_storage_parts(spec, index, snapshots, it_mw, timezone)
    return it, facility - it


def _phase_envelope(w: AiWorkloadSpec, phase: DcPhase) -> dict:
    it = phase.it_mw
    swing = it * (w.full_share - w.idle_share)
    amp = it * w.oscillation_amplitude_share
    step_dp_dt = swing / w.ramp_s
    # A sinusoid's steepest slope is 2π·A/T; the max is the steeper of the two.
    osc_dp_dt = 2.0 * np.pi * amp / w.oscillation_period_s
    max_dp_dt = max(step_dp_dt, osc_dp_dt)
    return {
        "cod": phase.cod.isoformat(),
        "it_mw": it,
        "rack_kw": phase.rack_kw,
        "rack_count": (None if phase.rack_kw is None
                       else int(np.ceil(it * 1000.0 / phase.rack_kw))),
        "swing_mw": swing,
        "tan_phi_swing": w.tan_phi_swing,
        "max_dp_dt_mw_per_s": max_dp_dt,
        "max_dp_dt_mw_per_min": max_dp_dt * 60.0,
        "checkpoint": {
            "interval_s": w.checkpoint_interval_s,
            "duration_s": w.checkpoint_duration_s,
            "depth_mw": swing if w.checkpoint_duration_s > 0 else 0.0,
            "dp_dt_mw_per_s": step_dp_dt if w.checkpoint_duration_s > 0 else 0.0,
        },
        "oscillation": {
            "amplitude_mw": amp,
            "peak_to_peak_mw": 2.0 * amp,
            "period_s": w.oscillation_period_s,
            "frequency_hz": 1.0 / w.oscillation_period_s,
            "max_dp_dt_mw_per_s": osc_dp_dt,
        },
    }


def dc_rack_breakdown_by_phase(spec: DataCentreLoadSpec) -> list[dict | None]:
    by = {r["phase"]: r for r in dc_rack_breakdown.breakdown_rows(spec)}
    return [by.get(k + 1) for k in range(len(spec.phases))]


def dynamic_envelope(spec: DataCentreLoadSpec) -> dict:
    """The per-phase dynamic envelope and its maximum over the phases."""
    w = workload(spec)
    phases = [_phase_envelope(w, p) for p in spec.phases]
    for row, b in zip(phases, dc_rack_breakdown_by_phase(spec)):
        if b is not None:
            row["rack_breakdown"] = b
    worst = max(phases, key=lambda p: p["swing_mw"])
    return {
        "schema": ENVELOPE_SCHEMA,
        "basis": ("IT side at the POC, before any UPS/BESS smoothing; cooling "
                  "overhead excluded; not used in the LP"),
        "units": {"swing_mw": "MW", "max_dp_dt_mw_per_s": "MW/s",
                  "max_dp_dt_mw_per_min": "MW/min", "amplitude_mw": "MW (peak)",
                  "peak_to_peak_mw": "MW", "period_s": "s", "frequency_hz": "Hz",
                  "rack_kw": "kW per rack"},
        "source": "assumed",
        "workload_kind": spec.utilisation,
        **({"kind_note": ("the swing, checkpoint and oscillation terms are the AI-training "
                          "step model's, kept as an upper bound; the hourly profile follows "
                          f"the {spec.utilisation} shape")} if spec.utilisation != "ai_training" else {}),
        "phases": phases,
        "peak_note": _peak_note(spec),
        "max": {
            "swing_mw": worst["swing_mw"],
            "max_dp_dt_mw_per_s": max(p["max_dp_dt_mw_per_s"] for p in phases),
            "oscillation_amplitude_mw": max(p["oscillation"]["amplitude_mw"] for p in phases),
            "oscillation_period_s": w.oscillation_period_s,
            "tan_phi_swing": w.tan_phi_swing,
        },
        "sources": SOURCES,
    }


def _peak_note(spec: DataCentreLoadSpec) -> str:
    """The in-hour peak above the hourly mean, worded by the workload kind (as
    ``grid_readiness._in_hour_step`` counts it, DC 05c)."""
    head = "the template's peak check reads the hourly mean; "
    kind = spec.utilisation
    if kind in ("inference", "flat"):
        return head + (f"no in-hour step is modelled above it for the {kind} shape (its hourly "
                       "shape is assumed)")
    if kind == "mixed":
        share = (spec.workload_mix or WorkloadMixSpec()).training_share
        return head + (f"within the hour the training part ({share:g} of the load) sits at the "
                       "full step, a few per cent above it")
    return head + "within the hour the load sits at the full step, a few per cent above it"


def _mix_text(spec: DataCentreLoadSpec) -> str:
    m = spec.workload_mix or WorkloadMixSpec()
    parts = {"inference": f"inference {m.trough_share:g}–{m.peak_share:g} of IT MW, peak at {m.peak_hour:02d}:00",
             "mixed": f"{m.training_share:g} training, the rest inference "
                      f"({m.trough_share:g}–{m.peak_share:g}, peak at {m.peak_hour:02d}:00)",
             "flat": f"flat {m.flat_share:g} of IT MW"}
    return parts[spec.utilisation]


def _compute_text(spec: DataCentreLoadSpec) -> str:
    c = spec.compute
    return (f"{c.kw_per_accelerator:g} kW per accelerator at {c.utilisation:g} utilisation; "
            f"accelerators per phase: {', '.join(f'{n:g}' for n in c.accelerator_counts)}")


def ledger(spec: DataCentreLoadSpec, timezone: str | None,
           layout: dc_layout.Resolved | None = None) -> list[dict]:
    """Ledger rows for every assumed input the profile and envelope read, and
    (DC 14) the layout's when ``spec.layout`` is set, from its resolution
    ``layout``."""
    w = workload(spec)
    plant = spec.cooling is not None
    rows = [
        ("AI workload steps",
         f"full {w.full_share:g}, idle {w.idle_share:g} of IT MW; ramp {w.ramp_s:g} s",
         "full_share"),
        ("checkpoints",
         f"every {w.checkpoint_interval_s:g} s for {w.checkpoint_duration_s:g} s, down to idle",
         "checkpoint_interval_s"),
        ("oscillation",
         f"peak amplitude {w.oscillation_amplitude_share:g} of IT MW at a "
         f"{w.oscillation_period_s:g} s period; envelope only (zero mean)",
         "oscillation_period_s"),
        ("idle hours",
         f"{w.idle_hours_per_day} h/day from {w.idle_start_hour:02d}:00 ({time_basis(timezone)})",
         "idle_hours_per_day"),
        ("PUE",
         f"{spec.pue_at_design:g} at or below {spec.pue_design_temp_c:g} °C, "
         f"+{spec.pue_temperature_slope_per_k:g} per K above; "
         + ("not used for the load: the cooling plant sets the cooling load and PUE is "
            "an output" if plant else "UPS and distribution losses inside PUE"), "pue"),
        *(_architecture_rows(spec) if "architecture" in spec.model_fields_set else [
            ("UPS and distribution losses",
             f"ups_distribution_loss_share {spec.ups_distribution_loss_share:g} "
             + ("is added to it_load and to the heat the cooling plant removes" if plant
                else "is not added: the losses are inside PUE"), "pue")]),
        ("ambient temperature",
         f"{spec.ambient_annual_mean_c:g} °C mean, ±{spec.ambient_seasonal_amplitude_k:g} K "
         f"seasonal (peak day 200), ±{spec.ambient_diurnal_amplitude_k:g} K diurnal (peak "
         f"15:00); keyed to the snapshot dates on the {time_basis(timezone)}", "ambient"),
        ("load split",
         ("it_load (critical it_bus) carries the IT load with its losses, cooling the "
          "cooling plant's electricity; "
          + ("no critical share is read" if spec.critical_share is None
             else f"critical share {spec.critical_share:g} not used")
          if plant else
          f"it_load (critical it_bus) carries the IT load × "
          f"{1.0 + spec.ups_distribution_loss_share:g} (its UPS and distribution losses), "
          f"cooling the rest of the facility load"
          if spec.critical_share is None else
          f"critical share {spec.critical_share:g} of the facility load on it_load (critical "
          f"it_bus), the rest on cooling")
         + f"; curtailable share {spec.curtailable_share:g} recorded, "
         "not modelled (no curtailable load in the template)",
         "load_split_it" if spec.critical_share is None and not plant else "load_split"),
        ("rack density", ", ".join(
            f"{p.cod.year}: {p.rack_kw:g} kW/rack" if p.rack_kw else f"{p.cod.year}: not set"
            for p in spec.phases), "rack_kw"),
        *([("workload shape", _mix_text(spec), "workload_mix")] if spec.utilisation != "ai_training" else []),
        *([("compute block", _compute_text(spec), "compute")] if spec.compute else []),
        *([("hall / PDU / rack breakdown", dc_rack_breakdown.ledger_text(spec), "rack_breakdown")]
          if any(spec.racks or []) else []),
        *([("ignored: waste heat export is not modelled", "not modelled", "waste_heat_export")]
          if spec.waste_heat_export else []),
        *([("ignored: stored gensets after the first are not modelled", f"{spec.legacy_gensets_dropped} more",
             "genset_legacy")] if spec.legacy_gensets_dropped else []),
        *([("project start", spec.project_start.isoformat(), "project_start")]
          if spec.project_start else []),
        *([("grid connection date", spec.connection_date.isoformat(), "connection_date")]
          if spec.connection_date else []),
        *(_layout_rows(spec, layout) if spec.layout is not None else []),
    ]
    # The layout's notes stay out of SOURCES, which the envelope dumps (DC 14:
    # a block without a layout is byte-equal to before).
    notes = {**SOURCES, **_ROW_NOTES}
    if spec.layout is not None:
        notes.update(dc_layout.SOURCES)
    out = [{"item": item, "value": value, "source": "assumed", "note": notes[key]}
           for item, value, key in rows]
    if spec.cooling is not None:
        from services.dc_cooling_plant import ledger_rows

        out += ledger_rows(spec)
    return out


#: Notes of rows that are not in SOURCES (which the envelope dumps, so a block without
#: them stays byte-equal to before): the legacy-genset row of a stored multi-genset spec (DC 05e).
_ROW_NOTES = {
    "load_split_it": ("follows the IT load (no share entered); the template has one critical "
                      "and one non-critical DC load"),
    "rack_breakdown": "as entered; halls × PDUs × racks × kW per rack (the phase's rack_kw when unset), "
    "reported beside the typed IT MW, no bus and never read by a solve (typed IT MW wins)",
    "genset_legacy": "as stored; the spec takes one genset: later ones in a stored spec are dropped "
    "on load, refused on a new write, and read by no solve",
}


def _layout_rows(spec: DataCentreLoadSpec, layout) -> list[tuple[str, str, str]]:
    """The DC 14 layout's rows; a layout is resolved against the template's
    series before its marker is written (``eh_templates.dc_load_spec``)."""
    if layout is None:
        raise ValueError("dc_load.layout: resolve the layout before writing its ledger")
    return dc_layout.ledger_rows(spec.layout, layout, build_out_it_mw(spec))


def build_out_it_mw(spec: DataCentreLoadSpec) -> float:
    """The largest phase's IT MW: the campus layout is sized on it (owner C5)."""
    return max(p.it_mw for p in spec.phases)


def _architecture_rows(spec: DataCentreLoadSpec) -> list[tuple[str, str, str]]:
    """The power architecture's chain lines (DC 05), only when it was set."""
    from services.dc_architecture import ledger_rows

    return ledger_rows(spec)


def _basis_snapshots(spec: DataCentreLoadSpec) -> pd.DatetimeIndex:
    """A whole year of hours from the first phase's year: the ambient cosine's
    design-day peak is found on a full cycle, whatever week the template solves."""
    year = pd.Timestamp(spec.phases[0].cod).year
    return pd.date_range(f"{year}-01-01", f"{year}-12-31 23:00", freq="1h")


def meta_block(spec: DataCentreLoadSpec, timezone: str | None,
               layout: dc_layout.Resolved | None = None) -> dict:
    """What a project's ``eh_template.json`` carries under ``META_KEY``. An
    unset architecture is not stored, so it reloads as "ac", assumed (DC 05).
    With a DC 14 layout, ``layout`` (its resolution) adds the ``layout`` key;
    without one the block is byte-equal to before."""
    dump = spec.model_dump(mode="json")
    if "architecture" not in spec.model_fields_set:
        dump.pop("architecture", None)
    block = {"spec": dump, "time_basis": time_basis(timezone),
             "ambient": ambient_basis(spec, _basis_snapshots(spec), timezone),
             "envelope": dynamic_envelope(spec), "ledger": ledger(spec, timezone, layout)}
    if spec.layout is not None:
        block["layout"] = layout.block()
    return block


AMBIENT_FIELDS = ("ambient_annual_mean_c", "ambient_seasonal_amplitude_k",
                  "ambient_diurnal_amplitude_k")


def read_ambient(project_dir) -> dict | None:
    """The ambient fields of a project's stored data-centre spec (the ones
    `ambient_c` draws), or None (no opt-in, no file)."""
    from services.template_marker import read_marker
    meta = read_marker(project_dir)
    block = meta.get(META_KEY) if isinstance(meta, dict) else None
    spec = block.get("spec") if isinstance(block, dict) else None
    if not isinstance(spec, dict) or not all(k in spec for k in AMBIENT_FIELDS):
        return None
    out = {k: float(spec[k]) for k in AMBIENT_FIELDS}
    if "ambient_peak_day" in spec:
        out["ambient_peak_day"] = int(spec["ambient_peak_day"])
    return out


def read_envelope(project_dir) -> dict | None:
    """A project's stored dynamic envelope, or None (no opt-in, no file)."""
    from services.template_marker import read_marker
    meta = read_marker(project_dir)
    block = meta.get(META_KEY) if isinstance(meta, dict) else None
    return block.get("envelope") if isinstance(block, dict) else None
