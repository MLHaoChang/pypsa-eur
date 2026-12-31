"""The Library's shared, read-only catalogue for shelves, search and quality."""

from __future__ import annotations

import math
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from db.models import LibraryItem
from services.library import common, items as item_store, series_store
from services.library.defaults_pack.loader import (
    _ic_unit_label,
    DefaultsPack,
    PackValue,
    load_defaults_pack,
)
from services.library.europe_reference import (
    EuropeanTechnologyReference,
    load_europe_technology_reference,
)
from services.library.reference_catalogue import list_references

Shelf = Literal["equipment", "prices", "series", "rules"]
Mark = Literal["sourced", "assumed", "yours", "missing"]
_SHELVES = ("equipment", "prices", "series", "rules")
_ITEM_KINDS = ("tariff", "contract", "connection_agreement")


@dataclass(frozen=True, slots=True)
class Figure:
    label: str
    value: float | str | None
    unit: str = ""
    money_year: int | None = None
    projection_year: int | None = None
    low: float | None = None
    high: float | None = None
    range_source: str | None = None
    source: str | None = None
    source_year: int | None = None
    assumed: bool = False
    pack_key: str | None = None
    region: str | None = None
    region_basis: str | None = None


@dataclass(frozen=True, slots=True)
class Entry:
    id: str
    shelf: Shelf
    kind: str
    name: str
    figures: tuple[Figure, ...] = ()
    size: tuple[float, str] | None = None
    voltages_kv: tuple[float, ...] = ()
    source: str | None = None
    source_year: int | None = None
    mark: Mark = "sourced"
    missing: tuple[str, ...] = ()
    origin_version: str | int | None = None
    assumed_because: tuple[str, ...] = ()
    country: str | None = None
    pack_technology: str | None = None
    unreadable: bool = False


@dataclass(frozen=True, slots=True)
class Hit:
    entry: Entry
    score: float
    why: tuple[str, ...]


def _entry(
    id, shelf, kind, name, *, figures=(), yours=False, assumed_because=(), **fields
) -> Entry:
    figures = tuple(figures)
    flagged = (
        f.label
        for f in figures
        if f.value is not None and (f.assumed or f.source == "assumed")
    )
    assumed = _unique((*assumed_because, *flagged))
    mark = "assumed" if assumed else "sourced"
    if figures and all(f.value is None for f in figures):
        mark = "missing"
    years = {f.source_year for f in figures if f.source_year is not None}
    fields.setdefault("source_year", next(iter(years)) if len(years) == 1 else None)
    sources = sorted({f.source for f in figures if f.source})
    fields.setdefault("source", ", ".join(sources) or None)
    return Entry(
        id,
        shelf,
        kind,
        name,
        figures,
        mark="yours" if yours else mark,
        missing=_unique(f.label for f in figures if f.value is None),
        assumed_because=assumed,
        **fields,
    )


def _unique(values):
    return tuple(dict.fromkeys(values))


def _plain(text: str) -> str:
    return re.sub(r"[_-]+", " ", text).strip().capitalize()


def _pack_figure(row: PackValue, pack: DefaultsPack | None = None) -> Figure:
    span = row.range
    region = pack.region_info if pack else None
    return Figure(
        row.label,
        row.value if row.status != "not_available" else None,
        row.unit,
        money_year=row.money_year,
        projection_year=row.projection_year,
        low=span.low if span else None,
        high=span.high if span else None,
        range_source=span.source if span else None,
        source=row.source,
        source_year=row.source_year,
        assumed=row.illustrative or row.source.casefold() == "assumed",
        pack_key=row.key if pack else None,
        region=region.region if region else None,
        region_basis=region.row_source.get(row.key) if region else None,
    )


_TYPE_KINDS = {
    "transformers": "Transformer",
    "cables": "Cable",
    "capacitor_banks": "Capacitor bank",
    "shunt_reactors": "Shunt reactor",
    "statcoms": "STATCOM",
    "switchgear": "Switchgear",
}
_TYPE_FIELDS = {
    "hv_kv": ("High voltage", "kV"),
    "lv_kv": ("Low voltage", "kV"),
    "vn_kv": ("Voltage", "kV"),
    "s_mva": ("Rated power", "MVA"),
    "q_mvar": ("Reactive power", "Mvar"),
    "vk_percent": ("Short-circuit voltage", "%"),
    "vkr_percent": ("Resistive voltage", "%"),
    "pfe_kw": ("No-load loss", "kW"),
    "i0_percent": ("No-load current", "%"),
    "cross_section_mm2": ("Cross-section", "mm²"),
    "r_ohm_per_km": ("Resistance", "Ω/km"),
    "x_ohm_per_km": ("Reactance", "Ω/km"),
    "c_nf_per_km": ("Capacitance", "nF/km"),
    "max_i_ka": ("Current rating", "kA"),
    "steps": ("Steps", ""),
    "losses_percent": ("Losses", "%"),
    "ik_rated_ka": ("Short-circuit current", "kA"),
    "capex_eur": ("Investment cost", "EUR"),
    "capex_eur_per_km": ("Investment cost per kilometre", "EUR/km"),
    "opex_frac": ("Fixed upkeep", "share/year"),
    "lifetime_a": ("Life", "years"),
    "vector_group": ("Vector group", ""),
    "r_basis": ("Resistance basis", ""),
}
_TYPE_ESTIMATE_PARAMETERS = {
    "capex_eur": "overnight",
    "capex_eur_per_km": "overnight",
    "opex_frac": "fom_share",
    "lifetime_a": "lifetime",
}


def _require_campus_assets():
    try:
        from gridspine.templates import campus_assets
    except ImportError as exc:
        raise RuntimeError("Campus asset types are unavailable in this build") from exc
    return campus_assets


def _type_entries(types, groups, pack):
    categories = _TYPE_KINDS.keys() & types.keys()
    if not categories:
        return
    campus_assets = _require_campus_assets()
    for category in categories:
        kind = _TYPE_KINDS[category]
        for row in campus_assets.library_entries(types, category):
            type_id = row["id"]
            key = f"{kind.casefold().replace(' ', '_')}.{type_id.lower()}"
            pack_figures = groups.pop(key, [])
            parameters = {f.pack_key.rsplit(".", 1)[-1] for f in pack_figures}
            technical = list(
                _type_figures(row, types.get("price_year"), parameters, campus_assets)
            )
            voltage_fields = ("hv_kv", "lv_kv", "vn_kv")
            voltages = tuple(
                campus_assets.value(row[f]) for f in voltage_fields if f in row
            )
            ratings = ("s_mva", "q_mvar", "max_i_ka", "ik_rated_ka")
            field = next((f for f in ratings if f in row), None)
            size = (
                (campus_assets.value(row[field]), _TYPE_FIELDS[field][1])
                if field
                else None
            )
            voltage_label = "/".join(f"{v:g}" for v in voltages)
            title = f"{kind} {voltage_label} kV" if voltages else kind
            if size:
                title = f"{title}, {size[0]:g} {size[1]}"
            yield _entry(
                f"type:{type_id}",
                "equipment",
                kind,
                title,
                figures=(*technical, *pack_figures),
                size=size,
                voltages_kv=voltages,
                pack_technology=key if pack_figures else None,
                origin_version=pack.version if pack_figures else None,
            )


def _type_figures(row, price_year, parameters, campus_assets):
    figure_fields = _TYPE_FIELDS | campus_assets.LIBRARY_FIELD_LABELS
    for field, (label, unit) in figure_fields.items():
        if field not in row or _TYPE_ESTIMATE_PARAMETERS.get(field) in parameters:
            continue
        tagged = row[field]
        source = tagged["source"]
        year = price_year if unit.startswith("EUR") else None
        yield Figure(
            label,
            campus_assets.value(tagged),
            unit,
            year,
            source=source,
            assumed=source == "assumed",
        )


def _pack_groups(pack):
    groups = defaultdict(list)
    for row in pack.values():
        groups[row.technology].append(_pack_figure(row, pack))
    if region := pack.region_info:
        for key in sorted(region.unpriced):
            technology, part, parameter = key.rsplit(".", 2)
            label = _plain(f"{part} {parameter}")
            groups[technology].append(
                Figure(
                    label,
                    None,
                    pack_key=key,
                    region=region.region,
                    region_basis="unpriced",
                )
            )
    return groups


def _pack_title(technology, figures):
    if technology is None:
        return "Finance defaults"
    labels = [f.label for f in figures if f.region_basis != "unpriced"]
    costs = [label for label in labels if "overnight cost" in label.casefold()]
    label = next(iter(costs or labels), _plain(technology))
    return re.split(
        r"\s+overnight cost\b|:\s+", label, maxsplit=1, flags=re.IGNORECASE
    )[0]


def _country(jurisdiction):
    match = re.match(r"[A-Za-z]{2}(?=-|$)", jurisdiction or "")
    return match[0].upper() if match else None


def _pack_extras(pack):
    tariffs = defaultdict(list)
    for row in pack.assumption_rows():
        if row.section == "tariff":
            id = row.key.split(".")[1]
            tariffs[id].append(
                Figure(
                    row.label,
                    row.value,
                    row.unit,
                    row.currency_year,
                    source=row.source,
                    source_year=row.source_year,
                    assumed=row.illustrative,
                    pack_key=row.key,
                )
            )
    for id, wrapped in pack.tariffs.items():
        tariff = wrapped.tariff
        yield _entry(
            f"pack:tariff:{id}",
            "prices",
            "Tariff",
            tariff.name,
            figures=tariffs[id],
            country=_country(tariff.jurisdiction),
            origin_version=pack.version,
        )
    for id, profile in pack.load_profiles.items():
        assumed = (profile.label,) if profile.synthetic or profile.illustrative else ()
        yield _entry(
            f"pack:series:{id}",
            "series",
            "Load profile",
            profile.label,
            source=profile.source,
            source_year=profile.source_year,
            origin_version=pack.version,
            assumed_because=assumed,
        )


def _reference_entry(ref: EuropeanTechnologyReference) -> Entry:
    part = ref.cost_part
    rows = (part.overnight, part.lifetime, part.fom_share, part.efficiency)
    id = f"reference:{ref.reference_id}:{ref.technology}:{ref.projection_year}"
    figures = (_pack_figure(r) for r in rows if r)
    name = _plain(ref.technology)
    return _entry(
        id,
        "prices",
        "Cost reference",
        name,
        figures=figures,
        origin_version=ref.reference_id,
    )


def _order(entry):
    return entry.name.casefold(), entry.id


def collect(
    *,
    pack: DefaultsPack,
    references: Iterable[EuropeanTechnologyReference],
    types: Mapping,
    items: Iterable[Entry],
    series: Iterable[Entry],
    rules: Iterable[Mapping],
) -> list[Entry]:
    """Combine a loaded pack, campus types, references and caller-provided Library rows.

    Item and series feeds are normalized Entries. Rules supply an id, a name,
    optional Figure objects and additional Entry fields such as applicability.
    """
    groups = _pack_groups(pack)
    result = [*_type_entries(types, groups, pack), *_pack_extras(pack)]
    for technology, figures in groups.items():
        shelf, kind = (
            ("equipment", "Equipment") if technology else ("prices", "Finance")
        )
        id, name = f"pack:{technology or 'finance'}", _pack_title(technology, figures)
        result.append(
            _entry(
                id,
                shelf,
                kind,
                name,
                figures=figures,
                origin_version=pack.version,
                pack_technology=technology,
            )
        )
    for feed in (map(_reference_entry, references), items, series):
        result.extend(feed)
    for rule in rules:
        fields = dict(rule)
        id, name = fields.pop("id"), fields.pop("name")
        result.append(_entry(f"rule:{id}", "rules", "Rule", name, **fields))
    return sorted(result, key=_order)


def left_out(pack: DefaultsPack, entries: Iterable[Entry]) -> list[str]:
    """Pack row keys that are neither shown as figures nor identified as missing."""
    expected = {
        row.key for row in pack.assumption_rows() if row.section != "load_profile"
    }
    if pack.region_info:
        expected.update(pack.region_info.unpriced)
    shown = {figure.pack_key for entry in entries for figure in entry.figures}
    return sorted(expected - shown)


def _stored(kind, name, version, *, ours=True, unreadable=False, **fields):
    is_series = kind == series_store.KIND
    shelf = "series" if is_series else "prices"
    id = f"series:{name}" if is_series else f"item:{kind}:{name}"
    title = fields.pop("label", None) or _plain(name)
    if unreadable:
        title = f"{title} (unreadable)"
        fields["figures"] = (Figure("Stored data", None),)
    fields.update(yours=ours, unreadable=unreadable, origin_version=version)
    label = "Time series" if is_series else _plain(kind)
    return _entry(id, shelf, label, title, **fields)


def _check_number(value):
    # A stored number must be usable as is, without coercing text or a boolean.
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("The stored figure is not a finite number")


def _commercial_figures(kind, payload, meta, source):
    model = item_store.validate_payload(kind, payload)
    notes = meta.get("notes", ())
    annotations = dict(n.split(":", 1) for n in notes if ":" in n)
    origin = meta.get("source")
    illustrative = origin == "illustrative" or annotations.get("illustrative") == "true"
    flags = dict(source=source, assumed=illustrative or origin == "assumed")
    year = annotations.get("currency_year", "")
    money_year = int(year) if re.fullmatch(r"[0-9]{4}", year) else None
    if kind == "tariff":
        for charge, raw in zip(model.items, payload["items"], strict=True):
            unit = charge.unit
            if model.currency:
                unit = _ic_unit_label(model.currency, unit)
            for period, stored in zip(charge.periods, raw["periods"], strict=True):
                _check_number(stored["rate"])
                label = f"{charge.id} · {period.name}"
                yield Figure(label, period.rate, unit, money_year, **flags)
    elif kind == "connection_agreement":
        _check_number(payload["import_cap_mw"])
        yield Figure("Import capacity", payload["import_cap_mw"], "MW", **flags)
    else:
        currency = annotations.get("currency")
        energy_price = payload.get("type") in {"ppa", "cfd"}
        unit = f"{currency}/MWh" if currency and energy_price else ""
        for key, label in (("strike", "Strike price"), ("price", "Contract price")):
            if key in payload:
                _check_number(payload[key])
                yield Figure(label, payload[key], unit, money_year, **flags)


_READ_ERRORS = (
    LookupError,
    OSError,
    ValueError,
    TypeError,
    AttributeError,
    OverflowError,
    RecursionError,
)


def _read_saved(db, org_id, kind, ref):
    ours = kind == series_store.KIND or not common.is_common(kind, ref.id)
    try:
        if kind == series_store.KIND:
            raw_meta = series_store.series_meta(db, org_id, ref)
            meta = series_store.SeriesMeta.model_validate(raw_meta)
            series_store.payload_bytes(db, org_id, ref.id, ref.version, ref.hash)
            source, year = ref.provider or ref.source, ref.vintage_year
            fields = dict(label=meta.label, source=source, source_year=year)
        else:
            payload = item_store.resolve(db, org_id, ref)
            raw_meta = item_store.item_meta(db, org_id, ref)
            meta = item_store.ItemMeta.model_validate(raw_meta).model_dump()
            source = meta.get("provider") or meta.get("source")
            figures = tuple(_commercial_figures(kind, payload, meta, source))
            country = _country(payload.get("jurisdiction"))
            fields = dict(
                label=payload.get("name"),
                figures=figures,
                source=source,
                country=country,
            )
    except _READ_ERRORS:
        return _stored(kind, ref.id, ref.version, ours=ours, unreadable=True)
    return _stored(kind, ref.id, ref.version, ours=ours, **fields)


def _org_entries(db, org_id, kind):
    is_series = kind == series_store.KIND
    args = (db, org_id) if is_series else (db, org_id, kind)
    listing = series_store.list_series if is_series else item_store.list_items
    latest = series_store.latest_ref if is_series else item_store.latest_ref
    try:
        refs = listing(*args)
    except _READ_ERRORS:
        # A corrupt version can break bulk ref construction. Retry each name
        # through the store in the same org and preserve unreadable rows.
        stored = select(LibraryItem.name).where(
            LibraryItem.org_id == org_id, LibraryItem.kind == kind
        )
        names = set(db.scalars(stored.distinct()))
        if not is_series:
            names.update(common.names(kind))
        refs = []
        for name in names:
            try:
                ref = latest(*args, name)
            except _READ_ERRORS:
                yield _stored(kind, name, None, unreadable=True)
            else:
                if ref is not None:
                    refs.append(ref)
    yield from (_read_saved(db, org_id, kind, ref) for ref in refs)


def load(
    db: Session,
    org_id: UUID,
    region: str | None = None,
    *,
    version: str | None = None,
) -> list[Entry]:
    """Read shipped sources and exactly the given organization's stored items."""
    if region is not None and not version:
        raise ValueError("Select a version when reading a regional defaults pack")
    references = (
        load_europe_technology_reference(r.technology, r.projection_year)
        for r in list_references()
    )
    return collect(
        pack=load_defaults_pack(version, region=region),
        references=references,
        types=_require_campus_assets().load_asset_library(),
        items=(
            entry for kind in _ITEM_KINDS for entry in _org_entries(db, org_id, kind)
        ),
        series=_org_entries(db, org_id, series_store.KIND),
        rules=(),
    )


def counts(entries: Iterable[Entry]) -> dict[Shelf, dict[str, int]]:
    fields = ("total", "sourced", "assumed", "yours", "missing")
    result = {shelf: dict.fromkeys(fields, 0) for shelf in _SHELVES}
    for entry in entries:
        result[entry.shelf]["total"] += 1
        result[entry.shelf][entry.mark] += 1
    return result


_UNITS = {
    unit: (dimension, 0.001 if unit == small else 1)
    for dimension, small, large in (
        ("voltage", "v", "kv"),
        ("power", "kw", "mw"),
        ("apparent power", "kva", "mva"),
        ("energy", "kwh", "mwh"),
        ("current", "a", "ka"),
    )
    for unit in (small, large)
}
_GROUPED = r"[1-9]\d{0,2}(?:,\d{3})+(?:\.\d+)?"
_NUMBER = rf"(?:{_GROUPED}|\d+(?:[.,]\d+)?|\.\d+)"
_UNIT = "|".join(sorted(_UNITS, key=len, reverse=True))
_QUERY = re.compile(
    rf"(?<![\w.])(?P<first>{_NUMBER})\s*(?P<first_unit>kv|v)?\s*(?:\bto\b|[/→])\s*"
    rf"(?P<last>{_NUMBER})\s*(?P<last_unit>kv|v)\b"
    rf"|(?<![\w.])(?P<number>{_NUMBER})\s*(?P<unit>{_UNIT})?\b",
    re.IGNORECASE,
)
_WORD = re.compile(r"[^\W_]+")


def _number(text):
    """Treat groups of three as thousands, and 40,5 or 0,300 as decimals."""
    return text.replace(",", "" if re.fullmatch(_GROUPED, text) else ".")


def _quantity(number, unit):
    dimension, scale = _UNITS[unit.casefold()]
    if isinstance(number, str):
        number = _number(number)
    return dimension, float(number) * scale


def _terms(text):
    terms = set()
    for word in _WORD.findall(text.casefold()):
        if word.endswith("ies"):
            word = word[:-3] + "y"
        elif len(word) > 3 and not word.endswith(("ss", "us", "is")):
            word = word.removesuffix("s")
        terms.add(word)
    return terms


def _query(text):
    quantities = []
    bare = []

    def consume(match):
        if match["first"]:
            for number, unit in (
                (match["first"], match["first_unit"] or match["last_unit"]),
                (match["last"], match["last_unit"]),
            ):
                quantities.append((f"{number} {unit}", *_quantity(number, unit)))
        elif match["unit"]:
            quantities.append((match[0], *_quantity(match["number"], match["unit"])))
        else:
            bare.append(_number(match["number"]))
        return " "

    words = _terms(_QUERY.sub(consume, text[:200]))
    words.difference_update(("a", "with", "from", "and", "for", "to"))
    return words, quantities, bare


def _matches(actual, wanted):
    return math.isclose(actual, wanted, rel_tol=1e-9, abs_tol=1e-9)


def search(entries: Iterable[Entry], text: str, limit: int = 50) -> list[Hit]:
    """Match every word and rank compatible quantities, retaining numeric near misses."""
    if limit <= 0:
        return []
    words, quantities, bare = _query(text)
    hits = []
    for entry in entries:
        names = _terms(f"{entry.name} {entry.kind}")
        terms = names | _terms(entry.source or "")
        if not words <= terms:
            continue
        score = float(len(words) + len(words & names))
        has_match = bool(words) or not (quantities or bare)
        reasons = ["Words matched"] if words else []
        size = entry.size
        rating = _quantity(*size) if size and size[1].casefold() in _UNITS else None
        for label, dimension, target in quantities:
            if dimension == "voltage" and any(
                _matches(v, target) for v in entry.voltages_kv
            ):
                has_match = True
                score += 2
                reasons.append(f"{label}: voltage matches")
            elif rating and dimension != "voltage" and dimension == rating[0]:
                has_match = True
                distance = abs(rating[1] - target) / max(abs(target), 1e-9)
                score += 1 / (1 + distance)
                reasons.append(f"{label}: rated {entry.size[0]:g} {entry.size[1]}")
            else:
                score -= 1
                reasons.append(f"{label}: no matching {dimension}")
        for number in bare:
            matched = number in terms
            has_match |= matched
            score += 1 if matched else -1
            reasons.append(
                f"{number}: {'matches' if matched else 'no matching number'}"
            )
        if has_match:
            hits.append(Hit(entry, score, tuple(reasons)))
    return sorted(hits, key=lambda hit: (-hit.score, *_order(hit.entry)))[:limit]


def fits(
    entry: Entry, *, voltages_kv: Iterable[float] | None, country: str | None
) -> bool | None:
    """Check known applicability. Keep entries with unknown applicability visible."""
    wanted = tuple(voltages_kv or ())
    known = entry.voltages_kv
    if known and not all(
        any(_matches(v, expected) for v in known) for expected in wanted
    ):
        return False
    if country and entry.country and entry.country.casefold() != country.casefold():
        return False
    if (wanted and not entry.voltages_kv) or (country and not entry.country):
        return None
    return True
