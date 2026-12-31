<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 77 Torsional bands: unread resonance, assumed names, plain name for the shaping toggle

Status: needs-triage; partly done (#3053), checked 2026-12-30; left: Several shaft-oscillation checks remain (follow-up points 2 to 5 and 10 to 12), including a mode outside the bands being judged against a power limit.
Review: GK A
Blocked by: none (DC 08 engine #2995 and UI #3006 are merged)
Size: S
Source: DC 08 (#2995, #3006) follow-ups, collected in the 2026-12-21 status sweep
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

Small gaps left after DC 08 (torsional bands feed the load-side shaping). Each is independent. Items 1 and 6-8 and
the test flake (9) are done in the `claude/dc08-torsional-flake-leftovers` PR; 2-5, 10, 11 and 12 are open.

1. **A resonance row with no series-resonance frequency (`f_er`) and no flag leaves `resonance_unread` unset.** The
   band is then read as if its resonance had been checked. A row with neither an `f_er` nor a flag must set
   `resonance_unread` true so the band reads "resonance not read", never a silent pass. **Done**, narrowed: a row
   the engine itself writes for "no resonance here" stays read (`ssti_uif.resonance_free`: the far-side `clear` row
   with a note, the same row held at `check` by a mode outside the scan band, and `not evaluated` for want of a series
   capacitor).
   (`gridspine/static/ssti_uif.py`, `gridspine/drivers/campus_study.py`, `services/solver/load_smoothing.py`.)
2. **`torsional_bands._valid` does not check the assumed names.** It requires `assumed` to be a list, not a list of
   known input names. An unknown or non-string entry passes, and a row can then carry an assumed input the UI cannot
   word. Check each entry against the set of names the engine can emit.
3. **An assumed mode is not named.** When a mode frequency is itself assumed (not read from the machine data), the
   row's `assumed` list does not say so, so the "(assumed ...)" wording of the pass or cut omits it. Add the mode to the
   assumed list and the sentence.
4. **The `torsional_shaping` toggle has no catalogue plain name.** The setting reads by its key in the UI and the
   chat. Add the plain name to the settings catalogue, as the sibling smoothing settings have.
5. **gridspine `bands[].note` text is unchanged.** The note still carries the engine wording. Make it a whole sentence
   in the band-reason words the UI uses (UX 57 wording in #3006), so the Expert table and the export read the same.
6. **`torsional_shaping` took "yes" and 1.** **Done**: a strict true or false. A stored block that holds anything
   else is kept as stored and refused by name with its value; it is never coerced.
7. **The sizing comparison read the smoothing run twice** (`routers/compare.py`), so the floors could come from one run
   and the torsional rows from another. **Done**: `load_smoothing_store.project_smoothing` gives both from one read.
8. **The load card's state view re-read the manifests** (`load_smoothing_view.state_view`), so a stale card could echo
   the ramp of a run stored after the one it judged. **Done**: one read of each manifest.
9. **Test flake** in `test_without_bands_or_with_shaping_off_the_controller_is_masters`. **Done**. `lfilter_zi` solves
   an ill-conditioned 4x4 system through OpenBLAS, whose kernel depends on the CPU; the band digest took one value with
   the AVX-512 kernels and another without them. The test now checks that start state against master's within the
   measured spread and then holds it to master's bits, so the digest compares the controller byte for byte.
10. **A torsional mode outside the scan band is judged on its power limit as if no resonance were near it.** The scan
    never looked at its complement. Rule (GK A (59) 6): a rule with a coverage gap stays `not_evaluated`; the fix is
    to cover the gap. It needs its own per-mode rule and wording, and touches rows with crossings too.
11. **Band-filter schedules differ by about 1e-8 MW between CPUs** (the cause of 9). When a schedule is applied it
    enters the network input fingerprint at full precision (`bess_roles.fingerprint_tags`, `workflow_tools`), so the
    same run regenerated on another CPU and applied again would read as changed inputs. Latent today:
    `apply_schedule_gated` has no caller outside the tests. Settle it before that path is wired. The run digest hashes
    inputs only and does not move.
12. **An invalid stored `torsional_shaping` cannot be repaired in the form when the campus has no torsional bands**: the
    toggle is hidden then, and its bad value keeps Save disabled (`LoadSettingsForm.tsx`). Needs a hand-edited
    marker, since a save always stores true or false. The card also shows a fixed sentence for the refusal: the API's
    409 now names the setting and its value, and the card could say the setting's plain name (UX review).

## Acceptance

- A band row with no `f_er` and no flag reads `resonance_unread` true (test; hand-mutate the default back, the test fails).
- `_valid` refuses an `assumed` entry outside the known names (test per refusal).
- An assumed mode appears in the row's `assumed` list and in its sentence (test).
- `torsional_shaping` has a plain catalogue name; the catalogue plain-name test covers it.
- `bands[].note` is one whole sentence; the existing band-table tests are updated, byte-equal when no bands exist.
- Release-note fragment. Templates byte-identical, state the before/after.

## Comments

GK A (66), 2026-12-22, plan verdict on items 1, 6-9 (verbatim; its "item 3" is 6 here, its "item 4" is 7 and 8):

> issue 77 item 1 plan (torsional flake plus DC 08 leftovers), GO with T1–T8. Record this GO and T1–T8 verbatim under ## Comments in the issue file before review (GK A (43)).
>
> Your question on (c): option 1. Keep (c) as it is here, because today's two triggers already read it as not unread, so this PR changes nothing for it. Record the out-of-band mode gap in issue 77 as its own item, citing GK A (59) 6: a rule with a coverage gap stays not_evaluated, and the fix is to cover the gap.
>
> T1 (flake, test only): patch the exact name the module looks up (the module's own `L.lfilter_zi` binding, not scipy's), through the test's monkeypatch. Assert the wrapper was called the expected number of times, so a code path that stops calling it fails. State the zi tolerance and derive it from the spread you measured across kernels (rel and abs), not a round number. The zi-argument mutant must be killed by the zi assertion itself, not by the digest.
> T2: the claim behind not using a closed-form zi is that stored band-filter outputs differ by about 1e-8 between CPU kernels. Grep whether any digest, fingerprint or freshness check hashes those outputs. If one does, a re-run on another runner reads as changed: list it in issue 77 as a follow-up. Not this PR.
> T3 (rule (a)): call grid_readiness._band_clear, or one shared helper both use. Never a second copy of the test (GK A (60) 4).
> T4 (rule (b)): key it on the NO_SERIES_CAP reason itself (code or exact engine note), not on the verdict "not evaluated" plus any note. A "not evaluated" row for another reason (missing data) stays unread. Show that the consumer keeps not_evaluated distinct from clear or pass, so a not-unread row is never counted as judged (GK A (59) 6). Add a test for each.
> T5 (refused shapes): one red-first test per shape you listed. Each test asserts unread=True and the reason, where the API returns one. The changed existing row (the "pass" verdict with no note) gets its new expectation plus the legitimate clear row beside it, as planned. Mutate each conjunct of the resonance-free rule alone (GK review-gk "mutate that guard, not a neighbour"). The end-to-end runs with and without a capacitor stay in.
> T6 (item 3, strict bool): a stored legacy "yes"/1 is refused by name, naming the value, on read. It is never coerced or rewritten on read (GK A (60) 1). Test it through the real settings read-back path, not only the validator.
> T7 (item 4, single manifest read): the test swaps the manifest between the two former reads (a reader that changes on its second call) and asserts both halves come from the first read.
> T8: mutants.py on ssti_uif.py and the touched parts of compare.py and load_smoothing_view.py, with survivors argued against every entry point (GK A (63) 1). One release-note fragment. SAGC-1.
