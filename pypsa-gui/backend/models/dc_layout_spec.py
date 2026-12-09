"""
The ``dc_load.layout`` block (DC 14 D1): the campus as deployment units.

Specs only: the split, the derived counts and the rating check are
``services.dc_layout``. Every default is assumed (no vendor or measured
figure); voltages after IEC 60038 / ANSI C84.1, transformer data after
IEC 60076.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator

#: Tolerance (MW, and on the share sum) of every rating and share check.
TOL = 1e-9
#: The most units, and the most transformers in one class group: unit names
#: (``du01``..``du99``) keep two digits within the campus short id.
MAX_COUNT = 99

DU_CLASSES = ("compute", "support", "chillers", "mechanical")
CORE_CLASSES = ("support", "chillers", "mechanical")

#: Per class: rating per transformer (MVA), LV nominal kV, impedance (% on rating).
#: Assumed defaults; the count is derived unless entered.
CLASS_DEFAULTS: dict[str, dict[str, float]] = {
    "compute": {"mva": 4.0, "lv_kv": 0.48, "z_pct": 6.0},
    "support": {"mva": 2.0, "lv_kv": 0.415, "z_pct": 6.0},
    "chillers": {"mva": 4.0, "lv_kv": 4.16, "z_pct": 6.0},
    "mechanical": {"mva": 1.5, "lv_kv": 0.415, "z_pct": 5.0},
}

_FORBID = ConfigDict(extra="forbid")


class DcClassSpec(BaseModel):
    """One transformer group: ``count`` transformers of ``mva`` each. A count
    left out (None) is derived from the class's peak."""

    model_config = _FORBID
    count: int | None = Field(default=None, ge=1, le=MAX_COUNT)
    mva: float = Field(gt=0, allow_inf_nan=False)
    lv_kv: float = Field(gt=0, allow_inf_nan=False)
    z_pct: float = Field(gt=0, le=100, allow_inf_nan=False)


def _with_class_defaults(classes, allowed: tuple[str, ...], where: str):
    """A class table with each class's defaults under what was entered; an
    unknown class is refused by name."""
    if not isinstance(classes, dict):
        return classes
    unknown = sorted(set(classes) - set(allowed))
    if unknown:
        raise ValueError(
            f"{where}: unknown class {', '.join(unknown)} (one of {', '.join(allowed)})"
        )
    return {
        k: ({**CLASS_DEFAULTS[k], **v} if isinstance(v, dict) else v)
        for k, v in classes.items()
    }


def _default_classes(names: tuple[str, ...]) -> dict[str, DcClassSpec]:
    return {k: DcClassSpec(**CLASS_DEFAULTS[k]) for k in names}


class DcFeederSpec(BaseModel):
    """One MV radial cable per unit from the site MV switchboard (assumed)."""

    model_config = _FORBID
    length_km: float = Field(default=0.3, gt=0, allow_inf_nan=False)


class DcCoreSpec(BaseModel):
    """The core unit: site-wide services, no compute."""

    model_config = _FORBID
    classes: dict[str, DcClassSpec] = Field(
        default_factory=lambda: _default_classes(("support", "mechanical"))
    )

    @model_validator(mode="before")
    @classmethod
    def _fill(cls, data):
        if isinstance(data, dict) and "classes" in data:
            data = {
                **data,
                "classes": _with_class_defaults(
                    data["classes"], CORE_CLASSES, "core.classes"
                ),
            }
        return data

    @model_validator(mode="after")
    def _support(self) -> DcCoreSpec:
        if "support" not in self.classes:
            raise ValueError(
                "core.classes: needs a support class (offices and the "
                "core's remaining non-IT go there)"
            )
        return self


class DcSharesSpec(BaseModel):
    """How the non-IT load splits: ``core_share`` to the core unit; within a
    unit, ``chiller_share`` and ``mech_share``, support the remainder."""

    model_config = _FORBID
    core_share: float = Field(default=0.10, ge=0, le=1, allow_inf_nan=False)
    chiller_share: float = Field(default=0.65, ge=0, le=1, allow_inf_nan=False)
    mech_share: float = Field(default=0.25, ge=0, le=1, allow_inf_nan=False)

    @model_validator(mode="after")
    def _sum(self) -> DcSharesSpec:
        if self.chiller_share + self.mech_share > 1.0 + TOL:
            raise ValueError(
                f"shares: chiller_share + mech_share is "
                f"{self.chiller_share + self.mech_share:g}, must be ≤ 1 "
                "(support carries the remainder)"
            )
        return self


class DcLayoutSpec(BaseModel):
    """The optional ``dc_load.layout`` block (DC 14 D1)."""

    model_config = _FORBID
    #: N; None derives it from ``du_it_mw`` or from the compute group.
    du_count: int | None = Field(default=None, ge=1, le=MAX_COUNT)
    #: IT MW per DU; derives N = ceil(build-out IT MW / du_it_mw) when du_count is unset.
    du_it_mw: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    feeder: DcFeederSpec = Field(default_factory=DcFeederSpec)
    classes: dict[str, DcClassSpec] = Field(
        default_factory=lambda: _default_classes(DU_CLASSES)
    )
    core: DcCoreSpec = Field(default_factory=DcCoreSpec)
    shares: DcSharesSpec = Field(default_factory=DcSharesSpec)

    @model_validator(mode="before")
    @classmethod
    def _fill(cls, data):
        if isinstance(data, dict) and "classes" in data:
            data = {
                **data,
                "classes": _with_class_defaults(data["classes"], DU_CLASSES, "classes"),
            }
        return data

    @model_validator(mode="after")
    def _units(self) -> DcLayoutSpec:
        if self.du_count is not None and self.du_it_mw is not None:
            raise ValueError(
                "give du_count or du_it_mw, not both (du_it_mw derives du_count)"
            )
        missing = [k for k in ("compute", "support") if k not in self.classes]
        if missing:
            raise ValueError(
                f"classes: each deployment unit needs {' and '.join(missing)}"
            )
        return self
