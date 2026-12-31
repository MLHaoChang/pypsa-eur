# Every engine input has a screen; texts in one place

Status: ready-for-agent
Blocked by: 13

Package D1 of `../plan.md`, step 2 of its order. Builder track: **Page frame**. Led by: page lead. Reviewed by: GK app, SP17.

Build order (files, slices, tests): `../orders/16-every-engine-input-has-a-screen-texts-in-one-place.md`; rules for all pages: `../page-orders.md`; tests the pages replace: `../tests-replaced.md`.

## What

A test that compares the inputs the engines read with the fields on the pages (NOTHING-LEFT-OUT-1). Texts of new pages in one place, English only for now (LANGUAGE-1). Every input says why it is asked and what happens if it is left (INPUT-PURPOSE-1); an input id has one editable place per mode.

## Done when

The test names the missing inputs of today; each later page package shortens the list to zero.

## From the review of all templates (31 December 2026)

- [ ] Bond's Wi, F80 and P80 change nothing: the 16 kWh/t is typed in (`eh_concentrator.py:47`). Either they give the energy per tonne or they aren't shown as inputs. The same for pressure and temperature of loop and store.
- [ ] "Why?" on every input says three things: why it is asked, what happens if it is left, where the default comes from and for which region (LIBRARY-FALLBACK-1).
- [ ] The connection agreement gets its three values without a screen: hours the operator may cut, compensation, the limit as a series.
- [ ] Point 4 of `.scratch/defaults-disagree/spec.md`: the inputs without a screen go on this task's list.

Size: no change of size.
