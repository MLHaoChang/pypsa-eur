"""DC chain 07: the settings of the load-side BESS smoothing controller.

Every default is generic engineering, "assumed" (SAGC-1); ``services.solver.load_smoothing``
says what each term does. The PoC ramp limit is not a setting: the caller passes the connection's
own limit, and a run without one is refused."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from models.schemas import Finite

_FORBID = ConfigDict(extra="forbid", allow_inf_nan=False)


class SmoothingSettings(BaseModel):
    """The controller: a filter sets the PoC target, SOC recovery pulls the battery back to its
    starting energy, and a ramp limiter applied last holds the PoC ramp."""

    model_config = _FORBID

    #: "lowpass": the PoC follows a first-order low-pass of the load. "band": the battery takes only
    #: the [band_low_hz, band_high_hz] content of the load (second-order Butterworth band-pass).
    filter: Literal["lowpass", "band"] = "lowpass"
    #: Low-pass cut-off (Hz). None: min(f_ramp, f_osc) of the envelope, the control-settings sheet's
    #: `smoothing_filter_fc`, so the two agree.
    cutoff_hz: Finite | None = Field(default=None, gt=0, le=25)
    #: Band filter edges (Hz); used only when ``filter == "band"``.
    band_low_hz: Finite = Field(default=0.01, gt=0, le=25)
    band_high_hz: Finite = Field(default=2.0, gt=0, le=25)
    #: SOC recovery time constant (s): the energy deviation from the start is returned over about this time.
    recovery_s: Finite = Field(default=300.0, gt=0, le=3600)
    #: One-way charge and discharge efficiencies; None takes the load-side unit's, else 0.95 each.
    efficiency_store: Finite | None = Field(default=None, gt=0, le=1)
    efficiency_dispatch: Finite | None = Field(default=None, gt=0, le=1)
    #: The battery's usable SOC window (pu of nameplate MWh) the requirement is sized into. None takes the
    #: load-side unit's, else 0.1-0.9 (assumed). Give both or neither.
    soc_min_pu: Finite | None = Field(default=None, ge=0, lt=1)
    soc_max_pu: Finite | None = Field(default=None, gt=0, le=1)
    #: DC study-chain 08: when the campus's grid study gives torsional bands, a band-stop on each band shapes
    #: the PoC target so the battery takes that content (``load_smoothing``). Without bands it changes nothing.
    torsional_shaping: StrictBool = True

    @model_validator(mode="after")
    def _ordered(self) -> SmoothingSettings:
        if self.band_low_hz >= self.band_high_hz:
            raise ValueError("band_low_hz must be below band_high_hz")
        if (self.soc_min_pu is None) != (self.soc_max_pu is None):
            raise ValueError("give both soc_min_pu and soc_max_pu, or neither")
        if self.soc_min_pu is not None and self.soc_min_pu >= self.soc_max_pu:
            raise ValueError("soc_min_pu must be below soc_max_pu")
        return self
