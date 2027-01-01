"""Pure edition evidence: compare library limits and propose cited page values.

No profile is modified and no row is a project compliance decision. Document
text is data; extracted candidates always require a person's check.
"""

from __future__ import annotations

import re
from copy import deepcopy
from decimal import Decimal

from services.document_values import normal

_META = {
    "clause",
    "source",
    "page",
    "quote",
    "unit",
    "confirmed",
    "state",
    "file",
    "sha256",
    "quote_found",
    "found_on_page",
    "filled_from_template",
}
_NON_LIMITS = {"title", "document", "name", "notes", "process"}


def _grid_codes():
    """Load the optional schema only when comparing profiles."""
    try:
        from gridspine.templates import grid_codes
    except ImportError as exc:
        raise RuntimeError(
            "grid-code comparison requires the optional grid study engine"
        ) from exc
    return grid_codes


def _profile(value):
    """Keep the campus draft's production citation paths beside semantic keys."""
    if not isinstance(value.get("profile"), dict):
        return value
    profile = deepcopy(value["profile"])
    review = value.get("review") or {}
    checks = review.get("limits") or {}
    fills = review.get("filled_from_template") or []

    def annotate(path, item, parent=None):
        check = checks.get(path) or {}
        for key in ("quote_found", "found_on_page"):
            if key in check:
                item[key] = check[key]
        if path in fills or parent in fills:
            item["filled_from_template"] = True

    for index, item in enumerate(profile.get("voltage_bands") or []):
        annotate(f"voltage_bands[{index}]", item, "voltage_bands")
    for key, item in profile.items():
        if isinstance(item, dict):
            annotate(key, item)
    return profile


def _unit(key, item):
    if "unit" in item:
        return item["unit"]
    if key == "voltage_bands" or key in {
        "campus_voltage",
        "q_band_v_range_pu",
        "lcl_ride_through_band",
    }:
        return "pu"
    if key.endswith("_pct"):
        return "%"
    return None


def _value(item):
    fields = {k: deepcopy(v) for k, v in item.items() if k not in _META}
    return fields["value"] if set(fields) == {"value"} else fields


def _number_key(value):
    # Canonicalize integer-valued floats without rounding distinct boundaries.
    if isinstance(value, (int, float)) and value == int(value):
        return str(int(value))
    return str(value)


def _flatten(profile):
    out = {}
    for key in sorted(_grid_codes().PROFILE_KEYS - _NON_LIMITS):
        item = profile.get(key)
        if item is None:
            continue
        if key == "voltage_bands":
            for band in item:
                identity = (
                    band.get("kv_min"),
                    band.get("kv_max"),
                    band.get("kv_max_inclusive", False),
                )
                target = f"voltage_bands[{_number_key(identity[0])}:{_number_key(identity[1])}:{identity[2]}]"
                value = _value(band)
                value.setdefault("kv_max_inclusive", False)
                out[target] = (key, band, value)
        elif key == "dynamic_requirements":
            for req in item:
                out[f"{key}[{req['id']}]"] = (key, req, _value(req))
        elif key in {"lvrt_curve", "hvrt_curve"}:
            # Equal-time vertical segments retain their individual point identities.
            counts = {}
            for time, voltage in item.get("points", []):
                occurrence = counts.get(time, 0)
                counts[time] = occurrence + 1
                out[f"{key}.points[{_number_key(time)}:{occurrence}]"] = (
                    key,
                    item,
                    [time, voltage],
                )
        elif key == "harmonic_limits_pct":
            for order, value in sorted(
                item.get("orders", {}).items(), key=lambda pair: int(pair[0])
            ):
                out[f"{key}.orders[{int(order)}]"] = (key, item, value)
        elif isinstance(item, dict):
            out[key] = (key, item, _value(item))
    return out


def _canonical(value, unit):
    if isinstance(value, dict) and "v_min" in value and unit in {"%", "pu"}:
        scale = Decimal("100") if unit == "%" else Decimal("1")
        return {
            k: Decimal(str(v)) / scale
            if k.startswith("v_") and isinstance(v, (int, float))
            else v
            for k, v in value.items()
        }
    return value


def _direction(key, old, new, comparable):
    if not comparable or old == new:
        return "different"
    if (
        key in {"thd_limit_pct", "harmonic_limits_pct"}
        and isinstance(old, (int, float))
        and isinstance(new, (int, float))
    ):
        return "tighter" if new < old else "looser"
    if (
        key in {"voltage_bands", "lcl_ride_through_band"}
        and isinstance(old, dict)
        and isinstance(new, dict)
    ):
        if all(k in old and k in new for k in ("v_min", "v_max")) and {
            k: v for k, v in old.items() if k not in {"v_min", "v_max"}
        } == {k: v for k, v in new.items() if k not in {"v_min", "v_max"}}:
            if new["v_min"] <= old["v_min"] and new["v_max"] >= old["v_max"]:
                return "tighter"
            if new["v_min"] >= old["v_min"] and new["v_max"] <= old["v_max"]:
                return "looser"
    return "different"


def _row(target, group, value, unit, item, source):
    return dict(
        id=target,
        group=group,
        target=target,
        label=target,
        value=deepcopy(value),
        unit=unit,
        low=None,
        high=None,
        currency=None,
        money_year=None,
        year=None,
        region=None,
        now=None,
        now_known=False,
        place={
            "kind": "document",
            "file": item.get("file", source.get("file", source.get("filename"))),
            "sha256": item.get("sha256", source.get("sha256")),
            "text": item.get("quote"),
            "page": item.get("page"),
        },
        quote=item.get("quote"),
        clause=item.get("clause"),
        state=None,
        notes=[],
    )


def differences(old, new, *, old_edition, new_edition):
    """Compare native profile limits; absent values remain unknown, including zero."""
    old, new = _profile(old), _profile(new)
    before, after = _flatten(old), _flatten(new)
    rows = []
    for target in sorted(
        before.keys() | after.keys(),
        key=lambda text: [
            (0, int(part)) if part.isdigit() else (1, part)
            for part in re.split(r"(\d+)", text)
        ],
    ):
        previous, current = before.get(target), after.get(target)
        key, item, value = current or previous
        unit = _unit(key, item)
        row = _row(
            target,
            key,
            value if current else None,
            unit,
            item,
            (new if current else old).get("document") or {},
        )
        row.update(old_edition=deepcopy(old_edition), new_edition=deepcopy(new_edition))
        comparable = False
        a = b = None
        if previous and not previous[1].get("filled_from_template"):
            row.update(now=deepcopy(previous[2]), now_known=True)
        if (
            current
            and previous
            and not current[1].get("filled_from_template")
            and not previous[1].get("filled_from_template")
        ):
            old_unit = _unit(key, previous[1])
            comparable = unit == old_unit or (
                key == "voltage_bands" and {unit, old_unit} == {"%", "pu"}
            )
            a, b = _canonical(previous[2], old_unit), _canonical(value, unit)
            state = "same" if comparable and a == b else "replaces"
        else:
            state = "new" if current else "gone"
        if current and (
            item.get("state") == "quote_not_found" or item.get("quote_found") is False
        ):
            state = "quote_not_found"
        elif (
            current and item.get("source") == "extracted" and not item.get("confirmed")
        ):
            state = "not_confirmed"
        if current and item.get("filled_from_template"):
            state = "gone"
        row.update(state=state, change=_direction(key, a, b, comparable))
        if item.get("filled_from_template"):
            row.update(value=None, clause=None, quote=None, filled_from_template=True)
            row["place"].update(text=None, page=None)
            row["notes"].append(
                "not stated in the edition; filled from template, not source evidence"
            )
        if "quote_found" in item:
            row["quote_found"] = item["quote_found"]
        if "found_on_page" in item:
            found, claimed = item["found_on_page"], item.get("page")
            row["found_on_page"] = found
            if found is not None and found != claimed:
                row["notes"].append(
                    f"quote found on file page {found}; claimed file page {claimed}"
                )
            elif item.get("quote_found") is False:
                row["notes"].append(f"quote not found on claimed file page {claimed}")
        if not row["clause"]:
            row["notes"].append("clause not stated")
        if previous and previous[1].get("source") == "assumed":
            row["notes"].append("assumed until now")
        if current and item.get("source") == "assumed":
            row["notes"].append("assumed in new edition")
        rows.append(row)
    return rows


_CLAUSE = re.compile(r"^\s*(?:clause\s+)?(\d+(?:\.\d+)+|\d+[.)])\s+", re.I)
_TIME = re.compile(
    r"\b(?:unlimited|continuous|\d+(?:\.\d+)?\s*(?:ms|milliseconds?|s|seconds?|min|minutes?|hours?|h))\b",
    re.I,
)


# One bounded decimal grammar shared by electrical endpoints and power factor.
# Decimal commas, signs and partial/malformed boundaries are conservatively omitted.
_NUMBER = r"(?:\d+(?:\.\d+)?|\.\d+)"
_UNIT = r"(?:Hz|p\.u\.|pu|%)"
_MEASUREMENT = re.compile(
    rf"(?<![\w.,+−±-])(?P<first>{_NUMBER})\s*(?P<first_unit>{_UNIT})?\s*"
    rf"(?:(?:to|[-–—])\s*(?P<second>{_NUMBER})\s*)?"
    rf"(?P<unit>{_UNIT})(?!\w)",
    re.I,
)
_POWER_FACTOR = re.compile(r"\b(?:cos\s*(?:phi|φ)|power factor)\b", re.I)
_QUANTITIES = {
    "distortion": re.compile(r"\b(?:THD|distortion|harmonic)\b", re.I),
    "voltage": re.compile(r"\bvoltage\b", re.I),
    "frequency": re.compile(r"\bfrequency\b", re.I),
}
_UNITS = {"distortion": {"%"}, "voltage": {"pu", "p.u.", "%"}, "frequency": {"hz"}}
_PF_VALUE = re.compile(
    rf"^\s*(?:(?:shall|must|be|is|at|of|minimum|not|less|than)\s+)*"
    rf"(?P<first>{_NUMBER})(?![\w.,])"
    rf"(?:\s+under.excited\s+to\s+(?P<second>{_NUMBER})(?![\w.,])\s+over.excited)?",
    re.I,
)


def _line_value(body):
    """Choose a quantity context, then parse only its explicitly bound endpoints.

    A single timed Hz/pu expression can identify its quantity without a name.
    Percent still requires named context. Recognized complete range separators
    are distinct from unsupported standalone signs or partial boundaries.
    """
    if re.search(r"±|\d\s*,\s*\d", body) or re.search(
        r"\bnominal\s+frequency\b", body, re.I
    ):
        return None
    measurements = list(_MEASUREMENT.finditer(body))
    # Mask only complete recognized measurements: their range separators are
    # valid, while any remaining numeric sign cannot be represented safely.
    remainder = _MEASUREMENT.sub(" ", body)
    if re.search(r"[+−-]\s*(?:\d|\.\d)", remainder):
        return None
    pf = _POWER_FACTOR.search(body)
    if pf:
        match = _PF_VALUE.match(body[pf.end() :])
        if match:
            if not match["second"] and re.search(r"\bto\b", body[pf.end() :], re.I):
                return None
            tokens = [match["first"]] + ([match["second"]] if match["second"] else [])
            return "power_factor", None, [float(Decimal(token)) for token in tokens]
        return None
    contexts = [key for key, pattern in _QUANTITIES.items() if pattern.search(body)]
    if len(contexts) > 1:
        return None  # More than one named quantity needs a shorter cited clause.
    context = contexts[0] if contexts else None
    if context != "distortion" and not _TIME.search(body):
        return None
    scope = body[_QUANTITIES[context].search(body).end() :] if context else body
    for match in _MEASUREMENT.finditer(scope):
        unit = match["unit"].lower()
        if match["first_unit"] and match["first_unit"].lower() != unit:
            continue
        group = context
        if group is None:
            if len(measurements) != 1 or unit not in {"hz", "pu", "p.u."}:
                continue
            group = "frequency" if unit == "hz" else "voltage"
        if unit not in _UNITS[group]:
            continue
        # Do not turn one end of an unsupported range into a scalar proposal.
        if re.match(r"\s*(?:to|[+−–—-])\s*(?=[.\d])", scope[match.end() :], re.I):
            return None
        tokens = [match["first"]] + ([match["second"]] if match["second"] else [])
        values = [float(Decimal(token)) for token in tokens]
        return (
            group,
            "Hz" if unit == "hz" else "pu" if unit in {"pu", "p.u."} else "%",
            values,
        )
    return None


def from_pages(pages, source):
    """Conservative line extraction, with file page numbers and explicit omissions."""
    candidates, left_out = [], []
    for page, text in enumerate(pages, 1):
        contents = bool(re.search(r"^\s*(?:table of )?contents\s*$", text, re.I | re.M))
        for raw in text.splitlines():
            line = normal(raw)
            if not line:
                continue
            clause = _CLAUSE.match(line)
            body = line[clause.end() :] if clause else line
            extracted = _line_value(body)
            if contents or not clause or not extracted or "..." in line:
                left_out.append(
                    {
                        "page": page,
                        "text": raw,
                        "reason": "not an explicit supported clause limit",
                    }
                )
                continue
            group, unit, interval = extracted
            item = {"clause": clause.group(1), "page": page, "quote": raw}
            row = _row(
                f"{group}:{page}:{len(candidates)}",
                group,
                interval[0] if len(interval) == 1 else interval,
                unit,
                item,
                source,
            )
            row.update(
                state="to_check",
                low=interval[0] if len(interval) > 1 else None,
                high=interval[1] if len(interval) > 1 else None,
            )
            candidates.append(row)
    return {"candidates": candidates, "left_out": left_out}


def edition(text):
    """Identify an edition from supplied first-page text without assuming adoption."""
    lines = [normal(line) for line in text.splitlines() if normal(line)]
    name = next(
        (
            line
            for line in lines
            if re.search(r"\b(?:code|regulation|standard)\b", line, re.I)
        ),
        None,
    )
    year = re.search(r"\b(?:19|20)\d{2}\b", name or "")
    if not year:
        year = next(
            (
                match
                for line in lines
                if re.search(r"\bedition\b", line, re.I)
                and (match := re.search(r"\b(?:19|20)\d{2}\b", line))
            ),
            None,
        )
    status = (
        "draft"
        if re.search(r"\bdraft\b", text, re.I)
        else (
            "in force"
            if re.search(r"\bin force\b", text, re.I)
            and not re.search(
                r"\bnot\s+(?:yet\s+)?in force\b|\bin force\s+(?:until|if|when)\b|\bwill\s+be\s+in force\b",
                text,
                re.I,
            )
            else None
        )
    )
    return {"name": name, "year": int(year.group()) if year else None, "status": status}
