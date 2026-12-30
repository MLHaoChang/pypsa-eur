"""
The study write-up, assembled from what was actually established.

`AdequacyReport` is deliberately narrow: the COPT screening and the sequential
MC are SIBLING payloads, not folded in, because each answers a question the
report does not ask and folding them would grow the one shape every consumer
parses (spec §4, recorded decision). That decision is right for the wire and
wrong for a client deliverable, where the whole point is to put the screening,
the proxy, the sampler and the firm-capacity convention side by side — and to
keep them distinguishable while doing it.

So this module fuses, and the fusion's entire job is to stop the fusion from
laundering anything:

* **Every section carries its own `engine` and `fidelity`**, READ from the
  payload where the engine states them rather than asserted here. A screening
  convolution and a sequential sampler must not end up as two numbers in one
  table with no label between them.
* **`required_disclosures`** are the sentences the prose must contain, derived
  from what is actually present — a met reserve margin is not a met
  reliability target, an unconverged MC mean is not a point value, a COPT
  figure is not comparable to a statutory standard.
* **`not_established`** is the negative space, stated. A report that silently
  omits "no Monte Carlo was run" reads as though LOLE was measured. The
  omission is the finding.
* **`evidence_gaps`** are the things that would undermine the whole document —
  a frozen demand profile, an island nothing can serve, a failure rate with no
  recorded source. A study resting on those is worthless, and the report says
  so itself rather than waiting to be asked.

It writes no prose. The caller narrates, and can only narrate what is here.
"""
from __future__ import annotations

from services import report_sections
from services.adequacy.scope_statements import statement_texts, warning_texts

# Section id → (what it is, what a reader must be told about its fidelity).
# The caveats are the routers' own sentences, condensed; they are the reason
# this module exists, so they live next to the assembly rather than in a
# prompt that a future edit can quietly drop.
_SECTION_CAVEATS: dict[str, str] = {
    "copt": (
        "screening only: an outage table, no storage, and of all grid limits "
        "only that of the marked link. Not comparable to a statutory standard"
    ),
    "adequacy": (
        "engine 'lp_proxy': a deterministic LP proxy for the enforced target, "
        "not a probabilistic result"
    ),
    "reserve_margin": (
        "a firm-capacity CONVENTION justified by its derating factors. A met "
        "margin is NOT a met reliability target"
    ),
    "mc": (
        "the only probabilistic estimate here: LOLE/EUE are SAMPLED, so the "
        "interval and the convergence flag travel with the mean"
    ),
    "frontier": (
        "one full capacity-expansion solve per target — a cost-of-reliability "
        "curve, not a plan"
    ),
    "coupling_loop": (
        "a plan driven to the target on the ENERGY lever (ENS cap); read the "
        "record's `basis` for what its hours are measured over"
    ),
    "margin_loop": (
        "a plan driven to the target on the FIRM-CAPACITY lever; read the "
        "record's `basis` for what its hours are measured over"
    ),
    "fmea_sweep": (
        "deterministic contingency screening — class B link outages and any "
        "class-C scenarios, each one LP solve"
    ),
}

# What a section is FOR, used to say what is missing when it has no data.
_SECTION_QUESTION: dict[str, str] = {
    "copt": "a zero-solve screening estimate of LOLE/EUE",
    "adequacy": "whether the enforced reliability target was met",
    "reserve_margin": "whether the firm-capacity standard was met",
    "mc": "a probabilistic LOLE/EUE with a confidence interval",
    "frontier": "what reliability costs across a range of standards",
    "coupling_loop": "the cheapest ENS cap that meets the target",
    "margin_loop": "the cheapest reserve margin that meets the target",
    "fmea_sweep": "which contingencies drive the risk",
}

# Fidelity labels for the sections whose payload does not state them. The
# engines that DO state them are read, never overridden.
_ASSUMED_PROVENANCE: dict[str, tuple[str, str]] = {
    "reserve_margin": ("lp_proxy", "deterministic_scenario"),
    "frontier": ("lp_proxy", "deterministic_scenario"),
    "coupling_loop": ("mc", "sequential_mc"),
    "margin_loop": ("mc", "sequential_mc"),
    "fmea_sweep": ("lp_proxy", "deterministic_scenario"),
}

# A loop carries TWO provenances and one tag cannot hold both: the verdict is
# MC-judged, and every cost and plan figure in its iterates is `lp_proxy`. In a
# document whose first disclosure is that those are not interchangeable, the
# section has to say so rather than wear the sampler's label over all of it.
# (Review note, PR #21.)
_MIXED_PROVENANCE: dict[str, str] = {
    "coupling_loop": (
        "MIXED: the target verdict is MC-judged (sequential_mc), but every "
        "cost and plan figure in the iterates is lp_proxy. Do not attribute "
        "the costs to the sampler"
    ),
    "margin_loop": (
        "MIXED: the target verdict is MC-judged (sequential_mc), but every "
        "cost and plan figure in the iterates is lp_proxy. Do not attribute "
        "the costs to the sampler"
    ),
}

SECTION_ORDER = (
    "adequacy", "reserve_margin", "mc", "copt",
    "frontier", "coupling_loop", "margin_loop", "fmea_sweep",
)


def _provenance(section: str, payload: dict) -> dict:
    """Engine + fidelity, read from the payload when the engine states them."""
    engine = payload.get("engine")
    fidelity = payload.get("fidelity")
    if not engine or not fidelity:
        result = payload.get("result")
        if isinstance(result, dict):
            engine = engine or result.get("engine")
            fidelity = fidelity or result.get("fidelity")
    assumed = _ASSUMED_PROVENANCE.get(section)
    if (not engine or not fidelity) and assumed:
        engine, fidelity = engine or assumed[0], fidelity or assumed[1]
    out = {"engine": engine, "fidelity": fidelity,
           "stated_by_engine": bool(payload.get("engine"))}
    mixed = _MIXED_PROVENANCE.get(section)
    if mixed:
        out["provenance_note"] = mixed
    return out


def _mc_disclosure(payload: dict) -> str | None:
    """
    The MC's own convergence, turned into a sentence the prose must carry.

    An unconverged mean presented as a point value is the single most
    quotable wrong number a reliability study can produce.
    """
    result = payload.get("result")
    metrics = (result or {}).get("metrics") if isinstance(result, dict) else None
    if not isinstance(metrics, dict):
        return None
    converged = metrics.get("converged")
    samples = metrics.get("n_samples")
    ci = metrics.get("lole_ci")
    if metrics.get("goal") is not None and isinstance(ci, (list, tuple)) and len(ci) == 2:
        # E4-32: drawn until the goal was decided; a miss has no upper end.
        ends = (f"above {ci[0]} h" if ci[1] is None else f"{ci[0]} to {ci[1]} h")
        decided = metrics["goal"].get("verdict") != "not_confident"
        return (
            f"the Monte-Carlo LOLE was drawn until the reliability goal "
            f"{'was decided' if decided else 'could not be decided further'}, "
            f"{samples} draws; quote its range ({ends} over the horizon) beside "
            "the mean" + ("" if decided else ", and never say whether the goal is met"))
    if converged is False:
        return (
            f"the Monte-Carlo LOLE did NOT converge in {samples} samples — "
            f"report it as an interval ({ci}), never as a point value")
    if converged is True:
        return (
            f"the Monte-Carlo LOLE converged in {samples} samples; quote its "
            f"interval ({ci}) beside the mean")
    return None


def _sections(read) -> list[dict]:
    """One row per reliability surface, present or absent, always labelled."""
    out = []
    for section in SECTION_ORDER:
        payload = read(section)
        empty = (not isinstance(payload, dict)
                 or payload.get("status") == "no_data")
        # A run that ended without an answer is evidence of none (E4-60).
        open_ = None if empty else _no_answer(payload)
        row = {
            "id": section,
            "question": _SECTION_QUESTION[section],
            "caveat": _SECTION_CAVEATS[section],
            "status": "no_data" if empty else "not_established" if open_ else "ok",
            "source_tool": f"get_adequacy_results('{section}')",
        }
        if empty:
            row["reason"] = (payload or {}).get("message") if isinstance(
                payload, dict) else "unavailable"
        else:
            row.update(_provenance(section, payload))
            row["payload"] = payload
            if open_:
                row["reason"] = open_
            if section == "copt" and (warned := warning_texts(payload.get("scope"))):
                row["caveat"] = f"{' '.join(warned)} Also: {row['caveat']}"
        out.append(row)
    return out


def _no_answer(payload: dict) -> str | None:
    """Why a run that ended says nothing on its question; None for an answer."""
    if payload.get("not_decided"):
        return str(payload["not_decided"])
    if payload.get("status") == "failed":
        # Not the raw error: it may hold a path or a key. The payload keeps it.
        return "The run failed. Run it again."
    return None


def _basis_disclosures(sections: list[dict]) -> list[str]:
    """
    What the loop hours are actually measured over — READ, never asserted.

    This module's own rule is to read provenance from the payload where the
    engine states it, and the loops state their `basis`: `resolve_time_basis`
    returns "hours_per_year" on a modelled year and "hours_per_horizon"
    otherwise. Hardcoding "horizon-basis, not h/yr" made a MANDATORY
    disclosure false on exactly the annual networks a client study uses —
    the defect the COPT's own time_basis fix closed one layer down ("Derived,
    not asserted … understating LOLE is the direction that gets a number
    compared to a 3 h/yr standard it has no relation to").
    """
    out: list[str] = []
    for section in sections:
        if section["id"] not in ("coupling_loop", "margin_loop"):
            continue
        if section["status"] != "ok":
            continue
        payload = section["payload"]
        basis = payload.get("basis")
        if basis is None and isinstance(payload.get("result"), dict):
            basis = payload["result"].get("basis")
        label = section["id"].replace("_", " ")
        if basis == "hours_per_year":
            out.append(
                f"The {label} target is in hours per YEAR (`basis`: "
                f"{basis}) — it is directly comparable to an h/yr standard.")
        elif basis:
            out.append(
                f"The {label} target is in hours per HORIZON (`basis`: "
                f"{basis}), NOT per year — convert before comparing it to a "
                f"statutory h/yr standard.")
        else:
            out.append(
                f"The {label} record states no `basis`, so do not compare its "
                f"hours to an h/yr standard without establishing one.")
    return out


def _engine_warnings(sections: list[dict]) -> list[str]:
    """
    The standing warnings the engines attach to their own results.

    `MC_WARNING_V1` (one weather realisation, no inter-annual variability),
    each loop's `LOOP_WARNING_V1` / `MARGIN_LOOP_WARNING_V1` ("m* is the
    cheapest margin this search VERIFIED, not the smallest that would pass"),
    the frontier's own — they ride on the payloads precisely so a consumer
    surfaces them. A module whose job is to force caveats into the prose that
    then drops the caveats the engines insist travel with their results is
    the one omission it cannot afford.
    """
    out: list[str] = []
    for section in sections:
        if section["status"] != "ok":
            continue
        payload = section["payload"]
        warning = payload.get("warning")
        if not warning and isinstance(payload.get("result"), dict):
            warning = payload["result"].get("warning")
        if warning:
            out.append(f"{section['id']} — the engine's own standing warning, "
                       f"which travels with this result: {warning}")
    return out


_ENGINE_NAMING = (
    "Name the engine and its fidelity beside every number — this document "
    "puts a screening convolution, an LP proxy and a sampler on one page, "
    "and they are not interchangeable.")

# (section, the sentence its presence requires) — the generic rule shape of
# `services/report_sections.py`; the decision report keeps its own set.
_PRESENT_RULES: tuple[tuple[str, str], ...] = (
    ("reserve_margin",
     "A met reserve margin is NOT a met reliability target: it is a "
     "convention justified by its derating factors."),
    ("copt",
     "The COPT figure is a screening estimate — storage-excluded, no line "
     "or link limit inside the site — and must not be compared to a "
     "statutory standard."),
    ("adequacy",
     "The target result is engine 'lp_proxy', a deterministic proxy "
     "rather than a probabilistic one."),
)


def _disclosures(sections: list[dict]) -> list[str]:
    """The sentences the narrative MUST contain, given what is present."""
    out = report_sections.disclosures(
        report_sections.present_ids(sections), _PRESENT_RULES,
        always=(_ENGINE_NAMING,))
    out += _basis_disclosures(sections)
    for section in sections:
        if section["id"] == "mc" and section["status"] == "ok":
            note = _mc_disclosure(section["payload"])
            if note:
                out.append(note.capitalize() + ".")
            # dc-expert 02: the run measured another solve than the COPT section's, or did not say which.
            if section["payload"].get("solve_note"):
                out.append(section["payload"]["solve_note"])
            elif section["payload"].get("left_out"):
                out.append(section["payload"]["left_out"]["text"])
        if section["id"] == "copt" and section["status"] == "ok":
            # Its fixed sentence above already says no storage and no limits.
            said = statement_texts(section["payload"].get("scope"), but=("no_limits", "storage"))
            if said:
                out.append("COPT screening: " + " ".join(said))
    out += _engine_warnings(sections)
    return out


def _not_established(sections: list[dict]) -> list[str]:
    """
    What this study did NOT answer. The omission is the finding. The generic
    status mapping (`report_sections.MISSING_STATUSES`) reads `no_data` and
    `not_established`, a run that ended without an answer.
    """
    return report_sections.not_established(sections, lambda s: (
        f"{s['question']} — not established ({s['id']} was never run "
        f"in this session)" if s["status"] == "no_data" else
        f"{s['question']}: not established by run “{s['id']}”. {s['reason']}"))


def _assets(count: int) -> str:
    return f"{count} asset{'' if count == 1 else 's'}"



def _evidence_gaps(n, health: dict | None) -> list[dict]:
    """
    Findings that undermine the document itself rather than one section.

    A reliability study resting on a frozen demand profile, an island nothing
    can serve, or a failure rate nobody can source is not a weaker study — it
    is a different document, and the reader has to be told before the numbers.
    """
    gaps: list[dict] = []
    from services.timeseries_qa import check_timeseries_quality
    from services.topology_analyzer import analyse_topology

    for issue in check_timeseries_quality(n):
        gaps.append({
            "kind": "input_data", "code": issue.code,
            "subject": f"{issue.component_class} {issue.name}".strip(),
            "detail": issue.message,
        })

    topology = analyse_topology(n)
    for island in topology["islands"]:
        if island["verdict"] in ("no_supply", "under_capacity"):
            gaps.append({
                "kind": "topology", "code": f"island_{island['verdict']}",
                "subject": f"island {island['id']}",
                "detail": island["reason"],
            })

    if health:
        counts = health.get("counts", {})
        # A value no engine reads carries no number here: a gap of its own.
        unused = sum(r.get("used") is False for r in health.get("unsourced") or [])
        if used := counts.get("unsourced", 0) - unused:
            gaps.append({
                "kind": "provenance", "code": "outage_rate_unsourced",
                "subject": _assets(used),
                "detail": (
                    f"{'has' if used == 1 else 'have'} an outage rate, rate basis or "
                    "repair time of "
                    f"{'its' if used == 1 else 'their'} own with no recorded source: every reliability number here "
                    "rests on them"),
            })
        if unused:
            gaps.append({
                "kind": "provenance", "code": "outage_data_not_used",
                "subject": _assets(unused),
                "detail": (
                    f"{'has' if unused == 1 else 'have'} a rate basis or a repair time "
                    f"of {'its own that is' if unused == 1 else 'their own that are'} not used. "
                    f"To use {'it' if unused == 1 else 'them'}, enter an outage rate too, and a "
                    "repair time above 0 h. The studies never use the repair time of a storage."),
            })
        if drifted := counts.get("drifted", 0):
            gaps.append({
                "kind": "provenance", "code": "outage_rate_drifted",
                "subject": _assets(drifted),
                "detail": (
                    f"{'has' if drifted == 1 else 'have'} a recorded outage rate, rate "
                    "basis or repair time that is not the value the study uses"),
            })
    return gaps


def build_study_report(n, read, *, campaign: dict | None = None,
                       health: dict | None = None) -> dict:
    """
    Assemble the write-up.

    `read(section)` returns one reliability surface — injected rather than
    imported so this module stays pure and the caller keeps ownership of the
    no_data mapping it already does.
    """
    sections = _sections(read)
    established = [s for s in sections if s["status"] == "ok"]
    return {
        "objective": (campaign or {}).get("objective"),
        "campaign": campaign,
        "sections": sections,
        "required_disclosures": _disclosures(sections),
        "not_established": _not_established(sections),
        "evidence_gaps": _evidence_gaps(n, health),
        "counts": {
            "sections_established": len(established),
            "sections_missing": len(sections) - len(established),
        },
        "writing_note": (
            "This is evidence, not prose. Narrate only from fields present "
            "here, carry every line of required_disclosures, and state "
            "not_established explicitly — a report that omits what it did not "
            "measure reads as though it measured it."
        ),
    }
