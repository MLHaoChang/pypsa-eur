<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 25 A flat network's grid import ignores its energization schedule

Status: ready-for-agent
Size: S
Review: GK A
Source: condition S1 of issue 04 (GK A (67)); left out of #3080 on purpose

## What

On a staged network, #3080 counts an import at no more than the MW its connection is energized for in the period. On a single-period network the critical-load availability still counts the import at its full rating, even when `links_t["eh_energization_mw"]` holds a lower schedule. The availability, the firm floor and the derates then rest on capacity that is not connected.

## Fix and acceptance

- [ ] A flat network's import counts at no more than the least MW its schedule allows, in the mix, the RAM stage and the FMECA alike
- [ ] A flat network without a schedule keeps its figures (`tests/fixtures/flat_availability_pins.json`)
- [ ] `test_a_flat_network_leaves_its_schedule_unread` pins today's behaviour and is replaced by the new one

## Files

Paths are relative to `pypsa-gui/backend/`.

`services/adequacy/rbd.py` (`_PeriodView._in_service`, `_energized`), `services/adequacy/energization.py` (`energized_mw_by_period` keys a flat axis as `"all"`)
