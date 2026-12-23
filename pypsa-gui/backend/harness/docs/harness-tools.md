# The harness tools

### Checked-answer contracts

`PYPSA_GUI_ANSWER_ASSURANCE_MODE=strict` withholds model prose/thinking and gates
publication through `assurance.py`; the default remains `disabled`. `pilot`
admits an explicit version-1 strict request. The chat's **Check answers** option
uses the shared harness when the server enables pilot
mode. Checking defaults off for new pilot chats and project bindings; strict
server mode requires it. A checked result is never spilled, so a long one is cut
for the model; `_assurance` is its first key, so the cut keeps the outcome and
evidence ids. Browser publication is armed before dispatch and refuses
an omitted/downgraded acknowledgement. Retries, edits and clarification choices
preserve checked policy, including a conservative history hint when an earlier
answer is unavailable. That hint is never approval. Read the
[pilot activation and rollback guide](../../../../.scratch/assistant-assurance/checked-opt-in-runbook.md).
The repeatable CI pilot evaluation runs 292 independent positive/adversarial cases
and rejects missing coverage or nonzero errors. `pixi run gui-pilot-evaluation`
writes a versioned report; optional live generation has fixed pre-send ceilings.
See the [evaluation runbook](../../../../.scratch/assistant-assurance/pilot-evaluation-runbook.md).
This finite-suite result does not confer production or independent domain approval.
Offline `review_calibration.py` prepares blind interpretation judgments and
reconciles two independently attested domain reviewers. Incomplete/disputed
labels and provider errors prevent complete measurement. Synthetic cases cannot
produce population error estimates; identity and sampling attestations require
external verification. See the [calibration and review guide](../../../../.scratch/assistant-assurance/calibration-runbook.md).
Shared scope and calculation modules own project/entity/window/metric constraints, required-slot dispositions, units,
formulas and coverage. Five bounded profiles support generator dispatch,
declared-basis generator costs, a linear network subset, StorageUnit dispatch
and declared-basis direct StorageUnit costs. A sixth, `carrier-energy/1`
(`carrier_calculations.py`), sums one exact carrier's generator energy, combined
peak and StorageUnit charge/discharge; it is opt-in (`calculations.OPT_IN_PROFILES`
run only when listed in `PYPSA_GUI_ANSWER_ASSURANCE_PROFILES`), excludes Links and
Stores and always discloses how many it excluded. `branch-loading/1` and
`network-loading/1` (`branch_calculations.py`, also opt-in) check one Line or
Transformer, or the whole network, against `loadflow_summary`'s LOPF definition:
P-only flow max(|p0|, |p1|) over rating·s_max_pu(t), overload above 1 + 1e-6. They
refuse whenever AC power-flow results exist. `ac-branch-loading/1`
(`ac_branch_calculations.py`, opt-in, AA-13) reads one Line or Transformer from the AC
flow's own results with the tab's `ac_pf` readers (apparent power; a branch with no q
recorded answers its rating only, its flow metrics `reactive_flow_unavailable`) over the
window's converged snapshots only. Any snapshot not
converged or unknown adds a **required warning slot** (`ac_pf_convergence`, disposition
`warning`), stored as the evidence's hidden `required_warnings` and put first in the
receipt's `result_slots` under policy "5" (policy "1" plus warnings, nothing else), so
`request_complete` stays false; warnings count toward the twenty slots and a request
that would overflow them is refused (`calculations.required_warnings`). `lost-load/1` (`lost_load_calculations.py`,
opt-in) rebuilds one Load's or the network's unserved energy, peak, weighted shed
hours and VoLL cost from the solve's own VoLL-slack capture, which every solve
claim wipes and rewrites beside the input fingerprints. Monte Carlo LOLE (and
the EH study's per-year LOLE) stays withheld: no per-sample series is retained.
`bus-price/1`, `generator-emissions/1`, `network-emissions/1` and `curtailment/1`
(opt-in, `price_calculations.py`, `emissions_calculations.py`,
`curtailment_calculations.py`, sharing `profile_common.py`) check one bus's
time-weighted price, generator CO2 over the time-varying efficiency with the cap's
dual as −mu, and curtailment of generators with a time-varying availability. An AC
power flow leaves the LP outputs in place (owner decision PF-SAVE-1: the flow's
values live only in `ac_pf_results`), so every profile still reads the LP after one.
`branch-losses/1` (opt-in, `losses_calculations.py`, assistant-assurance 10 S1b) is the
exception: like the loading profiles it refuses once a power-flow record exists
(`ac_pf_present`). It reads the LP's Line and Transformer `loss` frames and `loads_t.p`
through `services/results/losses.py:_validity_rows`, before the route's zero-fill. A member
that is incomplete, absent or misaligned anywhere in the horizon gives no figure, and its
state is the slot's reason. The network totals and the share of demand need every member
complete, and the share uses `derived.NEAR_ZERO` as its denominator guard.
`capacity/1` (opt-in) reports one named-class component's `*_nom_opt` and its
change, and says when it was built to its bound; `storage-cycles/1` divides window
discharge (store weights) by energy capacity, sharing the StorageUnit profile's
per-snapshot bounds helper; cyclic units are checked against their bounds only.
`tests/test_profile_registry.py` keeps every metric name to one module.
`system-cost-breakdown/1` (opt-in, `system_cost_calculations.py`, assistant-assurance 10 R3)
gives capex, opex and their sum for the network or one carrier, as `/results/cost_breakdown`
books them, from the component tables alone. Every figure needs the hand basis (extendable
capex plus all opex) to reproduce `n.objective` within `RESIDUAL_TOLERANCE` × max(1, |objective|).
A scaled objective, an objective constant, PCS/STATCOM, reserve or commercial terms, a MIP or
an unmodelled cost attribute withholds every figure with its own reason. Whole horizon only.
`renewable-share/1` (opt-in, `renewable_share_calculations.py`, assistant-assurance 10 R4)
gives `/results/renewable_fraction`'s share in percent, with its non-renewable energy and the
electricity used, for the network and an exact window. Membership is `renewable_fraction.classify`
by name; the arithmetic is the profile's own. A class it does not read (source or conversion
Links, clusters, unattributed or injecting sources, slacks) or a slack the solve removed withholds
every figure. Two shares compare in percentage points (`percentage_point_delta/1`) only.

`link-flow/1` (opt-in, `link_flow_calculations.py`, assistant-assurance 09 S4) gives one named
two-port Link's net energy in at bus0 (Σ w·p0) and out at bus1 (−Σ w·p1), the conversion loss
(in − out), the peak |p0| and its loading of `p_nom_opt`, on the generator weights over an exact
window. It reads `links_t.efficiency` where the Link has that column (a NaN there is missing data,
never the static value) and checks p1 = −η·p0 within `FLOW_TOLERANCE`. A bus2+ port or an
inconsistent flow withholds every figure. Reverse flow through a lossy Link, or an efficiency above 1
(a heat pump's COP), withholds the loss alone. A missing or non-positive `p_nom_opt` withholds the
loading alone.

`store-dispatch/1` (opt-in, `store_dispatch_calculations.py`, assistant-assurance 09 S5) gives one
named Store's charged, discharged and net energy, standing loss, peak charging and discharging power,
the energy at the window's end and the peak fill of `e_nom_opt`, on the store weights over an exact
window. It follows PyPSA 1.1.2's balance e[t] = (1 − sl)^w·e[t−1] − w·p[t] (p > 0 discharges), reads
`stores_t.standing_loss`, `e_min_pu` and `e_max_pu` where the Store has those columns (a NaN there is
missing data), and starts the window from e[a−1], from e[last] for a cyclic Store, or from
`e_initial` with no standing loss for a non-cyclic one. A standing loss outside [0, 1), a broken
balance or an energy outside its bounds withholds every figure. A negative energy under a standing
loss withholds the loss alone; a missing or non-positive `e_nom_opt` withholds the fill alone and
skips the bound check. The fill is not clamped.

`energy-balance/1` (opt-in) gives the Energy flow tab's totals (generation, served,
unserved, storage change and the unsplit remainder of export, losses and conversion),
gated by a per-bus balance; the tab's Source -> Via -> Destination rows are its own
attribution and stay withheld. `site-import/1` (opt-in) gives the Load shape tab's
grid import, peak import and export as that tab measures them, and the weighted hours at
the grid_import Link's p_nom_opt x p_max_pu; the tab's heatmap, week and monthly views stay
unchecked. `investment-case/1` (opt-in) rebuilds the post-tax equity and project NPV and IRR
from the stored report's cash rows at the rates it records, with the engine's timing; an IRR
only for one sign change, and every figure must match the report's headline. The report's own
staleness key is read outside the network lock before and after the read.
`investment-lcoe/1` (opt-in) rebuilds the engine's nominal and real LCOE from the per-year
generation and value the report retains (reports stored before that read
`lcoe_inputs_not_retained`; a case that says why it has no LCOE reads `lcoe_not_established`); payback, cover ratios and the solved PPA stay withheld.
`investment-lcoe/3` is what the chat asks for: its real LCOE is in the money of the base year (`investment-lcoe-real/2`),
and a report stored without a base year reads `lcoe_inputs_not_retained` there. `/1` and `/2` keep the earlier real LCOE,
in the money of the financial-close year, for answers saved before.
`copt-screening/1` (opt-in) reconvolves the COPT's two-state fleet in plain numpy on the
1 MW grid (strict LOLP, the engine's 1e-12 snap, generator weights, horizon totals) against a
residual it recomputes; profiled, period-varying, folded or off-grid fleets are refused.
`grid-readiness/1` (opt-in) checks the grid-readiness scorecard as the route reads it: a row
is checked when it declares the code's rule for its id and its stored value, judged by that
rule against its stored limit, gives its verdict; boundary disagreements are withheld, and
unknown, non-scalar and categorical rows are named. Only the counts are facts; the harness
writes one line per row.
`time-to-power/1` (opt-in) recomputes a data-centre project's time to power
(`services/dc_time_to_power.py`) from its saved network's grid-import stages and its stored
`dc_load` spec: calendar months from `project_start` to the stated `connection_date`, else
to the first model period energised above 0 MW while a phase is in service, a partial month
rounded up. Grid-delivered power only; a staged date is exact unless the preceding period
was partly energised with load in service, then it is a window from that period. A missing
input withholds the fact with its reason, never 0.
A checked request may add `chart` (or end with "; chart <series>, ..."): `services/checked_charts.py`
draws only per-snapshot series the request's evidence holds (generator `p`; StorageUnit `p_store`,
`p_dispatch`, `state_of_charge`; bus `marginal_price`; branch `p0`, `p1`, and `loading` from the branch
profile's own `utilisation_series`), every value as stored, and binds the PNG to the answer's receipt
(`receipt.chart`: series slots, the not-drawn list, the evidence id). The evidence is re-checked at render
time, and `verify_chart` re-extracts the dataset from the evidence on every download.
The dataset also names each evidence slot (`metrics`: metric, disposition, and the fact's formula_id and
unit, or the reason when not answered) and its `warnings`, the receipt's limitation lines
(`calculations.slot_warnings`), both read from the sealed record only. A chart stored without both keys
verifies as before. Evidence from another project is refused (`other_project`) before anything is drawn
or written. Table exports, reports and download headers carry no checked fact (AA05-A46-SCOPE-1).
A profile's definition hash (`calculations.definition_hash`, AA-10 S7) covers each metric's label,
unit and formula_id in order and `RENDERER_VERSION`, not formula code: a formula change bumps its
formula_id. New scoped evidence stores it as a hidden identity key (`records.IDENTITY_KEYS`, so the
public evidence shape is unchanged), the answer record and a checked chart's manifest store it, and
a chart reports the hash it was drawn under (`not recorded` before S7). `GET /answers/{id}` and its
export add `definition_changed` (`records.definition_changed`), compared and never recomputed into
the record; absent when the answer recorded no hash.
The storage profile validates separate charging/discharging power and the complete
predecessor state chain before calculating exact-window energy, peaks and final
stored energy. It uses storage duration weights and refuses cyclic units,
nonzero inflow/spill. The separate storage-cost profile uses objective weights
for discharge and end-of-snapshot holding expenditure, and an explicit allocation
of the annual installed-power charge. It excludes charging-electricity purchases,
revenues, overnight/FOM derivations, nonlinear costs and other storage models.
Missing cost basis,
unsupported components and quantities receive unavailable slots. Software renders
exact checked values; a model cannot replace them with narrative or its own numbers.

Live sessions retain at most two distinct checked run references for bounded
repeat/window/comparison follow-ups. Material cost ambiguity prompts a software
question with no provider call; only successfully checked results seed context.
Project/generation/selection changes, rewind, expiration or missing context
require a fresh explicit scope. Historical repeats keep their retained run.
A freshly recreated session can recover the same bounded scope from a private
owned checkpoint tied to its latest native approved history record. Recovery
revalidates every retained reference and admits one new browser generation;
subsequent generation changes retain the ordinary refusal. Imported histories,
gaps, source drift, unavailable checkpoints and unmatched anchors cannot resume
scope. Strict admission revokes the old checkpoint before execution; rewind
revokes it before dropping messages. Existing live history reads do not replace
context. Default/shadow modes do not recover checked context.
Queued corrections resolve their own checked scope; the previous utterance's
explicit scope is never forwarded to silently discard new constraints.

Immutable retained evidence and exact same-basis comparison IDs support replay
without rerunning a model. Optional qualitative interpretations need one bounded
read-only review; quantitative prose is withheld before review. The separately
opt-in effect adapter requires an exact confirmed static-input update contract,
durable ID reservation and independent input read-back. Live/uncertain writes
never silently retry. Supported navigation stays submitted until an issued,
current browser ACK arrives. Legacy version-1 ACKs certify a mounted view only.
Version-2 load-flow ACKs additionally require fetched/rendered matching source
binding and a current raw-data/input read-back; neither grants domain approval.
Site 3D (SC-07 S5b) is the one canvas view with an ACK: exactly
`{panel_id: "map", canvas_view: "site"}` and no other key, target
`{panel_id: "map", canvas_view: "site"}`. It is version 1: it certifies that
Site 3D is mounted, not which Site, scene revision or content it shows (its
`input_sha256` is the network fingerprint), and with no network open none is issued.
Authenticated JSON/ZIP exports and the
evidence card consume the same answer/receipt; existing PNG integrity is separate.

Profile rollback, effect rollback and bounded shadow observations live in the
shared harness. No new stream vocabulary or provider-specific guard path is used.
The actor-owned record store uses bounded cross-process transactions, but the live
project runtime still supports one application worker. These checks do not certify
all engineering domains, arbitrary request completeness or independent expert
approval. Unmapped strict tools fail closed: a checked turn runs only
`assurance.CHECKED_TOOLS`, and `tests/test_checked_results_dispositions.py` proves
every other catalogue tool is refused before its handler runs. Each result view
declares `checked_profiles` and a `checked_gap` (`services/result_views.py`; plan in
`.scratch/checked-results/audit.md`).

A checked turn's one effect, `update_component`, runs behind the same row-write
gate as an ordinary turn's (`harness/write_gate.py`, AA 49 item 1). The input
fingerprint `harness/effects.py` `execute` compares afterwards misses an edit
outside the model inputs and restores nothing, so the gate backs the network up,
diffs every path, and puts back a call that changed a path its contract did not
name: the operation records `failed` (`rolled_back_extra_edits`, with
`paths_extra`) and the call is refused (`capability_unsupported`) with the
network as it was. An unreadable diff rolls back too, and a call with no gate
note for its context is refused before its handler runs. Above the gate's backup
cap the write runs unstaged and only the fingerprint judges it; the module note
names that gap and the paths the diff does not see.
`tests/assurance_acceptance/test_p3_write_gate_checked_turn.py` pins it. Deployment remains opt-in. Read the
[implemented API and settings](../../../../.scratch/assistant-assurance/harness-contracts.md),
[implementation boundary](../../../../.scratch/assistant-assurance/implementation-status.md)
and [reliability design](../../../../.scratch/assistant-assurance/reliability-contract.md)
before extending adapters.

### Existing workflow controls

Read-tier tools exist only for the harness (catalogue banner "Harness"):
`ask_user` (a Choice card; the pick is the next user message, the turn does
not block; optional `multi_select`, a Markdown `detail`, and `intent`
`choice` or `plan_review`), `use_skill` (a skill's body on demand), `start_workflow`,
`advance_workflow`, `end_workflow` (the session's `{id, step}`; the current
step's body rides each turn as per-turn user content, after the context
block and outside the untrusted fence), `read_result` (pages a result that
was too large to show whole: `spill.py` keeps it under the app-data dir per
owner and session and gives the model a preview and a locator; never in a
checked turn, never for a tool with its own `offset`/`page`/`cursor`, whose
cut names that argument instead; a control tool, so every toolset view and
the OpenAI tool selection keep it). `use_toolset` changes the session's
catalogue view for the next model request, including within the same turn.
`set_goal`, `pause_goal`, `complete_goal` (issue 17) keep a goal with a round
budget on the session (default 5, ceiling 20); after a turn, `run_turn` runs
the next round itself on the same stream, as the user message `Continue toward
the goal (round n of N).` admitted through utterance admission (a queued
correction goes first). It stops when the turn showed a Choice card (the
user's answer is the next turn, then rounds go on), a declined or lapsed card
(paused), an error, a budget refusal, a task step needing review, a changed
admission generation or a checked turn (blocked), or when the rounds are used
up (paused). Only a person resumes, at `POST /api/chat/{id}/goal`, with fresh
rounds. `goal_state` frames carry it to the panel's goal strip, before the
`error` or `session_done` that closes the stream; the event log has
`goal/set`, `goal/round` and `goal/phase`.
These controls do not change project access or confirmation rules.

The workflow helpers in `services/workflow_tools.py` reuse existing services:
`project_readiness` checks prerequisites; `wait_for_job` waits locally for an
authorized queue job for at most 25 seconds and emits existing progress frames;
`get_study_evidence` returns bounded, filtered evidence and software-computed
counts before paging/status filtering, cached by project/run/config/source
fingerprints. Stale or active study results are unavailable. Source freshness
uses file timestamps and saved config, not a scientific validity certificate.
Simulation mode reads saved results and optional baseline comparisons.
Wide study rows are explicitly clipped, retaining counts and page cursors;
simulation comparisons expose saved headline deltas, with detailed tables
available through existing result tools.

`run_sensitivity_sweep` is execution-tier: one normal confirmation authorizes
1–4 new scenarios and their queued solves. It preflights all typed component
changes on isolated contexts, preserves the baseline and active binding, and
reuses solved cases only with matching provenance and canonical model inputs.
PyPSA's deterministic slack-control assignment is normalized in the fingerprint;
solver outputs are excluded. It refuses dirty/conflicting cases, rechecks saved
baseline files before writes, and reports partial failures without deleting work.
Investment-period weights participate in reuse checks; active case jobs are
returned through queue deduplication rather than reported as completed reuse.
It changes static parameters; existing time-series overrides remain in force.
Large preparations remain subject to the standard per-tool execution deadline.
The `project-refinement` skill teaches the whole sequence on demand.

All five workflow tools use the shared catalogue and dispatcher. They are
available to any tool-capable agent using this harness: Claude through the
Anthropic adapter, or a configured remote/local model through the compatible
adapter. A new agent adapter implements `protocol.LLMProvider`; it receives
the same neutral tool schemas and returns neutral tool-call events to the
existing turn loop. The tool handlers do not construct model clients. Toolset
views belong to each chat session, so one agent's selection does not change
another agent's view. Project eligibility, authentication, confirmations and
dispatch allowlists apply on every provider.

`tests/test_workflow_provider_parity.py` exercises all five tools through the
real Anthropic SDK adapter and compatible remote/local adapters with mocked
HTTP streams, real project/queue handlers and HiGHS solves. It checks streamed
arguments, tool-result IDs, continuation, confirmation denial and independent
session views without API credentials or spending. These transport tests do
not certify that an arbitrary endpoint/model supports tool calling.

### Single network experiment advancement

`advance_experiment` arms one prepared case and offers an ordinary call; it does
not execute it. The confirmed sensitivity/queue handler is wrapped by
`experiment_execution.py` with an owner/project/input-bound durable reservation,
attempt/time caps and no automatic resubmission. `refresh_experiment` requires
terminal job success, exact saved/solver input identities and intact run evidence
before returning the recorded objective. `cancel_experiment` stops advancement,
not jobs. Explicit case activation and native evidence export remain ordinary
tools. Strict checked policy stays unchanged. See the
[case contract](../../../../.scratch/live-voice/experiment-case-advancement.md).
