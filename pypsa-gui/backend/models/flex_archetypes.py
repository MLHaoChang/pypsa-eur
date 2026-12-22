"""
Edge Investment Case — flexibility archetype specs (Phase 0, WP0.1).

Design: docs/superpowers/specs/2026-09-26-edge-investment-case-design.md §8
Plan:   docs/superpowers/plans/2026-09-26-edge-investment-case-p0-p1.md WP0.1

Specs only — the builders that emit PyPSA components land in P5. Nothing
here imports ``services``.
"""
from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import (BaseModel, ConfigDict, Field, PrivateAttr, field_validator, model_serializer,
                      model_validator)

from models.commercial import TimeSeriesRef
from models.dc_compute_spec import ComputeSpec, WorkloadMixSpec
from models.design_intent import DesignIntentSpec
from models.dc_layout_spec import DcLayoutSpec

RedundancyTier = Literal["N", "N+1", "2N"]
UtilisationKind = Literal["ai_training", "inference", "mixed", "flat"]


def _no_bool_numbers(cls, value):
    """A JSON true/false is never a number here (DC 13, GK A C13-1)."""
    if isinstance(value, bool):
        raise ValueError("must be a number, not true/false")
    return value


class CoolingPlantSpec(BaseModel):
    """The data-centre cooling plant (DC 13): chillers whose COP falls with the
    heat-rejection temperature, free cooling below a threshold, optional
    chilled-water storage and the cooling type (dry coolers, or evaporative
    with water use). Every default is assumed (generic engineering orders of
    magnitude, ``services.dc_cooling_plant.SOURCES``). On a phase, only the
    fields stated override the spec-level block."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["dry", "evaporative"] = "dry"
    #: Chiller plant capacity (MW thermal); None = sized to the phase's peak IT heat × 1.1.
    chiller_mw_th: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    #: COP at and below ``cop_design_temp_c`` (the heat-rejection temperature: ambient
    #: for dry, ambient less the wet-bulb depression for evaporative), falling
    #: ``cop_slope_per_k`` per K above it, never under ``cop_min``.
    cop_design: float = Field(default=5.0, gt=0, allow_inf_nan=False)
    cop_design_temp_c: float = Field(default=25.0, allow_inf_nan=False)
    cop_slope_per_k: float = Field(default=0.12, ge=0, allow_inf_nan=False)
    cop_min: float = Field(default=2.0, gt=0, allow_inf_nan=False)
    #: Free cooling runs when the heat-rejection temperature is at or below this.
    free_cooling_below_c: float = Field(default=12.0, allow_inf_nan=False)
    free_cooling_fan_mw_e_per_mw_th: float = Field(default=0.04, gt=0, allow_inf_nan=False)
    #: Chilled-water storage (MWh thermal); 0 = none.
    storage_mwh_th: float = Field(default=0.0, ge=0, allow_inf_nan=False)
    #: Share of the stored cold lost per hour.
    storage_loss_per_h: float = Field(default=0.005, ge=0, lt=1, allow_inf_nan=False)
    #: Evaporative only: litres of water per MWh of heat rejected.
    water_l_per_mwh_th: float = Field(default=1800.0, ge=0, allow_inf_nan=False)
    #: Evaporative only: how far the wet bulb sits below the dry-bulb ambient.
    wet_bulb_depression_k: float = Field(default=8.0, ge=0, allow_inf_nan=False)
    #: Evaporative only: the water price (€ per m³).
    water_price_eur_per_m3: float = Field(default=2.0, ge=0, allow_inf_nan=False)

    _numbers = field_validator(
        "chiller_mw_th", "cop_design", "cop_design_temp_c", "cop_slope_per_k", "cop_min",
        "free_cooling_below_c", "free_cooling_fan_mw_e_per_mw_th", "storage_mwh_th",
        "storage_loss_per_h", "water_l_per_mwh_th", "wet_bulb_depression_k",
        "water_price_eur_per_m3", mode="before")(_no_bool_numbers)

    @model_serializer(mode="wrap")
    def _stated_only(self, handler):
        """Only the fields stated dump, so a stored spec reloads with the same
        defaults still assumed (the ledger names each field's source)."""
        data = handler(self)
        if isinstance(data, dict):
            return {k: v for k, v in data.items() if k in self.model_fields_set}
        return data


class RackBreakdownSpec(BaseModel):
    """DC 05b: an optional hall / PDU / rack breakdown of one phase's IT load, reported
    beside the typed IT MW (``services.dc_rack_breakdown``); no bus, never read by a solve.
    ``kw_per_rack`` falls back to the phase's ``rack_kw`` when unset."""

    halls: int = Field(gt=0, le=1000)
    pdus_per_hall: int = Field(gt=0, le=1000)
    racks_per_pdu: int = Field(gt=0, le=1000)
    kw_per_rack: float | None = Field(default=None, gt=0, allow_inf_nan=False)

    _numbers = field_validator("kw_per_rack", mode="before")(_no_bool_numbers)


class DcPhase(BaseModel):
    """One COD phase. ``it_mw`` is the IT load in service from ``cod`` on
    (cumulative, not the increment), as the staged template counts it."""

    cod: date
    it_mw: float = Field(gt=0)
    #: Rack power density of this phase (kW per rack), so a later phase can
    #: carry denser racks. Carried into the dynamic envelope; not in the LP.
    rack_kw: float | None = Field(default=None, gt=0)
    #: DC 13: this phase's cooling-plant fields over the spec-level ``cooling``
    #: (only the fields stated). Omitted from the dump when unset.
    cooling: CoolingPlantSpec | None = None

    @model_serializer(mode="wrap")
    def _omit_unset_cooling(self, handler):
        """A phase without a cooling override dumps as it did before DC 13."""
        data = handler(self)
        if isinstance(data, dict) and data.get("cooling") is None:
            data.pop("cooling", None)
        return data


class GensetSpec(BaseModel):
    """The backup genset's fuel and run limits. Its size comes from the template and
    sizing, its fuel price from the backup block (DC 05e removed ``power_mw`` and
    ``fuel_price_ref``, which no solve read; a stored spec carrying them still loads)."""

    fuel: Literal["diesel", "gas", "hvo", "hydrogen"] = "diesel"
    run_hours_cap_per_year: float | None = Field(default=None, ge=0)
    heat_rate_mwh_fuel_per_mwh_el: float = Field(default=2.8, gt=0)


class AiWorkloadSpec(BaseModel):
    """A synchronised AI-training workload, as parameters (DC grid readiness
    01). Shares are of the phase's IT MW. Nothing here is simulated below the
    hour: the hourly profile takes the mean (checkpoint duty, idle hours), the
    sub-hourly terms go to the dynamic envelope only. Every default is
    assumed; `services.dc_load_profile.SOURCES` says where each comes from."""

    full_share: float = Field(default=0.95, gt=0, le=1)
    idle_share: float = Field(default=0.30, ge=0, le=1)
    #: Idle-to-full (and full-to-idle) ramp time of a job-synchronised step.
    ramp_s: float = Field(default=1.0, gt=0)
    checkpoint_interval_s: float = Field(default=1800.0, gt=0)
    #: Each checkpoint drops the load to ``idle_share`` for this long.
    checkpoint_duration_s: float = Field(default=60.0, ge=0)
    #: Peak (not peak-to-peak) amplitude of the training-step oscillation.
    oscillation_amplitude_share: float = Field(default=0.10, ge=0, le=1)
    oscillation_period_s: float = Field(default=2.0, gt=0)
    #: Reactive swing of the load as tan φ of its real swing (S + A); assumed until vendor data.
    tan_phi_swing: float = Field(default=0.1, ge=0)
    #: Whole hours per day at ``idle_share`` (job restarts, maintenance),
    #: from ``idle_start_hour`` on the site clock.
    idle_hours_per_day: int = Field(default=1, ge=0, le=24)
    idle_start_hour: int = Field(default=3, ge=0, le=23)

    @model_validator(mode="after")
    def _steps(self) -> AiWorkloadSpec:
        if self.idle_share > self.full_share:
            raise ValueError("idle_share must be ≤ full_share")
        if self.checkpoint_duration_s > self.checkpoint_interval_s:
            raise ValueError("checkpoint_duration_s must be ≤ checkpoint_interval_s")
        if self.oscillation_amplitude_share > self.full_share:
            raise ValueError("oscillation_amplitude_share must be ≤ full_share")
        return self


BackupMode = Literal["genset", "bess", "hybrid"]
#: The power architecture from the MV bus to the rack (DC grid readiness 05):
#: LV double-conversion UPS, MV UPS, 800 VDC from a central rectifier, or a
#: solid-state transformer to 800 VDC (``services.dc_architecture``).
DcArchitecture = Literal["ac", "mv_ups", "dc_800v", "sst"]


def _assumed_backup_bess() -> BessSpec:
    """The backup BESS's assumed defaults (DC 03): Li-ion RTE and DoD, 2 %/yr
    calendar fade, 0.005 %/full cycle, restored to nameplate every year."""
    return BessSpec(power_mw=1.0, energy_mwh=1.0, round_trip_efficiency=0.88,
                    depth_of_discharge=0.9, calendar_fade_per_year=0.02,
                    cycle_fade_per_full_cycle=0.00005,
                    augmentation_policy="restore_to_nameplate")


class BackupSpec(BaseModel):
    """How the critical load is backed on loss of grid (DC grid readiness 03).

    ``genset`` keeps the template's genset fleet (today's model, bit for bit);
    ``bess`` replaces it with battery strings sized for ``ride_through_s``
    plus ``autonomy_h`` of the critical load; ``hybrid`` keeps the gensets
    and sizes the strings on the critical load the firm gensets leave
    uncovered. The strings honour ``DataCentreLoadSpec.redundancy``. The
    ``bess`` spec's ``power_mw``/``energy_mwh`` are placeholders: sizing
    sets them; its efficiency, DoD, fade and augmentation are read. Every
    default is assumed (``services.adequacy.dc_backup.SOURCES``)."""

    mode: BackupMode = "genset"
    autonomy_h: float = Field(default=4.0, gt=0, le=72)
    ride_through_s: float = Field(default=600.0, ge=0)
    string_mw: float = Field(default=5.0, gt=0)
    #: Full-depth test discharges a year, the cycle fade's clock.
    test_cycles_per_year: float = Field(default=12.0, ge=0)
    bess: BessSpec = Field(default_factory=lambda: _assumed_backup_bess())
    #: Genset leg of the cost delta: run hours a year (testing) when the
    #: genset spec gives no cap, and the fuel price per MWh of fuel.
    genset_run_hours_per_year: float = Field(default=50.0, ge=0, le=8760)
    fuel_price_per_mwh_fuel: float = Field(default=45.0, ge=0)
    #: Hours of ``string_mw`` each string carries on top of its backup
    #: energy, for reserve products to commit (DC grid readiness 06). 0
    #: sizes the backup alone; the backup energy stays the floor either way.
    reserve_headroom_h: float = Field(default=0.0, ge=0, le=24, allow_inf_nan=False)

    @model_serializer(mode="wrap")
    def _omit_no_headroom(self, handler):
        """A spec without headroom dumps as it did before the field existed,
        so stored specs, sidecars and hashes stay byte-equal (GK A R4)."""
        data = handler(self)
        if isinstance(data, dict) and not self.reserve_headroom_h:
            data.pop("reserve_headroom_h", None)
        return data

    @model_validator(mode="after")
    def _fade_given(self) -> BackupSpec:
        """A ``bess`` the spec gives must give both fades: BessSpec's own
        default (0) would read as no fade (GK B K5). Without a ``bess`` the
        labelled assumed defaults apply."""
        if "bess" in self.model_fields_set:
            missing = [k for k in ("calendar_fade_per_year", "cycle_fade_per_full_cycle")
                       if k not in self.bess.model_fields_set]
            if missing:
                raise ValueError(f"backup.bess: give {' and '.join(missing)} (a missing fade "
                                 "is not read as 0; omit bess for the assumed defaults)")
        return self


class DataCentreLoadSpec(BaseModel):
    phases: list[DcPhase] = Field(min_length=1)
    utilisation: UtilisationKind = "mixed"
    #: PUE at or below ``pue_design_temp_c``; above it the facility load
    #: rises by ``pue_temperature_slope_per_k`` per kelvin. Not an annual mean.
    pue_at_design: float = Field(ge=1.0)
    pue_temperature_slope_per_k: float = Field(default=0.0, ge=0)
    pue_design_temp_c: float = 20.0
    #: The ambient the PUE slope reads, keyed to the snapshot dates: annual
    #: mean, a seasonal cosine peaking on day 200 and a diurnal cosine
    #: peaking at 15:00 site clock (assumed temperate site).
    ambient_annual_mean_c: float = 10.0
    ambient_seasonal_amplitude_k: float = Field(default=9.0, ge=0)
    ambient_diurnal_amplitude_k: float = Field(default=5.0, ge=0)
    #: Day of year the seasonal cosine peaks: 200 north of the equator, 17 south.
    ambient_peak_day: int = Field(default=200, ge=1, le=366)
    #: The site latitude the ambient preset was chosen from (None: no location).
    site_latitude: float | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    #: Where the ambient fields not entered came from: the assumed temperate
    #: curve, or a climate-zone preset chosen from ``site_latitude``; "entered"
    #: when all three were. ``ambient_entered`` names the ones the body stated.
    #: Fixed at create: a later change of the site location re-derives them only
    #: on request (the card offers it; `site_latitude` patch, 04b), not on its own
    ambient_source: Literal["default", "site_location", "entered"] = "default"
    ambient_entered: list[Literal["ambient_annual_mean_c", "ambient_seasonal_amplitude_k",
                                  "ambient_diurnal_amplitude_k"]] = Field(default_factory=list)
    #: The AI-training workload model; None keeps the spec's load as given.
    ai_workload: AiWorkloadSpec | None = None
    ups_distribution_loss_share: float = Field(default=0.03, ge=0, le=0.2)
    redundancy: RedundancyTier
    #: Share of the facility load on the critical bus; None = the bus carries the
    #: IT load with its UPS and distribution losses, hour by hour (E6-04).
    critical_share: float | None = Field(default=None, ge=0, le=1)
    curtailable_share: float = Field(ge=0, le=1)
    curtail_max_duration_h: float | None = Field(default=None, gt=0)
    #: DC-07 S2: what curtailing the curtailable share costs (EUR/MWh). None
    #: (the default) keeps curtailment off; 0 only when given.
    curtailment_price_eur_per_mwh: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    #: At most one genset (DC 05e); the backup proof reads it.
    gensets: list[GensetSpec] = Field(default_factory=list, max_length=1)
    #: Gensets after the first in a stored (legacy) spec, dropped on load so the first
    #: loads; the ledger names the count. Never dumped, never hashed, never written.
    legacy_gensets_dropped: int = Field(default=0, ge=0, exclude=True)
    #: Accepted and stored, read by no solve (nothing models waste heat export):
    #: the ledger says so when it is true. Kept so a stored spec dumps and hashes as before.
    waste_heat_export: bool = False
    #: DC 05: shape parameters of the inference, mixed and flat kinds; None = the
    #: assumed defaults. Omitted from the dump when unset (byte-equal stored specs).
    workload_mix: WorkloadMixSpec | None = None
    #: DC 05: the optional compute block; reported next to the typed IT MW, never
    #: read by the LP (typed IT MW wins).
    compute: ComputeSpec | None = None
    #: DC 05b: per phase (parallel to ``phases``) an optional hall / PDU / rack breakdown, None
    #: for a phase without one; reported beside the typed IT MW, never read by the LP. Omitted
    #: from the dump when unset (byte-equal stored specs).
    racks: list[RackBreakdownSpec | None] | None = None
    #: Asset-sizing design intent A-E (AS-01); None = a backup_mode-only project.
    design_intent: DesignIntentSpec | None = None
    #: Backup on loss of grid (DC 03); the default keeps the genset fleet.
    backup: BackupSpec = Field(default_factory=BackupSpec)
    #: Power architecture (DC 05). ``pue_at_design`` is the PUE of this
    #: architecture; the default "ac" is assumed when unset and moves nothing.
    architecture: DcArchitecture = "ac"
    #: DC 27: the project's start, the time-to-power months' origin; None = not stated.
    project_start: date | None = None
    #: DC 27: the grid connection's energisation date; when set it is first power.
    #: Neither date is read by a solve.
    connection_date: date | None = None
    #: DC study chain 02: offer the committable CCGT candidate to the expansion. True offers it;
    #: None (the template default) and False leave it out.
    ccgt_candidate: bool | None = None
    #: DC study chain 42: offer the committable simple-cycle gas turbine candidate, as ``ccgt_candidate``.
    scgt_candidate: bool | None = None
    #: DC study chain 03: offer an extendable fuel cell, ``"sofc"`` (solid oxide on natural gas) or ``"pem"``
    #: (PEM on hydrogen); None (the template default) leaves it out.
    fuel_cell_candidate: Literal["sofc", "pem"] | None = None
    #: DC 14: the campus as deployment units on MV radial feeders. Read by the
    #: campus electrical net only, never by the LP; None (the default) keeps the
    #: lumped campus. Omitted from the dump when unset (byte-equal stored specs).
    layout: DcLayoutSpec | None = None
    #: DC 13: the cooling plant. None (the default) keeps cooling as the PUE share
    #: on ``cooling``; set, the cooling load comes from IT heat ÷ COP(T) and PUE
    #: becomes an output. Omitted from the dump when unset (byte-equal stored specs).
    cooling: CoolingPlantSpec | None = None
    #: The layout resolved against the template's series by
    #: ``eh_templates.dc_load_spec`` (``services.dc_layout.Resolved``); never dumped.
    _layout_resolved: object = PrivateAttr(default=None)

    def it_share_at_design(self) -> float:
        """The IT load with its UPS and distribution losses as a share of the
        facility load at the design PUE, the lowest PUE, where it is highest."""
        return (1.0 + self.ups_distribution_loss_share) / self.pue_at_design

    @model_serializer(mode="wrap")
    def _omit_unstated_dates(self, handler):
        """A spec without the DC 27 dates (or the chain 02 CCGT, chain 42 SCGT and chain 03 fuel-cell toggles) dumps as it did before
        they existed, so stored specs, sidecars and hashes stay byte-equal (GK A G8)."""
        data = handler(self)
        if isinstance(data, dict):
            for key in ("project_start", "connection_date", "workload_mix", "compute", "racks", "ccgt_candidate",
                        "scgt_candidate", "fuel_cell_candidate", "layout", "cooling"):
                if data.get(key) is None:
                    data.pop(key, None)
            if "gensets" in data:
                # ``workload_shift_window_h`` (removed, DC 05e) was dumped as null, before gensets:
                # a spec stored without it keeps dumping and hashing byte-for-byte as before.
                data = {k2: v for k, val in data.items()
                        for k2, v in ((("workload_shift_window_h", None),) if k == "gensets" else ())
                        + ((k, val),)}
        return data

    @model_validator(mode="before")
    @classmethod
    def _drop_legacy_gensets(cls, data):
        """A stored spec with several gensets loads with the first (what the backup proof
        always read); the count dropped is kept for the ledger. The create path refuses
        the extra gensets and the removed keys by name (``dc_load_spec``)."""
        if isinstance(data, dict) and isinstance(data.get("gensets"), list) and len(data["gensets"]) > 1:
            data = {**data, "gensets": data["gensets"][:1],
                    "legacy_gensets_dropped": len(data["gensets"]) - 1}
        return data

    @model_validator(mode="after")
    def _shares(self) -> DataCentreLoadSpec:
        critical = (min(1.0, self.it_share_at_design())
                    if self.critical_share is None else self.critical_share)
        if critical + self.curtailable_share > 1.0 + 1e-9 and self.critical_share is None:
            raise ValueError(
                f"the IT load with its losses takes {critical:.1%} of the facility load at a PUE of "
                f"{self.pue_at_design:g}, so curtailable_share can be at most {1.0 - critical:.1%}, "
                f"got {self.curtailable_share:.1%}")
        if critical + self.curtailable_share > 1.0 + 1e-9:
            raise ValueError("critical_share + curtailable_share must be ≤ 1")
        cods = [p.cod for p in self.phases]
        if cods != sorted(cods):
            raise ValueError("phases must be ordered by cod")
        if self.cooling is None and any(p.cooling is not None for p in self.phases):
            raise ValueError("phases[].cooling overrides the spec-level cooling block; "
                             "set cooling first")
        if self.racks is not None and len(self.racks) != len(self.phases):
            raise ValueError("racks needs one entry per phase "
                             f"({len(self.phases)}), got {len(self.racks)}; use null for a phase without one")
        if self.compute and len(self.compute.accelerator_counts) != len(self.phases):
            raise ValueError("compute.accelerator_counts needs one count per phase "
                             f"({len(self.phases)}), got {len(self.compute.accelerator_counts)}")
        return self


class BessSpec(BaseModel):
    power_mw: float = Field(gt=0)
    energy_mwh: float = Field(gt=0)
    round_trip_efficiency: float = Field(gt=0, le=1)
    depth_of_discharge: float = Field(default=0.9, gt=0, le=1)
    cycles_per_year_cap: float | None = Field(default=None, gt=0)
    throughput_mwh_cap: float | None = Field(default=None, gt=0)
    calendar_fade_per_year: float = Field(default=0.0, ge=0, le=1)
    cycle_fade_per_full_cycle: float = Field(default=0.0, ge=0, le=1)
    augmentation_policy: Literal["none", "restore_to_nameplate", "fixed_years"] = "none"
    augmentation_years: list[int] = Field(default_factory=list)
    warranty_years: int | None = Field(default=None, ge=0)
    coupling: Literal["ac", "dc"] = "ac"


class EvFleetSpec(BaseModel):
    fleet_size: int = Field(ge=1)
    charger_mw: float = Field(gt=0)
    daily_energy_mwh: float = Field(gt=0)
    arrival_hour: int = Field(ge=0, le=23)
    departure_hour: int = Field(ge=0, le=23)
    smart_charging: bool = True
    v2x: bool = False
    public_utilisation_ref: TimeSeriesRef | None = None

    @model_validator(mode="after")
    def _window_not_empty(self) -> EvFleetSpec:
        if self.arrival_hour == self.departure_hour:
            raise ValueError("arrival_hour and departure_hour must differ")
        return self


class ThermalFlexSpec(BaseModel):
    heat_demand_mw_peak: float = Field(gt=0)
    heat_demand_ref: TimeSeriesRef | None = None
    heat_pump_cop_design: float | None = Field(default=None, gt=1)
    thermal_store_mwh: float | None = Field(default=None, ge=0)
    e_boiler_mw: float | None = Field(default=None, ge=0)
    gas_backup_mw: float | None = Field(default=None, ge=0)
    interruptible_mw: float | None = Field(default=None, ge=0)
    interruptible_notice_h: float | None = Field(default=None, ge=0)
    interruptible_max_duration_h: float | None = Field(default=None, gt=0)
