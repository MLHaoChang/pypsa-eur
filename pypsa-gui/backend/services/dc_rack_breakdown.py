"""DC 05b: the hall / PDU / rack breakdown of a phase's IT load, reported beside it.

Nothing here reaches the LP and no bus is added: the typed ``DcPhase.it_mw`` always
wins, and a derived figure more than ``MISMATCH_NOTE_ABOVE`` away from it is a note."""

from __future__ import annotations

from models.flex_archetypes import DataCentreLoadSpec
from services.dc_compute import MISMATCH_NOTE_ABOVE


def breakdown_rows(spec: DataCentreLoadSpec) -> list[dict]:
    """One row per phase that states a breakdown: racks, kW per rack (the breakdown's
    own, else the phase's ``rack_kw``), the IT MW they add up to and a mismatch note."""
    rows = []
    for k, (p, b) in enumerate(zip(spec.phases, spec.racks or [])):
        if b is None:
            continue
        racks = b.halls * b.pdus_per_hall * b.racks_per_pdu
        kw = b.kw_per_rack if b.kw_per_rack is not None else p.rack_kw
        derived = racks * kw / 1000.0 if kw else None
        note = None
        if derived is None:
            note = (
                f"Phase {k + 1}: no kW per rack, so the racks give no IT MW. "
                "Set kW per rack in the breakdown or on the phase."
            )
        elif abs(derived - p.it_mw) / p.it_mw > MISMATCH_NOTE_ABOVE:
            note = (
                f"Phase {k + 1}: the racks give {derived:g} MW IT. "
                f"The typed IT load, {p.it_mw:g} MW, is the one used."
            )
        rows.append(
            {
                "phase": k + 1,
                "halls": b.halls,
                "pdus_per_hall": b.pdus_per_hall,
                "racks_per_pdu": b.racks_per_pdu,
                "pdus": b.halls * b.pdus_per_hall,
                "racks": racks,
                "kw_per_rack": kw,
                "kw_per_pdu": kw * b.racks_per_pdu if kw else None,
                "kw_per_hall": kw * b.pdus_per_hall * b.racks_per_pdu if kw else None,
                "derived_it_mw": derived,
                "typed_it_mw": p.it_mw,
                "note": note,
            }
        )
    return rows


def _n(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def ledger_text(spec: DataCentreLoadSpec) -> str:
    parts = []
    for r in breakdown_rows(spec):
        kw = f"{r['kw_per_rack']:g} kW" if r["kw_per_rack"] else "no kW per rack"
        it = f" = {r['derived_it_mw']:g} MW" if r["derived_it_mw"] is not None else ""
        parts.append(
            f"phase {r['phase']}: {_n(r['halls'], 'hall')} × {_n(r['pdus_per_hall'], 'PDU')} × "
            f"{_n(r['racks_per_pdu'], 'rack')} × {kw}{it}"
        )
    return "; ".join(parts)
