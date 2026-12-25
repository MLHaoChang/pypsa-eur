"""
U2 WP3 — the assumptions ledger seeded from IC's generic defaults pack.

Plan: docs/superpowers/plans/2026-10-05-guided-study-u2-engine-rewire.md §1
(rows 1-20 and 21-34), §6 (the pack as GS needs it), WP3.

`library.load_defaults()` reads the pack (U1 a) into the GS `Library` view,
so `seed_ledger` / `reseed_ledger` / `reset_rows` and the pack builder take it
unchanged. The seeded rows 1-20 equal the WP0 ledger (the vendored
`study_library`) row for row; rows 21-34 are the finance-engine inputs a
minimal single-owner case needs, each with its `engine_path` and the pack
rule as its provenance. U2 WP10 deleted the legacy library; the WP0 side of
each comparison is its frozen record (`fixtures/legacy_study_library.json`,
gate U2-S1 C8 a, written by the deleted loader at 14d0281f).
"""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from tests.golden import site_fixture as SF

DE, TOU = "de_industrial_illustrative", "tou_reference_illustrative"
NOW = datetime(2026, 10, 6, 12, 0, tzinfo=UTC)
FIELDS = ("key", "value", "unit", "basis", "currency_year", "range", "domain", "source",
          "source_year", "sensitivity_flag")
ROWS_21_34 = (
    "financial_close_year", "cod_year", "contingency_share",
    "escalation_tariff", "escalation_export", "escalation_opex", "escalation_capex",
    "escalation_fuel", "escalation_ppa", "inflation", "cost_of_equity_rule",
    "analysis_years_rule", "value_flows_template", "salvage_rule",
    "pv_degradation_pct_per_year", "tax_pack", "incentives_rule", "export_series")
DESCRIPTORS = ("inflation", "cost_of_equity_rule", "analysis_years_rule",
               "value_flows_template", "salvage_rule", "tax_pack", "incentives_rule",
               "export_series")
NETWORK_ONLY = ("battery_inverter_efficiency",
                "battery_storage_degradation_calendar_pct_per_year",
                "battery_storage_degradation_cycling_pct_per_cycle")


def _L():
    from services.study import library as L

    return L


def _LG():
    from services.study import ledger as LG

    return LG


def _Q():
    from services.study import questions as Q

    return Q.BESS_AT_SITE


def _intake(tariff_id=DE, **over):
    return {**SF.site_intake(), "tariff": {"tariff_id": tariff_id}, **over}


USER_TARIFF = {
    "tariff_id": "site_a_contract", "name": "Site A supply contract", "source": "user bill",
    "source_year": 2026, "currency": "EUR", "currency_year": 2020,
    "energy_bands": [{"label": "flat", "price_per_mwh": 120.0, "applies": {}}],
    "demand_charge": {"price_per_mw_per_period": 8000.0}, "export": {"price_per_mwh": 35.0}}


@pytest.fixture(scope="module")
def defaults():
    return _L().load_defaults()


@pytest.fixture(scope="module")
def wp0_defaults():
    # The WP0 ledger and seed tariffs were recorded on this pack (2020 money): the parity
    # reads it, not the live pin (money-year 01 moved the pin to 2025 money).
    from tests.golden.site_fixture import WP0_PACK_VERSION

    return _L().load_defaults(WP0_PACK_VERSION)


def _legacy():
    import json

    from tests.u2_targets import FIXTURES

    return json.loads((FIXTURES / "legacy_study_library.json").read_text(encoding="utf-8"))


def _pair(name, intake, defaults):
    from tests.u2_targets import legacy_ledger

    return legacy_ledger(name), _L().seed_ledger(_Q(), intake, defaults)


@pytest.mark.parametrize("name,intake", [("de", _intake(DE)), ("tou", _intake(TOU)),
                                         ("user", _intake(tariff={"custom": USER_TARIFF}))],
                         ids=["de", "tou", "user"])
def test_rows_1_to_20_equal_the_wp0_ledger_row_for_row(wp0_defaults, name, intake):
    legacy, pack = _pair(name, intake, wp0_defaults)
    n = len(legacy.rows)
    assert [r.key for r in pack.rows[:n]] == [r.key for r in legacy.rows]
    for a, b in zip(legacy.rows, pack.rows[:n]):
        for f in FIELDS:
            assert getattr(b, f) == getattr(a, f), (a.key, f, getattr(a, f), getattr(b, f))
        assert (b.provenance, b.status, b.unavailable) == (a.provenance, a.status, a.unavailable)
        assert (b.label, b.technical_name) == (a.label, a.technical_name)
    assert pack.honesty_notes == legacy.honesty_notes


def test_the_pack_tariffs_are_the_wp0_seed_tariffs(wp0_defaults):
    legacy = _legacy()
    assert list(wp0_defaults.tariffs) == list(legacy["tariffs"])
    for tid, t in legacy["tariffs"].items():
        assert wp0_defaults.tariffs[tid].model_dump(mode="json") == t, tid
    assert wp0_defaults.default_tariff_id == legacy["default_tariff_id"]


def test_rows_21_to_34_follow_with_engine_paths_and_the_pack_rule_as_provenance(defaults):
    led = _L().seed_ledger(_Q(), _intake(DE), defaults)
    keys = [r.key for r in led.rows]
    assert keys[-len(ROWS_21_34):] == list(ROWS_21_34)
    rows = {r.key: r for r in led.rows}
    for key in ROWS_21_34:
        r = rows[key]
        assert r.engine_path, key
        assert (r.provenance, r.status, r.sensitivity_flag) == ("library", "default", False)
        assert r.source and r.source_year
    assert rows["financial_close_year"].value == SF.SITE_YEAR - 1
    assert rows["financial_close_year"].engine_path == "finance.financial_close"
    assert rows["cod_year"].value == SF.SITE_YEAR
    assert rows["contingency_share"].value == 0.0
    assert all(rows[f"escalation_{c}"].value == 0.0 for c in
               ("tariff", "export", "opex", "capex", "fuel", "ppa"))
    assert rows["escalation_tariff"].engine_path == "finance.escalation.tariff"
    assert rows["pv_degradation_pct_per_year"].value == 0.0
    # Gate U2-S1 C4: the pack carries none of these rules (Q7), so they are the
    # guided study's own, never attributed to the pack: the source names the
    # rule and its author, and says the pinned pack does not carry it (U2 WP8:
    # production seeds from the pack). The pack's stamp is never the source.
    from services.library.defaults_pack.loader import load_defaults_pack

    stamp = load_defaults_pack(_L().PACK_VERSION).stamp
    for key in ROWS_21_34:
        if key == "export_series":
            continue                                   # the tariff's own source
        rule = rows[key].help.rsplit("Guided-study rule ", 1)[1].rstrip(".")
        assert rows[key].source == (
            f"guided study rule {rule}; not in pack {defaults.version}"), key
        assert stamp not in rows[key].source and "generic_defaults@" not in rows[key].source
    assert "guided.salvage.annuity_pv_remaining_life" in rows["salvage_rule"].help
    assert rows["export_series"].source.startswith("Tariff ")
    assert rows["export_series"].engine_path == "commercial.export_price_ref"
    for key in DESCRIPTORS:
        assert rows[key].value is None and rows[key].unavailable == {"value": "rule_descriptor"}
    assert "export_cap_mw" not in rows            # row 34 only when the tariff states a cap


def test_the_export_cap_row_appears_when_the_tariff_states_one(defaults):
    tariff = {**USER_TARIFF, "export": {"price_per_mwh": 35.0, "cap_mw": 0.5}}
    rows = {r.key: r for r in _L().seed_ledger(
        _Q(), _intake(tariff={"custom": tariff}), defaults).rows}
    assert rows["export_cap_mw"].value == 0.5
    assert rows["export_cap_mw"].engine_path == "commercial.connection.export_cap_mw"


def test_every_row_names_the_engine_field_it_compiles_to(defaults):
    led = _L().seed_ledger(_Q(), _intake(DE), defaults)
    for r in led.rows:
        if r.key in NETWORK_ONLY:
            assert r.engine_path is None, r.key
        else:
            assert r.engine_path, r.key
    paths = {r.key: r.engine_path for r in led.rows}
    assert paths["demand_charge_price"] == "commercial.import_tariff.items[demand].periods[0].rate"
    assert paths["discount_rate"] == "solver_config.discount_rate"


@pytest.mark.parametrize("key", [*DESCRIPTORS, "financial_close_year", "cod_year"])
def test_rule_rows_cannot_be_typed_over(defaults, key):
    led = _L().seed_ledger(_Q(), _intake(DE), defaults)
    row = next(r for r in led.rows if r.key == key)
    with pytest.raises(_LG().LedgerEditError, match=key):
        _LG().apply_user_row(led, key, 1.0, unit=row.unit, changed_by="u1", changed_at=NOW)


def test_a_numeric_engine_row_is_editable_within_its_domain(defaults):
    led = _L().seed_ledger(_Q(), _intake(DE), defaults)
    led = _LG().apply_user_row(led, "escalation_tariff", 0.02, unit="per unit per year",
                               changed_by="u1", changed_at=NOW)
    assert next(r for r in led.rows if r.key == "escalation_tariff").value == 0.02
    with pytest.raises(_LG().LedgerEditError):
        _LG().apply_user_row(led, "contingency_share", -0.1, unit="share of capex",
                             changed_by="u1", changed_at=NOW)


def test_the_ledger_version_names_the_pack_version_and_hash(defaults):
    from services.library.defaults_pack.loader import load_defaults_pack

    pack = load_defaults_pack(_L().PACK_VERSION)
    led = _L().seed_ledger(_Q(), _intake(DE), defaults)
    assert led.ledger_version == f"generic-defaults {pack.version} {pack.hash[:12]}"
    assert defaults.version == led.ledger_version


def test_the_ledger_hash_keeps_its_shape_and_ignores_engine_paths(defaults):
    from services.study import packs

    led = _L().seed_ledger(_Q(), _intake(DE), defaults)
    stripped = led.model_copy(update={"rows": [r.model_copy(update={"engine_path": None})
                                               for r in led.rows]})
    assert packs.ledger_hash(led) == packs.ledger_hash(stripped)
    assert len(packs.ledger_hash(led)) == 16


def test_the_pack_tariff_row_is_illustrative_and_holds_the_badge(defaults):
    """
    BC-S2-1 on the flag (§6.2): the pack's illustrative tariff holds the
    study at screening even when its row is re-marked as the user's (an Expert
    re-import of the unchanged pack tariff, rule 5).
    """
    led = _L().seed_ledger(_Q(), _intake(DE), defaults)
    rows = []
    for r in led.rows:
        if r.sensitivity_flag and r.value is not None:
            r = r.model_copy(update={"status": "customised", "provenance": "user",
                                     "changed_at": NOW})
        if r.key == "tariff":
            r = r.model_copy(update={"provenance": "imported", "source": "pack tariff"})
        rows.append(r)
    m = _LG().maturity_from_ledger(led.model_copy(update={"rows": rows}), "uploaded")
    assert m.class_ == "screening"
    assert any(x.startswith("tariff: de_industrial_illustrative") for x in m.reasons), m.reasons


def test_the_rows_carry_the_packs_illustrative_flag(defaults):
    rows = {r.key: r for r in _L().seed_ledger(_Q(), _intake(DE), defaults).rows}
    assert rows["tariff"].illustrative is True and rows["demand_charge_price"].illustrative
    assert rows["battery_storage_eur_per_kwh"].illustrative is False
    assert rows["sizing_limit_connection_multiple"].illustrative is True


def test_horizon_and_replacements_read_the_pack_rules(defaults):
    led = _L().seed_ledger(_Q(), _intake(DE), defaults)
    assert _L().horizon_and_replacements(led, defaults) == (25, (10, 20))


def test_the_pack_builds_the_same_site_network(defaults):
    from services.study import packs

    from tests.u2_targets import legacy_ledger

    legacy_led = legacy_ledger("de")
    pack_led = _L().seed_ledger(_Q(), _intake(DE), defaults)
    a = packs.build_site_network(_intake(DE), legacy_led, "bess_pv_2h")
    b = packs.build_site_network(_intake(DE), pack_led, "bess_pv_2h", library=defaults)
    for comp in ("storage_units", "generators", "links"):
        cols = ["capital_cost", "fom_cost", "p_nom_max", "overnight_cost", "lifetime"]
        ga, gb = getattr(a, comp)[cols], getattr(b, comp)[cols]
        assert ga.equals(gb), comp
    assert a.links_t.marginal_cost.equals(b.links_t.marginal_cost)


# ── F1-B5's three ledger branches, on the pack-backed library ─────────────

def test_reset_clears_the_needs_attention_note(defaults):
    from services.study.packs import needs_attention_rows

    seeded = _L().seed_ledger(_Q(), _intake(DE), defaults)
    led = _LG().apply_user_row(seeded, "demand_charge_price", 8000.0, unit="EUR/MW/month",
                               changed_by="u1", changed_at=NOW)
    tou = _intake(TOU)
    again = _LG().reseed_ledger(led, _Q(), tou, defaults)
    note = "needs_attention:demand_charge_price:"
    assert any(n.startswith(note) for n in again.honesty_notes)
    back = _LG().reset_rows(again, ["demand_charge_price"], _Q(), tou, defaults)
    assert not any(n.startswith(note) for n in back.honesty_notes)
    assert needs_attention_rows(back) == []


def test_a_user_tariff_whose_source_says_illustrative_holds_the_badge(defaults):
    tariff = {**USER_TARIFF, "source": "Illustrative"}
    led = _L().seed_ledger(_Q(), _intake(tariff={"custom": tariff}), defaults)
    rows = [r.model_copy(update={"status": "customised", "provenance": "user",
                                 "changed_at": NOW})
            if r.sensitivity_flag and r.value is not None else r for r in led.rows]
    m = _LG().maturity_from_ledger(led.model_copy(update={"rows": rows}), "uploaded")
    assert m.class_ == "screening"
    assert m.reasons == ["tariff: site_a_contract (Illustrative, user)"]


def test_a_reseed_re_derives_a_supplied_tariffs_prices(defaults):
    seeded = _L().seed_ledger(_Q(), _intake(tariff={"custom": USER_TARIFF}), defaults)
    to_seed = _LG().reseed_ledger(seeded, _Q(), _intake(DE), defaults)
    row = next(r for r in to_seed.rows if r.key == "demand_charge_price")
    # the pack's DE demand charge: 9000 (2020 money) x 1.2573346011408 = 2025 money (money-year 01)
    assert (row.value, row.provenance, row.status) == (11316.0114102672, "library", "default")
    changed = {**USER_TARIFF, "demand_charge": {"price_per_mw_per_period": 9100.0}}
    again = _LG().reseed_ledger(seeded, _Q(), _intake(tariff={"custom": changed}), defaults)
    assert next(r for r in again.rows if r.key == "demand_charge_price").value == 9100.0
    assert not any(n.startswith("needs_attention:") for n in again.honesty_notes)




@pytest.fixture()
def _uncached():
    _L()._load_defaults.cache_clear()
    yield
    _L()._load_defaults.cache_clear()  # never leave a patched pack in the cache


def _row(**update):
    from services.library.defaults_pack.loader import load_defaults_pack

    return load_defaults_pack(_L().PACK_VERSION).cost_values[0].model_copy(update=update)


def test_the_defaults_are_read_from_the_pinned_pack_never_the_newest(monkeypatch, _uncached):
    """
    Coordinating session, 2026-10-08: the report states the defaults it used,
    so the pack version is an input. A newer vendored pack (IC's 2026-10-07
    adds campus equipment) is not read until U2 bumps the pin.
    """
    from services.library.defaults_pack import loader

    real, asked = loader.load_defaults_pack, []

    def spy(version=None):
        asked.append(version)
        return real(version)

    monkeypatch.setattr(loader, "load_defaults_pack", spy)
    lib = _L().load_defaults()
    assert asked == [_L().PACK_VERSION] == ["2026-10-26"]
    assert lib.version.startswith(f"generic-defaults {_L().PACK_VERSION} ")


def test_an_unmapped_pack_row_is_refused_whatever_its_technology():
    """The tripwire stays strict: a battery row and a campus row are both refused."""
    from services.library.defaults_pack.loader import load_defaults_pack

    pack = load_defaults_pack(_L().PACK_VERSION)
    for extra in (_row(key="battery.power.augmentation"),
                  _row(key="transformer.tx_33_11.overnight", technology="transformer",
                       part=None)):
        bumped = pack.model_copy(update={"cost_values": [*pack.cost_values, extra]})
        assert _L().unmapped_pack_rows(bumped) == [extra.key]
        with pytest.raises(_L().LibraryError, match=extra.key.replace(".", r"\.")):
            _L()._pack_technology(bumped, 2020)



#: A version after the pin, for the tripwire's synthetic "newer" packs.
_AFTER_PIN = "2026-10-27"

#: The fields of a pack cost row the guided ledger reads (`library._pack_technology`).
_READ_ROW_FIELDS = ("value", "unit", "original_value", "original_unit", "conversion_factor",
                    "basis", "price_basis", "currency", "currency_year", "range", "domain",
                    "projection_year", "illustrative", "derived", "note", "source",
                    "source_year", "source_url")
#: The pack finance fields the guided study uses (`library._load_defaults` and its
#: readers). `*_source`, `seed_library` and `degradation` are copied into the
#: library view but read by nothing downstream: a reworded citation is no input.
_READ_FINANCE_FIELDS = ("currency", "currency_year", "basis", "perspective", "discount_rate",
                        "sizing_limit", "horizon_rule", "replacement_rules")


def _dump(x):
    return x.model_dump(mode="json") if hasattr(x, "model_dump") else (
        [_dump(v) for v in x] if isinstance(x, (list, tuple)) else x)


def _named_only() -> list[str]:
    """
    The rows `_PACK_ROWS_NOT_SEEDED` names, of a technology the study seeds nothing of.
    Both lists are the seeding code's own (`library._pack_technology` seeds
    `_PACK_TECH_ROWS`), so a row the study starts to seed is compared by itself. A
    named row of a seeded technology (the battery's upkeep) is not among them.
    """
    L = _L()
    seeded = {k.split(".")[0] for k, _ in L._PACK_TECH_ROWS}
    return sorted(k for k in L._PACK_ROWS_NOT_SEEDED if k.split(".")[0] not in seeded)


def _row_changes(old, new, keys) -> list[str]:
    """Each compared field of the rows `keys` that differs, old and new value; a missing row."""
    changes: list[str] = []
    for key in keys:
        if key not in new:
            changes.append(f"{key}: missing")
            continue
        a, b = old[key].model_dump(mode="json"), new[key].model_dump(mode="json")
        changes += [f"{key}.{f}: {a.get(f)!r} -> {b.get(f)!r}"
                    for f in _READ_ROW_FIELDS if a.get(f) != b.get(f)]
    return changes


def _named_only_changes(pinned, newer) -> list[str]:
    """What `newer` changes in the rows the study names and does not use: printed, never a blocker."""
    old, new = ({v.key: v for v in p.cost_values} for p in (pinned, newer))
    return _row_changes(old, new, [k for k in _named_only() if k in new])


def _bump_changes(pinned, newer) -> tuple[list[str], list[str]]:
    """
    (what blocks `newer` against `pinned`, by key and field; the cost rows of
    `newer` the study neither seeds nor names). Compared field by field: the
    rows `_PACK_TECH_ROWS` seeds, the named rows of the same technologies, the
    pack tariffs (all of them reach the guided library) and the finance fields
    `_load_defaults` reads. A row the study only names (`_named_only`) must be
    there; its values reach no study
    (`test_no_value_of_a_row_the_study_only_names_reaches_its_defaults`).
    """
    L = _L()
    old = {v.key: v for v in pinned.cost_values}
    new = {v.key: v for v in newer.cost_values}
    read = [k for k, _ in L._PACK_TECH_ROWS] + sorted(L._PACK_ROWS_NOT_SEEDED)
    named_only = _named_only()
    changes = _row_changes(old, new, [k for k in read if k not in named_only])
    changes += [f"{k}: missing" for k in named_only if k not in new]
    for f in _READ_FINANCE_FIELDS:
        a, b = _dump(getattr(pinned.finance, f)), _dump(getattr(newer.finance, f))
        if a != b:
            changes.append(f"finance.{f}: {a!r} -> {b!r}")
    for tid in sorted(set(pinned.tariffs) | set(newer.tariffs)):
        if tid not in newer.tariffs:
            changes.append(f"tariff {tid}: missing")
        elif tid not in pinned.tariffs:
            changes.append(f"tariff {tid}: added (the guided library lists every pack tariff)")
        elif _dump(pinned.tariffs[tid]) != _dump(newer.tariffs[tid]):
            changes.append(f"tariff {tid}: changed")
    if pinned.default_tariff_id != newer.default_tariff_id:
        changes.append(f"default_tariff_id: {pinned.default_tariff_id!r} -> "
                       f"{newer.default_tariff_id!r}")
    return changes, sorted(set(new) - set(read))


def _bump_blocker(newest: str, pack, pinned=None) -> str | None:
    """
    The bump tripwire's message, or None when a newer vendored pack leaves
    everything the guided study READS as the pinned pack has it (a changed value of
    a row it does not read — e.g. a pack's campus equipment — never blocks).
    """
    from services.library.defaults_pack.loader import load_defaults_pack

    if newest <= _L().PACK_VERSION:
        return None
    pinned = pinned if pinned is not None else load_defaults_pack(_L().PACK_VERSION)
    changes, _unread = _bump_changes(pinned, pack)
    if not changes:
        return None
    return (f"defaults pack {newest} is vendored, newer than the guided study's pin "
            f"{_L().PACK_VERSION}, and changes the study's inputs ({len(changes)}: "
            f"{changes[:8]}). A newer pack changes what the study reads: bump U2's "
            f"services/study/library.PACK_VERSION deliberately and re-run the WP0 parity "
            f"(test_u2_pre_numbers_recorded.py, qa_decision_study.py).")


def test_a_newer_vendored_pack_is_noticed_before_the_pin_is_bumped():
    """
    The bump tripwire (redefined by the coordinating session, 2026-10-08 and
    2026-12-24): every vendored pack newer than the pin must leave what the
    guided study reads unchanged — the cost rows it seeds and the battery's
    upkeep (value, units, basis, price basis, currency year, range, ...), the
    pack tariffs and the finance fields — else fail here, by key and field, so a
    changed input is a conscious U2 bump with its parity re-run. A row the study
    only names must still be there; a change of its value passes and is printed,
    old and new, as are the rows it does not name.
    """
    from services.library.defaults_pack.loader import available_versions, load_defaults_pack

    pinned = load_defaults_pack(_L().PACK_VERSION)
    for version in available_versions():
        if version <= _L().PACK_VERSION:
            continue
        pack = load_defaults_pack(version)
        message = _bump_blocker(version, pack, pinned)
        assert message is None, message
        for change in _named_only_changes(pinned, pack):
            print(f"defaults pack {version}, a row the guided study does not use: {change}")
        _changes, unread = _bump_changes(pinned, pack)
        print(f"defaults pack {version}: {len(unread)} row(s) the guided study does not read "
              f"(first: {unread[:5]})")


def test_the_bump_tripwire_guards_only_what_the_study_reads():
    from services.library.defaults_pack.loader import load_defaults_pack

    pack = load_defaults_pack(_L().PACK_VERSION)
    newer = _AFTER_PIN
    # A campus row the study does not read passes (and is reported).
    campus = _row(key="transformer.tx_33_11.overnight", technology="transformer", part=None,
                  basis="lump")
    added = pack.model_copy(update={"cost_values": [*pack.cost_values, campus]})
    assert _bump_blocker(newer, added, pack) is None
    assert _bump_changes(pack, added)[1] == ["transformer.tx_33_11.overnight"]
    # A changed value of a mapped row fails, naming the key and the field.
    rows = [v.model_copy(update={"value": v.value * 1.1, "original_value": v.original_value * 1.1})
            if v.key == "battery.power.overnight" else v for v in pack.cost_values]
    message = _bump_blocker(newer, pack.model_copy(update={"cost_values": rows}), pack)
    assert message and newer in message and "battery.power.overnight.value" in message
    assert "PACK_VERSION" in message and "changes what the study reads" in message
    # A changed finance discount rate fails.
    dr = pack.finance.discount_rate.model_copy(update={"value": 0.08})
    fin = pack.finance.model_copy(update={"discount_rate": dr})
    message = _bump_blocker(newer, pack.model_copy(update={"finance": fin}), pack)
    assert message and "finance.discount_rate" in message
    # A dropped mapped row fails.
    rows = [v for v in pack.cost_values if v.key != "battery.energy.lifetime"]
    message = _bump_blocker(newer, pack.model_copy(update={"cost_values": rows}), pack)
    assert message and "battery.energy.lifetime: missing" in message
    # Unchanged, and the pin itself (refused at load by the strict loader).
    assert _bump_blocker(newer, pack, pack) is None
    assert _bump_blocker(_L().PACK_VERSION, added, pack) is None


def _changed(pack, keys):
    """`pack` with every compared field of the rows `keys` changed."""
    return pack.model_copy(update={"cost_values": [
        v.model_copy(update={f: _other(getattr(v, f)) for f in _READ_ROW_FIELDS})
        if v.key in keys else v for v in pack.cost_values]})


@pytest.mark.parametrize("key", ["battery.energy.fom_share", "solar-rooftop.investment.lifetime"])
def test_a_changed_row_of_a_technology_the_study_seeds_blocks_the_bump(key):
    """The battery's upkeep is named, not seeded, and stays compared."""
    from services.library.defaults_pack.loader import load_defaults_pack

    pack = load_defaults_pack(_L().PACK_VERSION)
    message = _bump_blocker(_AFTER_PIN, _changed(pack, {key}), pack)
    assert message and f"{key}.value:" in message


def test_a_row_the_study_only_names_may_change_but_not_disappear():
    from services.library.defaults_pack.loader import load_defaults_pack

    pack, key = load_defaults_pack(_L().PACK_VERSION), "transformer.tr_33_11_16.investment.overnight"
    assert key in _named_only()
    rows = [v.model_copy(update={"value": 592200.0}) if v.key == key else v for v in pack.cost_values]
    newer = pack.model_copy(update={"cost_values": rows})
    assert _bump_blocker(_AFTER_PIN, newer, pack) is None
    # Printed with the old and the new value.
    assert _named_only_changes(pack, newer) == [f"{key}.value: 857200.0 -> 592200.0"]
    gone = pack.model_copy(update={"cost_values": [v for v in rows if v.key != key]})
    message = _bump_blocker(_AFTER_PIN, gone, pack)
    assert message and f"{key}: missing" in message


def test_no_value_of_a_row_the_study_only_names_reaches_its_defaults(monkeypatch):
    """Why the tripwire lets them change: with all of them changed, the study's defaults are the same."""
    from services.study import compile as C

    L = _L()
    pack = C.load_defaults_pack(L.PACK_VERSION)

    def view(p):
        monkeypatch.setattr(C, "load_defaults_pack", lambda version=None: p)
        lib = L._load_defaults.__wrapped__(L.PACK_VERSION)
        ledger = L.seed_ledger(_Q(), _intake(DE), lib)
        return lib.technology, dict(lib.tariffs), dict(lib.finance), ledger.model_dump(mode="json")

    before = view(pack)
    changed = _changed(pack, set(_named_only()))
    assert len(_named_only_changes(pack, changed)) >= len(_named_only()) > 200
    assert view(changed) == before
    # The comparison sees a change: one seeded row.
    rows = [v.model_copy(update={"original_value": 99.0}) if v.key == "battery.power.lifetime" else v
            for v in pack.cost_values]
    assert view(pack.model_copy(update={"cost_values": rows})) != before


# ── gate U2-WP8a Y3: every compared field is pinned, one at a time ───────
#
# The oracle lists are written out HERE, not read from `_READ_ROW_FIELDS` /
# `_READ_FINANCE_FIELDS`: a field cut from the tripwire's list (the gate's
# mutations G4, G11) then still has its case below, and goes red. They are
# the fields `library._pack_technology` and `_load_defaults` read (gate
# note [N12]).
_ROW_FIELDS_READ = ("value", "unit", "original_value", "original_unit", "conversion_factor",
                    "basis", "price_basis", "currency", "currency_year", "range", "domain",
                    "projection_year", "illustrative", "derived", "note", "source",
                    "source_year", "source_url")
_FINANCE_FIELDS_READ = ("currency", "currency_year", "basis", "perspective", "discount_rate",
                        "sizing_limit", "horizon_rule", "replacement_rules")
#: Copied into the library view, read by nothing: a change never blocks.
_FINANCE_FIELDS_UNREAD = ("currency_year_source", "basis_source", "perspective_source",
                          "seed_library", "degradation")


def _other(v):
    """A different value of the same shape (no validation: `model_copy`)."""
    if isinstance(v, bool):
        return not v
    if isinstance(v, (int, float)):
        return v + 1
    if isinstance(v, str):
        return v + "_changed"
    if v is None:
        return "changed"
    if isinstance(v, date):
        return v + timedelta(days=1)
    if isinstance(v, (list, tuple)):
        return [*v, v[0]] if v else ["changed"]
    if isinstance(v, dict):
        return {**v, "changed": next(iter(v.values()), 1)}
    if hasattr(v, "model_dump"):
        dumped = v.model_dump()
        f = next((k for k, x in dumped.items() if x is not None
                  and not isinstance(x, (dict, list))), None) or next(iter(dumped))
        return v.model_copy(update={f: _other(getattr(v, f))})
    raise AssertionError(f"no change for {v!r}")


def _with(model, field):
    return model.model_copy(update={field: _other(getattr(model, field))})


@pytest.mark.parametrize("field", _ROW_FIELDS_READ)
def test_each_read_row_field_changed_alone_blocks_the_bump(field):
    from services.library.defaults_pack.loader import load_defaults_pack

    pack = load_defaults_pack(_L().PACK_VERSION)
    key = "battery.power.overnight"
    rows = [_with(v, field) if v.key == key else v for v in pack.cost_values]
    message = _bump_blocker(_AFTER_PIN, pack.model_copy(update={"cost_values": rows}), pack)
    assert message and f"{key}.{field}:" in message, (field, message)


@pytest.mark.parametrize("field", _FINANCE_FIELDS_READ)
def test_each_read_finance_field_changed_alone_blocks_the_bump(field):
    from services.library.defaults_pack.loader import load_defaults_pack

    pack = load_defaults_pack(_L().PACK_VERSION)
    newer = pack.model_copy(update={"finance": _with(pack.finance, field)})
    message = _bump_blocker(_AFTER_PIN, newer, pack)
    assert message and f"finance.{field}:" in message, (field, message)


@pytest.mark.parametrize("field", _FINANCE_FIELDS_UNREAD)
def test_an_unread_finance_field_changed_alone_passes(field):
    from services.library.defaults_pack.loader import load_defaults_pack

    pack = load_defaults_pack(_L().PACK_VERSION)
    newer = pack.model_copy(update={"finance": _with(pack.finance, field)})
    assert _bump_blocker(_AFTER_PIN, newer, pack) is None


def _tariff_fields():
    from services.library.defaults_pack.loader import load_defaults_pack

    pack = load_defaults_pack(_L().PACK_VERSION)
    t = pack.tariffs[pack.default_tariff_id]
    return [(part, f) for part in ("tariff", "meta")
            for f in type(getattr(t, part)).model_fields]


@pytest.mark.parametrize("part,field", _tariff_fields())
def test_each_tariff_field_changed_alone_blocks_the_bump(part, field):
    from services.library.defaults_pack.loader import load_defaults_pack

    pack = load_defaults_pack(_L().PACK_VERSION)
    tid = pack.default_tariff_id
    t = pack.tariffs[tid]
    tariffs = dict(pack.tariffs)
    if (part, field) == ("meta", "default"):
        # The pack has exactly one default: the flag moves to another tariff.
        other = next(k for k in tariffs if k != tid)
        tariffs[other] = tariffs[other].model_copy(update={
            "meta": tariffs[other].meta.model_copy(update={"default": True})})
    tariffs[tid] = t.model_copy(update={part: _with(getattr(t, part), field)})
    message = _bump_blocker(_AFTER_PIN, pack.model_copy(update={"tariffs": tariffs}), pack)
    assert message and f"tariff {tid}: changed" in message, (part, field, message)


def _non_default_tariffs():
    from services.library.defaults_pack.loader import load_defaults_pack

    pack = load_defaults_pack(_L().PACK_VERSION)
    return [tid for tid in pack.tariffs if tid != pack.default_tariff_id]


@pytest.mark.parametrize("part", ("tariff", "meta"))
@pytest.mark.parametrize("tid", _non_default_tariffs())
def test_a_change_to_any_pack_tariff_blocks_the_bump(tid, part):
    """
    Gate U2-WP8b O5b: the study lists EVERY pack tariff in its library, not
    only the default, so a change to a non-default one blocks the bump too.
    """
    from services.library.defaults_pack.loader import load_defaults_pack

    pack = load_defaults_pack(_L().PACK_VERSION)
    t = pack.tariffs[tid]
    model = getattr(t, part)
    field = next(f for f in type(model).model_fields if f != "default")
    tariffs = {**pack.tariffs, tid: t.model_copy(update={part: _with(model, field)})}
    message = _bump_blocker(_AFTER_PIN, pack.model_copy(update={"tariffs": tariffs}), pack)
    assert message and f"tariff {tid}: changed" in message, (tid, part, field, message)
