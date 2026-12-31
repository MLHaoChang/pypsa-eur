# 89 part 3: the initial charge reads in % of the capacity

Status: ready-for-agent

Task 89's point "The initial charge reads in % of the capacity and appears only where it counts" is open. It was
taken out of part 2 (the new battery's values) by the coordinator on 31 December 2026 and is built with the unit's
card in the new design (task 20), by another session.

## What exists

Branch `claude/initial-charge-in-percent`, head `e384d431419a9588ae72905e5401817e23846feb`, no PR. It holds part 2
plus a first, small version (the last commits of part 2 before "leaves this change" took it out again):

- `pypsa-gui/backend/services/asset_schema/fields.py` `charge_units(n, component, name)`: for an existing
  StorageUnit of fixed size and capacity above zero, unit "% of capacity", scale 100 / (p_nom × max_hours), a note.
- `routers/network.py` `get_asset_units`: adds it to `costs` (the per-asset unit and scale the card already reads).
- `frontend/src/hooks/useAssetSchema.ts` (takes the note), `layout/properties/AssetFields.tsx` (shows every note).
- Tests: `tests/test_new_unit_defaults.py` "the initial charge reads in percent ...", and
  `src/hooks/useAssetSchema.costs.test.tsx` "reads a storage unit's initial charge in % ...".

Its weakness, found by an independent review: the scale is the saved capacity's. Power or duration changed in the
same save as the % stores the charge against the OLD capacity. Do not ship that version.

## What to build (the UX reviewer's answer of 31 December 2026, in full)

1. Units the solve sizes, and units of size 0: keep the field, in MWh, with the reason under it. Do not hide it;
   the value counts in the solve.
   - sized by the solve: "In MWh, because the solve chooses this unit's size."
   - size 0: "In MWh, because this unit has no size yet."
2. Count the % from the power and duration that stand in the card now, not from the saved capacity. Show the
   result under the field, updated as the user types: "= 8 MWh of 16 MWh (power × duration)".
3. What stays when the size changes:
   - Power or duration changed in this card: the % stays as the user sees it and the MWh follow. Both are saved
     together. The line shows the new MWh before saving, so nothing changes silently.
   - Size changed elsewhere (assistant, table, file): the stored MWh stay and the card shows the new %. Above
     100 %: show it as it is, do not cut it, and say "More than this unit can hold. Enter at most 100 %."
   - Opening and saving the card without touching these fields writes the stored MWh back unchanged. Round only
     what is shown (33.3 %), never what is stored.
   - A fixed size becomes one the solve chooses, or the other way round: only the unit changes; the same charge,
     shown in MWh or in %.
4. Entry: 0 to 100; outside that "Enter a value from 0 to 100 %."
5. Help text: today's says "Ignored when the state of charge is cyclic", but the field is then hidden. New:
   "Energy in the store at the first snapshot, as a share of what it can hold." (MWh form: without the last part.)
   At the tick box: "Untick to enter an initial state of charge."
6. `validation_service._check_storage_cyclic_initial` warns with internal names about a value the user can no
   longer see. Suggested: "“X” ends at the charge it starts with, so its initial state of charge (8 MWh) is not
   used. To use it, untick “Cyclic state of charge”."
7. The Store card has the same kind of value (`e_initial`, of the energy capacity). Do the same there, or say in
   the PR why not.
8. Pictures with the PR, light only: a fixed size with the line below, a unit sized by the solve with its reason,
   and a value above 100 %.

## Acceptance tests

- Same save: a 10 MW, 4 h unit; in one card edit the duration is set to 2 h and the charge to 50 %; after the save
  the unit holds 10 MWh (50 % of 20), not 20 MWh (50 % of the old 40).
- Open and save a card untouched: the stored MWh are bit-equal before and after, also for 13.333333 of 40.
- Size changed by a file or the assistant: the stored MWh are unchanged and the card shows the new %; above 100 %
  the message shows and the value is not cut.
- A unit the solve sizes and a unit of size 0 show MWh with their reason.
- Entry of -1 and 101 is refused with the message of point 4.
- The column in the network, the tables below the canvas, files and the assistant keep MWh.

## Also open beside it

A new unit's initial charge is 0.5 MWh (the request schema's default; 1.25 % of a 10 MW, 4 h battery). It looks
meant as a half. It has no effect while cyclic is on, which is the start value. An owner's decision; it is in the
list `.scratch/defaults-disagree/list.md` on `claude/new-battery-four-hours`.
