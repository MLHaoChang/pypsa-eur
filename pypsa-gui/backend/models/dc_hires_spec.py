"""DC chain 06: the settings of the synthetic sub-second DC load.

Owner decision DC-CHAIN-D3: event windows at 100 ms (configurable from 20 ms
to 1 s) around the worst steps, beside the hourly year. Every default is
assumed; ``services.dc_hires_load.SOURCES`` says where each comes from."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator

from models.schemas import Finite

_FORBID = ConfigDict(extra="forbid", allow_inf_nan=False)
HOUR_S = 3600.0


class HiresLoadSettings(BaseModel):
    """Expert settings: resolution, seed and windows, and the assumed shape terms.
    The seed has no default: every run states it, and the manifest records it.
    A resolution or window that is not a whole number of samples is refused,
    never rounded."""

    model_config = _FORBID
    #: Sample interval of a window (s); a whole number of samples per hour.
    resolution_s: Finite = Field(default=0.1, ge=0.02, le=1.0)
    #: The same seed gives the same series.
    seed: int = Field(ge=0, strict=True)
    #: How many event hours to generate (the peak hour, then the largest steps).
    n_windows: int = Field(default=3, ge=1, le=24, strict=True)
    #: Length of the event window marked around the worst step inside each hour (s).
    window_s: Finite = Field(default=600.0, gt=0, le=HOUR_S)
    #: First-order thermal lag of the cooling load behind the IT heat (s).
    cooling_time_constant_s: Finite = Field(default=120.0, gt=0)
    #: Auxiliary load as a constant share of the non-IT overhead (the rest is cooling).
    aux_share: Finite = Field(default=0.3, ge=0, le=1)
    #: Inference: request bursts arrive as a Poisson process.
    burst_rate_per_s: Finite = Field(default=2.0, gt=0, le=1000)
    #: Inference: each burst adds this share of IT MW ...
    burst_share: Finite = Field(default=0.02, ge=0, le=1)
    #: ... for an exponentially distributed time of this mean (s).
    burst_mean_s: Finite = Field(default=1.5, gt=0, le=600)
    #: General compute: standard deviation of the noise, share of IT MW.
    noise_share: Finite = Field(default=0.01, ge=0, le=1)
    #: General compute: correlation time of the noise (s).
    noise_corr_s: Finite = Field(default=1.0, gt=0, le=600)

    @model_validator(mode="after")
    def _whole_samples(self) -> HiresLoadSettings:
        if abs(self.samples_per_hour * self.resolution_s - HOUR_S) > 1e-6:
            raise ValueError(
                "resolution_s must divide the hour into a whole number of samples"
            )
        if (
            abs(
                round(self.window_s / self.resolution_s) * self.resolution_s
                - self.window_s
            )
            > 1e-6
        ):
            raise ValueError("window_s must be a whole number of resolution_s samples")
        return self

    @property
    def samples_per_hour(self) -> int:
        return round(HOUR_S / self.resolution_s)
