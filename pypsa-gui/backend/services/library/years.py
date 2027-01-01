"""Read-only year series for values already available in the Library."""

from collections import defaultdict
from math import isfinite

from services.library import europe_reference as refs
from services.library.defaults_pack.loader import PackValue, load_defaults_pack

_QUANTITIES = {
    "overnight": "investment",
    "efficiency": "efficiency",
    "fom_share": "upkeep",
    "lifetime": "life",
    "vom": "upkeep",
}
_REFERENCE_LABELS = {
    "overnight": "Investment cost",
    "efficiency": "Efficiency",
    "fom_share": "Fixed upkeep",
    "lifetime": "Lifetime",
}
# Unit and money basis of the injected #3649 joined() contract.
_OUTLOOK = {
    "gas": ("Gas price", "EUR/MWh"),
    "co2": ("CO₂ price", "EUR/t CO2"),
    "power": ("Power price", "EUR/MWh"),
}
_OUTLOOK_MONEY_YEAR = 2025
_OUTLOOK_KINDS = {
    "futures": "published",
    "projection": "published",
    "joined line": "between",
    "own middle": "between",
}
_INTERPOLATION_NOTE = (
    "Between-year values are straight-line estimates made by the Library."
)


class UnknownEntry(ValueError):
    """The entry selector does not name an available Library entry."""


def _omit(result, what, why):
    result["left_out"].append({"what": what, "why": why})


def _point(year, value, kind="published", low=None, high=None, *, range_kind=None):
    return {
        "year": year,
        "value": value,
        "low": low,
        "high": high,
        "kind": kind,
        "range_kind": range_kind,
    }


def _series(
    series_id,
    quantity,
    label,
    unit,
    money_year,
    source,
    source_year,
    country,
    group,
    licence,
    *,
    capacity_basis=None,
):
    return {
        "id": series_id,
        "quantity": quantity,
        "label": label,
        "unit": unit,
        "capacity_basis": capacity_basis,
        "money_year": money_year,
        "source": source,
        "source_year": source_year,
        "country": country,
        "group": group,
        "licence": licence,
        "points": [],
        "notes": [],
    }


def _finite_range(low, high):
    return all(bound is None or isfinite(bound) for bound in (low, high))


def _native_point(result, row: PackValue, what):
    if row.status == "not_available" or row.value is None:
        _omit(result, what, "not available")
        return None
    if row.projection_year is None:
        _omit(result, what, "no year given")
        return None
    low, high = (row.range.low, row.range.high) if row.range else (None, None)
    if not isfinite(row.value) or not _finite_range(low, high):
        _omit(result, what, "not finite")
        return None
    range_kind = None
    if row.range:
        range_kind = "assumed" if row.range.source == "assumed" else "published"
    return _point(
        row.projection_year,
        row.value,
        "assumed" if row.illustrative else "published",
        low=low,
        high=high,
        range_kind=range_kind,
    )


def _add_stage_points(series, stage_years):
    points = series["points"]
    anchors = sorted(points, key=lambda point: point["year"])
    for left, right in zip(anchors, anchors[1:]):
        for year in stage_years:
            if left["year"] < year < right["year"]:
                proportion = (year - left["year"]) / (right["year"] - left["year"])
                value = (1 - proportion) * left["value"] + proportion * right["value"]
                points.append(_point(year, value, "between"))
    if len(points) != len(anchors):
        series["notes"].append(_INTERPOLATION_NOTE)
    points.sort(key=lambda point: point["year"])


def _pack_series(result, pack, technology):
    rows = [row for row in pack.cost_values if row.technology == technology]
    for row in rows:
        quantity = _QUANTITIES.get(row.parameter)
        if quantity is None:
            _omit(result, row.key, "quantity outside the year view")
            continue
        point = _native_point(result, row, row.key)
        if point is None:
            continue
        region = pack.region_info
        country = (
            region.region
            if region and region.row_source.get(row.key) == "regional"
            else None
        )
        series = _series(
            f"pack:{row.key}",
            quantity,
            row.label,
            row.unit,
            row.money_year,
            row.source,
            row.source_year,
            country,
            "estimates" if row.illustrative else "studies",
            None,
            capacity_basis=row.capacity_basis,
        )
        series["points"].append(point)
        result["series"].append(series)
    return bool(rows)


def _reference_series(result, references, stage_years):
    cohorts = defaultdict(list)
    for ref in references:
        for parameter in _REFERENCE_LABELS:
            row = getattr(ref.cost_part, parameter)
            if row is None:
                continue
            point = _native_point(result, row, f"{row.key} ({ref.projection_year})")
            if point is None:
                continue
            cohort = (
                parameter,
                row.unit,
                row.currency,
                row.money_year,
                row.price_basis,
                ref.capacity_basis_code,
                ref.includes_grid_connection,
                ref.reference_id,
                ref.source_sheet,
                ref.source_url,
                row.source_year,
                ref.licence,
            )
            cohorts[cohort].append((ref, row, point))

    for index, values in enumerate(cohorts.values()):
        ref, row, _ = values[0]
        citations = list(dict.fromkeys(value.source for _, value, _ in values))
        series = _series(
            f"reference:{ref.reference_id}:{ref.technology}:{row.parameter}:{index}",
            _QUANTITIES[row.parameter],
            _REFERENCE_LABELS[row.parameter],
            row.unit,
            row.money_year,
            " | ".join(citations),
            row.source_year,
            "DK",
            "studies",
            ref.licence,
            capacity_basis=ref.capacity_basis_code,
        )
        series["points"] = [point for _, _, point in values]
        if len(citations) > 1:
            series["notes"].extend(
                f"{point['year']}: {value.source}" for _, value, point in values
            )
        _add_stage_points(series, stage_years)
        result["series"].append(series)


def _outlook_series(result, name, outlook, stage_years):
    if outlook is None:
        _omit(result, name, "no outlook supplied")
        return
    rows = sorted(outlook(name), key=lambda row: row.year)
    if not rows:
        _omit(result, name, "no outlook years")
        return
    label, unit = _OUTLOOK[name]
    series = _series(
        f"outlook:{name}",
        "price",
        label,
        unit,
        _OUTLOOK_MONEY_YEAR,
        None,
        None,
        None,
        "estimates",
        None,
    )
    sources = {}
    seen_years = set()
    for row in rows:
        what = f"{name} ({row.year})"
        kind = _OUTLOOK_KINDS.get(row.kind)
        if kind is None:
            _omit(result, what, "unknown outlook point kind")
            continue
        if row.value is None:
            _omit(result, what, "not available")
            continue
        if not isfinite(row.value) or not _finite_range(row.low, row.high):
            _omit(result, what, "not finite")
            continue
        if row.year in seen_years:
            _omit(result, what, "duplicate outlook year")
            continue
        seen_years.add(row.year)
        # The bounds of the joined outlook's middle are its two publisher values.
        range_kind = (
            "published"
            if row.kind == "own middle" and row.low is not None and row.high is not None
            else None
        )
        series["points"].append(
            _point(row.year, row.value, kind, row.low, row.high, range_kind=range_kind)
        )
        sources.update(dict.fromkeys(row.sources))
        if row.sources:
            series["notes"].append(f"{row.year}: {', '.join(row.sources)}")
        series["notes"].extend(row.assumptions)
    if series["points"]:
        series["source"] = " | ".join(sources) or None
        series["notes"] = list(dict.fromkeys(series["notes"]))
        _add_stage_points(series, stage_years)
        result["series"].append(series)


def over_years(entry_id, *, pack=None, stage_years=(), outlook=None) -> dict:
    """Return native points and disclosed in-range estimates for a Library entry."""
    result = {"entry_id": entry_id, "series": [], "left_out": []}
    stages = sorted({year for year in stage_years if type(year) is int})
    parts = entry_id.split(":") if isinstance(entry_id, str) else []
    if len(parts) == 2 and parts[0] == "outlook" and parts[1] in _OUTLOOK:
        _outlook_series(result, parts[1], outlook, stages)
        return result

    if len(parts) == 2 and parts[0] == "pack" and parts[1]:
        technology = parts[1]
        if not _pack_series(
            result, load_defaults_pack() if pack is None else pack, technology
        ):
            raise UnknownEntry(entry_id)
        references = [
            refs.load_europe_technology_reference(name, year)
            for name, year in refs.available_europe_technology_references()
            if refs._PACK_COUNTERPART.get(name, name) == technology
        ]
    elif len(parts) == 4 and parts[0] == "reference":
        _, reference_id, technology, selected = parts
        references = [
            refs.load_europe_technology_reference(name, year)
            for name, year in refs.available_europe_technology_references()
            if name == technology
        ]
        references = [ref for ref in references if ref.reference_id == reference_id]
        if not any(str(ref.projection_year) == selected for ref in references):
            raise UnknownEntry(entry_id)
    else:
        raise UnknownEntry(entry_id)

    _reference_series(result, references, stages)
    return result
