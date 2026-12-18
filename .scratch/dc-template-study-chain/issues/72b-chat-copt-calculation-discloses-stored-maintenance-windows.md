<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 72b Chat COPT calculation discloses stored maintenance windows and common-cause groups

Status: done (#2869 merged)
Model tier: opus
Review: GK A + GK B
Blocked by: none
Size: M
Source: split from issue 72 PR 2d (GK B (102) found the first attempt changed the COPT run identity)
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

The chat `copt_calculations` source (`harness/copt_calculations.py`) convolves `ctx.network` and says nothing when the project of that `ctx` stores maintenance windows or common-cause groups, which `/copt` discloses in its assumptions rows. A first attempt put the note in the calculation's `raw`; the assurance record digests `raw` (`records.digest` → `source_sha256`, `run_key`), so saving windows changed the run identity. A disclosure never enters a digest (GK A (56) G1).

## Acceptance

- The chat COPT answer carries the same not-modelled rows as `/copt` for the same project (with groups, with windows, with neither), read from `getattr(ctx, "storage_dir", None)`, never the active context's.
- A test that saves windows between two `scoped_source` calls and asserts equal `source_sha256` and `run_key`, with the note still reaching `notes()`.
- Every stored digest and replay (`assurance_recovery`, `assurance_conversation` freeze) is byte-equal with no file stored.
- Needs a disclosure channel outside the digested raw; the design goes to GK A and GK B first.

## Comments

- 2026-12-18, plan: the note lives in a hidden evidence-record key `stored_inputs_notes` beside `raw`, never in it; `copt_calculations.notes(raw, stored)` reads it from the record (sent to GK A (59) and GK B (102)).
- GK B (102) plan GO with conditions:
  - G1. Identity: raw and `source_sha256` byte-equal. List every digest over the whole record (`seal()` envelope sha256 and MAC, evidence id, any dedup or "same evidence" compare in assurance_records, assurance_conversation, assurance_recovery); each is per-record integrity only or excludes the key. Test (b) also asserts a record captured with windows and one without have equal identity and dedup outcome, apart from the seal.
  - G2. Capture never fails because of the note: an unreadable groups or windows file gives the "cannot be read" sentence; any other exception gives no key and a log with exc_info. Both tested through real bad files.
  - G3. The note is captured with the record and replayed from it: a record read after the windows file changes shows its own note, never the live file's; a pre-72b record (no key) replays byte-equal.
  - G4. Hidden on every exit: `public()`, every route serving evidence or records, and the chat tool payload outside `notes()` carry the key nowhere or are listed. `public()` pinned byte-equal with and without notes.
  - G5. Test (a) runs the real chat path (`scoped_source` / `capture_scoped` and the assurance answer) and compares with the real /copt response.
  - G6. Mutants: drop the key write, swap ctx for the active context, drop `stored` in `notes()`, add the notes into raw (killed by the digest test).
- GK A (59) plan GO with conditions (verbatim):
  - K1 Every digest, not only source_sha256. List every hash or MAC that covers an evidence or record dict as a whole: assurance_records, assurance_conversation's freeze, assurance_recovery, any receipt or ledger hash. For each, show it excludes `stored_inputs_notes`, or pin it byte-equal with and without the key on a fixture with windows stored. Put the list in the PR body.
  - K2 A frozen record replays its own note. An answer re-rendered from a captured or frozen record uses the record's `stored_inputs_notes`. It never re-reads the live file, so a record shows the note it was captured with (GK B (101) item 1 / #2853). Test it: capture, save windows, re-render the old record, and expect the old note or none; a fresh capture shows the new note.
  - K3 Unreadable stored file: `stored_notes(ctx)` behaves exactly as /copt does for a malformed or unreadable common-cause or maintenance file. It never says "none stored" (GK A (48) G4-2), and a disclosure failure never fails the calculation or the capture. Add this case to test (a)'s parity matrix.
  - K4 Guard: an AST or grep test that `stored_inputs_notes` is read only by `copt_screen.notes` (the assurance.py:744 call). No verdict-making caller reads it (GK A (55) 1).
  - K5 Mutants on assurance_records.py's new lines and calculations.py's dispatch as well as copt_calculations.py. Test (c) must die under the active-context revert.
  - K6 `_cc_rows` is private to copt_endpoint. Either make it public (`cc_rows`) with /copt calling the same name, or import it with a comment. Either way it stays one function: test (a) proves parity, so no copy.
