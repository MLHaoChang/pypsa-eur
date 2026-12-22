<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 47 PSS/E system-event cases and channels

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 07, 26
Size: L
Wave: W4
Source: DC study-chain gap assessment (owner, 2026-12-03); owner decision DC-CHAIN-ADD-1
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Today the PSS/E pack tests plant compliance at the point of connection. A data-centre microgrid also needs system events. Add these event types to the script writer, each with its own dispatch-point case file:

- unit trip and BESS trip;
- load step and sub-second load playback (from 06 and 07);
- islanding by opening the connection branch;
- internal bus faults with clearing.

Add output channels for machine angle and speed, electrical and mechanical power, field voltage, bus frequency, and BESS P and Q.

## Acceptance

- Each event type produces a script that compiles (syntax test) and a case with its dispatch point
- Channel lists match the contract and appear in `manifest.json`
- A load-playback case reads the series from issue 07 and the file hash is in the manifest
- Existing battery cases are unchanged (golden test)
- Packs carry the chain fingerprint

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`gridspine/handoff/psspy_scripts.py` (`EVENT_CALLS`, `CHANNEL_CALLS`), `test_battery.py`, `psse_pack.py`

## Guided / Expert surfaces

- Guided: not shown; case list reaches Guided through issue 28
- Expert: event list and channel list in the case view

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

## Comments

GK A (65) plan GO for the slicing and PR1, 2026-12-22, conditions recorded verbatim:

> Q1 → (a), with D6. PR2 gets its own plan check against D9. PR3 is GK B's.
>
> D1 (bases, GK A (61) 3): a channel is converted to MW or Hz only on a base you can cite from public PSS/E documentation (API or Program Operation Manual: PELEC on SBASE, PMECH on MBASE, the bus frequency deviation in pu of the base frequency). A recalled base is not a conversion. Until it is cited, the channel is written in pu with "base unverified" in its contract row, and no MW column. Codes stay in UNVERIFIED as today. A wrong base scales a result by MBASE/SBASE silently, so pin each factor with a hand case where SBASE ≠ MBASE (you have 100 vs 25, keep it).
> D2 (targets bound to the RAW): every target (bus number, machine id, branch I/J/CKT, load id) is validated against the RAW the case runs on, using raw_writer's own numbering (branch_ids, bus numbers), never names. In PR1, where the RAW is not written yet, SystemCase carries IDs and a validator takes the ID sets. In PR2 a case whose target is missing from its dispatch point's RAW refuses by name. An islanding branch must be a branch that exists, with its CKT.
> D3 (load step semantics): the script states which load part it changes. load_chng_5 on PL after conl changes the constant-MVA part, so write the conl split the script uses, in the case row and the README. A step on a load that conl made 0 % constant-MVA is still a step of step_mw in constant MVA, and is said so. A load id that is not in the RAW refuses (D2).
> D4 (playback): it is a zero-order hold (PL set, then run to the next sample), stated in the README and the case row. Refuse samples spaced finer than the run's time step, or more than a stated cap of stops, so a long series never becomes a script that cannot finish (GK A (47) search-loop rule: tiny, huge, inf and NaN refuse promptly). delta_mw is relative to the dispatch point's load, and in PR2/PR3 the series must come from the same window and dispatch point as the RAW (the manifest binds both).
> D5 (fault): units, base kV and Zf are cited (D1 rule). duration_s > 0, T_EVENT + duration_s < t_end, and the clear_branch exists (D2). The fake-psspy test checks clear at exactly T_EVENT + duration and the branch trip at the same stop.
> D6 (Q1 (a) guard): check_script allows only open(join(HERE, <declared name>), 'r'). Refuse other modes ('w', 'a', 'r+', 'rb' unless you declare binary), undeclared names, '..', absolute paths, a computed name (anything but a string literal in the declared set), and a with-less open that is never closed, if your guard can't see the close. Each refusal gets a test. The declared inputs are the manifest's hashed files.
> D7 (no change to battery paths): test_golden_script_bytes and the existing battery tests stay byte-green. New EVENT_CALLS/CHANNEL_CALLS rows don't change any existing row's text (grep every old f-string form, GK A (51) 6).
> D8 (validation up front, GK A (61) 2): SystemCase refuses by name, naming case and field: an unknown kind, an unknown key, a bool as a number, NaN/inf, t_event ≤ 0, t_event ≥ t_end, an empty channel list, a duplicate channel name, and a channel kind that does not fit the element type (speed on a load).
> D9 (PR2 preview): one RAW per dispatch point, from the same apply_hour copy the campus RAW uses. system_cases and chain_fingerprint appear only when given (golden pins master's bytes). Any moved pin is recomputed by you on master and on the base (GK A (49) 2). The playback CSV's sha256 is in the manifest, and a read-back that checks it must not refuse packs master accepted.
> D10 (tests and mutants): your list plus: SBASE↔MBASE swapped, frequency 1+dev → dev, the PL sign, the clear time ±dt, the playback stops off by one sample, each D6 guard branch, and each D8 refusal. Run mutants.py on psse_system_cases.py and the touched part of psspy_scripts.py. List survivors and argue each against every entry point (GK A (63) 1, (59) 2). SAGC-1. One release-note fragment.
