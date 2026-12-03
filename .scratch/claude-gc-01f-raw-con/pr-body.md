Closes # (n/a): GC-01f slice 3 (`.scratch/grid-compliance/issues/01f-series-capacitor-solvers-writers.md`).

## Changes proposed in this Pull Request

The PSS/E RAW writer (v33, v35) and the .con writer now accept a campus with series capacitors, and the .con reader maps them back.

- `gridspine/handoff/raw_writer.py`:
  - A capacitor is a BRANCH record. Its R + jX is taken on its own `sn_mva` and rebased to SBASE, written to 10 decimals. The record is unrated (RATE 0, consistent with 2c's NaN loading), ST comes from `in_service`, and NAME (v35) is the capacitor's name. Its CKT is drawn from the line counter after every line, in impedance order, which is how `branch_keys` numbers it.
  - Each capacitor gets a bypass breaker: a BRANCH with R = 0 and X = `BYPASS_X_PU` = 1e-8. That is below THRSHZ (0.0001), so PSS/E solves it as a zero-impedance line (PSS/E Program Operation Manual, "Zero Impedance Lines"). Its CKT is the next one after every capacitor, and its ST is 1 only when the capacitor is already bypassed.
  - `cap_ids(net)` is the one source of the capacitor and bypass ids, for the .con writer and the reader.
  - Refused by name:
    - an asymmetric capacitor (via `SC.checked_pu`);
    - a capacitor with shunt fields, which a BRANCH record cannot carry;
    - a capacitor sharing its bus pair with a transformer (one circuit-id space per pair);
    - a CKT wider than two characters;
    - a CKT that differs from `branch_keys`.
- `gridspine/handoff/contingencies.py`: a capacitor's N-1 is written as `CLOSE BRANCH` on its bypass, never as an OPEN. An N-2 pair writes one statement per member, CLOSE or OPEN. The N-1 of a capacitor that is already out of service or bypassed is refused by name.
- `gridspine/ingest/contingency_list.py` (GC-03 reader): `CLOSE BRANCH` on a bypass maps back to the capacitor's N-1 row. Any other CLOSE, and any non-outage verb on a branch, stays `unsupported`.
- dyr: needs no change. A capacitor has no PSS/E dynamic model, and `_poc_ids` already refuses a plant connected through an impedance, by name; there is now a test for that.
- Tests: `tests/gridspine/test_raw_series_caps.py`. The campus refusal test drops its RAW line.

### GK A2 plan conditions

| Condition | Where it is met |
|---|---|
| S1: zero-impedance bypass, X nonzero and below THRSHZ, citation, parallel-path reasoning | `BYPASS_X_PU` docstring. `test_the_bypass_reactance_is_under_the_thrshz_the_file_writes` reads THRSHZ back from the written v35 GENERAL record; v33 writes none, so the test uses PSS/E's default. |
| S2: an asymmetric capacitor or one with shunt fields is refused; RATE 0; ST from in_service | `test_a_capacitor_a_branch_record_cannot_carry_is_refused_by_name` (3 cases), `test_a_capacitor_without_pandapowers_shunt_columns_is_written`, `test_the_capacitor_record_is_its_impedance_rebased_to_sbase` |
| S3: CKT namespace, transformer collision, overflow | `test_the_capacitor_and_bypass_circuits_follow_every_line_on_the_pair` (hand-written list; two lines on the pair, one written to-bus first), `…sharing_its_buses_with_a_transformer_is_refused_by_name`, `…wider_than_two_characters_is_refused_by_name`, `test_a_two_character_bypass_circuit_is_written` |
| S4: a forced mismatch with branch_keys | `test_a_capacitor_circuit_that_differs_from_branch_keys_is_refused_by_name` (monkeypatch) |
| S5: T1/T2/T6 at 1e-6 on whole vm/va arrays, v33 and v35, T4 by hand | `test_a_capacitor_net_read_back_from_the_raw_solves_as_pandapower[33/35]`, `…bypassed_capacitor_writes_its_bypass_closed_and_solves_as_the_bypass[33/35]`, `test_the_close_in_the_con_solves_as_the_capacitors_bypass`, `test_the_capacitor_record_keeps_ten_decimals` |
| S6: two caps write two CLOSEs; a dead cap's N-1 is refused | `test_a_pair_of_capacitors_writes_two_closes`, `test_a_dead_capacitors_n1_is_refused_by_name[out of service/bypassed]`, `test_a_pair_writes_a_close_for_a_capacitor_and_an_open_for_a_line` |
| S7: release note; the reader's CLOSE; unknown verbs still refused | `doc/release-notes.d/claude-gc-01f-raw-con.md`, `test_a_capacitors_n1_is_a_close_of_its_bypass_and_reads_back`, `test_the_reader_lists_any_other_close_and_an_unknown_verb_as_unsupported` (4 cases) |

Notes on the round trips:
- pandapower's `from_psse` is not installed in this environment (the existing case39 test skips), so the round trips go through the repo's `read_psse` into PyPSA.
- Lines are written to five decimals, the existing format and not this slice's concern. T1/T2 use a 20 kV net whose line R/X are exact at five decimals. The capacitor record's ten decimals have their own test, with an X that is not exact at five.
- A closed 1e-8 pu tie leaves a power-flow mismatch near 1e8 x eps, so the bypassed cases solve at PyPSA `x_tol=1e-6`; the solved voltages still agree to 2.4e-8 deg.

### Mutants (`scripts/coord/mutants.py`, against origin/master)

| Module | Target | Killed | Survivors |
|---|---|---|---|
| `gridspine/handoff/raw_writer.py` | `tests/gridspine/test_raw_series_caps.py` | 32/34 | 2 equivalent: `:284` `if caps.empty: return {}` and `:332` `if not ids: return []` → `if False`. Both are early returns whose fall-through yields the same empty result. |
| `gridspine/handoff/contingencies.py` | `tests/gridspine/test_raw_series_caps.py` | 10/10 | none |
| `gridspine/ingest/contingency_list.py` | `tests/gridspine/test_raw_series_caps.py` | 15/17 | 2, below |

The two reader survivors:
- `:374` `el.kind == "bypass"` → `!=` is killed by `tests/gridspine/test_contingency_list.py`.
- `:252` `el is None or el.kind != "branch"` → `el is None` is equivalent. A CLOSE re-read as OPEN parses only to `branch` or `unsupported`, since OPEN is no bus or machine verb. An `unsupported` one then reaches `_branch` with no bus and returns `unsupported` at `:374`, so the kind check only repeats it.

Earlier runs had more survivors, and each was killed by a new test:
- the `> _CKT_WIDTH` boundary;
- the optional shunt columns;
- the non-outage verb clause;
- the redundant cap guards (removed).

### Review

`mp-code-review` (Standards and Spec). Fixed in 6f749a8b:
- A malformed CLOSE, or one on a bus the net lacks, is now `unsupported`. Before the fix it raised an error and aborted the read.
- A capacitor still in service whose buses another closed switch joins is refused as already bypassed.
- A long capacitor name keeps the bypass's `~bypass` suffix.

Left as they are (nits):
- `SC._switched` and `_branch_element_id` are imported across modules. Both are existing helpers, reused rather than duplicated.
- `write_con` keys the branches more than once. This does not affect correctness.

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly.
- [x] The description is human-written and any AI-generated content is marked. (AI-generated: written by Claude Code.)

Skipped and risk:
- A line and a transformer on the same bus pair can both be CKT '1' in the RAW. This predates this slice: the counters are separate, and `branch_keys` refuses the duplicate only when both CKTs match. Capacitors on a transformer's pair are refused here.
- The RAW writer still silently skips non-capacitor impedances and bus-bus switches. That also predates this slice; the bypass branch stands in for a capacitor's own `~bypass` switch.
- A foreign .con that OPENs a capacitor's own CKT is read as that capacitor's N-1, which is a bypass.
- DGS, SEQ, PyPSA and EMT still refuse capacitors (slices 4–7).

Session: session_01G7qCuo5hYpqK88VNd5hTNp

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCuo5hYpqK88VNd5hTNp
