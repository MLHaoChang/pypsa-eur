<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# P0, PR 1a (records) and PR 1b (store, readers), 22 December 2026

Branch `claude/integrated-design-records`. PR 1a is the records only. The plan, the reviewers' conditions and the unreviewed search code stay on `claude/integrated-design-p0` @e8eef065; `reliability.py`, `candidates.py` and `search.py` there still use the old names.

## Done in PR 1a

`services/integrated_design/contracts.py` and `tests/test_integrated_design_contracts.py`, changed to GK A2's 18 points (`p0-verdict-engine-2.md`):

| Point | In `contracts.py` | Test (starts with `test_`) |
|---|---|---|
| 1 | `DesignVersion.sizes`, `sizes_id` | `the_sizes_of_the_baseline_are_in_the_row_and_not_in_the_site` |
| 2 | `search_outcome`, `_offered_before`, `_closer` | `the_outcome_is_what_every_value_of_the_missing_prices_shows`, `a_baseline_that_only_breaks_a_limit_…`, `the_chosen_set_breaks_a_limit_only_when_every_set_does`, `without_an_answer_the_chosen_set_is_the_closest` |
| 3 | `Index._check_coverage`, `_at_worst` | `a_drawn_range_goes_beyond_its_value_on_the_bad_side` |
| 4 | `Result._check_steps`, `STEP_STATUSES` | `a_stored_result_has_its_steps_done`, `compliance_is_not_run_only_without_…` |
| 6 | `target_state`, `Index.held_back` (`LeftOut`), `Result._check_together` | `a_figure_held_back_decides_a_goal_only_where_it_cannot_change`, `a_share_judged_needs_the_load_flow_and_the_answer_has_it` |
| 7 | `NOT_SPLIT` | `causes_add_up_…` |
| 9 | `Result._check_row` | `a_unit_without_outage_data_is_not_one_that_never_fails` |
| 10 | `Evaluated.annual_parts`, `COST_PARTS` | `a_yearly_cost_is_the_sum_of_its_parts_and_says_whose_it_is` |
| 11 | `search_outcome`, `Result._check_confirmed` | `only_an_answer_needs_a_confirmation`, `the_confirmation_differs_…` |
| 18 | `Amount`, `Index.reference` | `a_share_of_a_contract_is_at_most_1_…`, `a_share_names_its_reference_…` |
| Lead: hours not judged | `Unjudged` | `what_was_not_judged_has_its_reason_and_what_it_adds` |
| Lead: no price | `Candidate.capex_eur`, `Evaluated.unpriced`, `_may_cost_less` | `a_sum_with_a_missing_price_says_so`, `proven_needs_every_set_that_may_cost_less` |
| 1, size of a unit | `DesignVersion.unit_sizes` | `the_size_of_a_unit_is_in_the_id_of_the_design` |
| 4, model absent or out of date | `Compliance.cause` | `compliance_is_not_run_only_without_a_usable_electrical_model` |
| 9, units of the baseline | `Baseline.no_outage_data` | `a_unit_of_the_baseline_without_outage_data_holds_every_set_back` |
| 19a, d | replaced by GK A2 (13) 1 below | |
| 19b | `Beside` with `BATTERY_HELP`; GK A2 (13) 2 below | `the_help_of_a_battery_never_reaches_a_goal` |
| 19c | `Control`, `Evaluated.controls` | `a_control_that_is_counted_is_a_requirement_of_the_design` |
| GK A2 (13) 1: each battery's treatment | `BatteryUse`, `Evaluated.batteries`, `Index.battery_matters`, `_check_batteries` | `a_design_says_how_each_of_its_batteries_is_treated`, `one_battery_can_be_held_and_another_count`, `a_battery_is_off_the_grid_exactly_without_a_connection`, `a_ups_is_the_battery_that_is_not_counted`, `a_battery_that_does_not_count_for_sure_has_its_reason`, `a_control_that_is_counted_…`, `a_figure_says_whether_a_battery_matters` |
| 2: the figure beside | `BATTERY_HELP`, `WITHOUT_CONTROL`, `_check_together` | `beside_stands_the_other_treatment_and_only_where_it_matters`, `the_baseline_and_the_answer_show_the_other_figure_where_it_matters` |
| 3: effects of known size | `Sized`, `Index.sized` | `an_effect_of_known_size_raises_the_bad_end`, `a_size_for_the_hours_is_none_for_the_energy` |
| 4: effects without a size | `NOT_MODELLED`, `Result.not_modelled` | `what_no_run_counts_is_named_in_every_result`, `a_stated_common_cause_is_counted_or_refuses_validated` |
| GK A2 (14) on 0bd2bdb0: every row counts the same outages; the confirmation shows the effects of known size of the chosen set | `Result._check_together`, `Result._check_confirmed` | `every_row_counts_the_same_outages`, `the_confirmation_shows_the_effects_of_known_size_of_the_chosen_set` |
| Second pass (17) on 198e88ad: 1 one confidence in every row; 2 an effect of known size of the site is in the answer; 3 one stated control; 4 long and short are all; 5 the docstring's list | `Result._check_together`, `Evaluated._check_figures`, module docstring | `a_drawn_figure_has_one_confidence_in_every_row`, `an_effect_of_known_size_that_the_site_has_is_also_in_the_answer`, `what_the_project_states_of_a_battery_is_the_same_in_every_row`, `long_and_short_interruptions_are_together_all` |
| 5: what blocks "validated" | `_check_validated`, `TimeBasis.same_all_year` | `validated_needs_the_goal_…`, `a_part_of_the_year_is_validated_only_when_nothing_changes_over_it`, `the_co2_of_the_site_needs_no_share_judged_to_be_validated` |
| 6: goal "lifetime cost" | `lifetime_cost_low`, `lifetime_cost_high`, `outage_cost`, `_ranges_overlap` | `a_set_whose_lifetime_cost_overlaps_the_answers_blocks_proven`, `the_baseline_has_no_lifetime_cost_as_a_difference`, `the_baseline_has_a_lifetime_cost_counted_like_the_others`, `a_lifetime_cost_…`, `the_confirmation_has_the_lifetime_cost_of_its_own_draws`, `a_cut_result_keeps_the_later_set_…` |
| Second pass (17) 1: a miss needs a range on the good side | `Index._check_coverage` | `a_drawn_range_goes_beyond_its_value_on_the_good_side_too` |
| 2: compliance in every period | `Result._check_compliance` | `compliance_passes_only_with_a_passed_check_in_each_period` |
| 3: the hours the model covers | `TimeBasis` | `yearly_figures_from_a_part_of_the_year_are_scaled` |
| 4: an exact figure on fresh draws | `Result._check_confirmed` | `an_exact_figure_is_the_same_in_the_confirmation` |
| 5: draws and confidence of the confirmation | `Result._check_confirmed` | `the_confirmation_has_no_fewer_draws_and_no_less_confidence` |
| 6: figures of one row | `Evaluated._check_figures` | `long_and_short_interruptions_…`, `energy_is_missing_exactly_when_hours_are_short`, `the_critical_load_is_no_shorter_than_all_load`, `an_exact_figure_is_compared_with_the_range_of_all_load`, `one_outage_of_all_load_can_hold_two_of_the_critical_load` |
| 7: small ones | `Check`, `Index._check_causes`, `Upgrade.of`, `Result._check_upgrade` | `a_check_does_not_fail_inside_its_limits`, `the_lowest_value_of_a_check_…`, `an_exact_figure_has_no_range_and_no_sampled_cause`, `every_field_refuses_…`, `a_baseline_without_figures_has_none_as_a_simulated_set` |
| Number of outages not judged until issue 04 | `NOT_YET_JUDGED` | `the_number_of_outages_is_not_judged_yet` |
| GK A2 (14) 1: a battery that is held gives no range | `Evaluated._check_batteries` | `only_an_unknown_connection_gives_an_exact_figure_a_range` |
| 2: the range spans both figures | `Evaluated._check_batteries` | `where_the_connection_is_unknown_the_range_spans_both_figures` |
| 3: an exact figure with something open | `Result._check_confirmed` | `an_exact_figure_with_something_open_may_change_inside_its_range`, `what_a_battery_does_may_change_only_with_what_was_open` |
| 4: a share of 1 with no failure seen | `Index._check_coverage` | `a_share_of_1_with_no_failure_seen_is_the_best_of_every_share` |
| Beside, also for shifted output | `Beside`, `Index.beside` | `a_figure_beside_never_decides` |

Earlier rules and where they are:

| Condition | In `contracts.py` | Test (starts with `test_`) |
|---|---|---|
| K1, K2, R2, e | `search_outcome`, `_offered_before`, `Result._check_upgrade` | `the_outcome_is_the_one_the_rows_show`, `proven_needs_every_cheaper_set_simulated`, `sets_are_left_out_only_above_a_named_limit` |
| K3, D13 | `cost_key` (cost to the cent, fewer units, names) | `the_sets_come_cheapest_first_and_once`, `equal_cost_…`, `a_set_costs_the_sum_of_its_units` |
| K4, R5 | `STEPS`, `Result.__post_init__` | `a_result_has_every_step_in_order`, `a_stored_result_has_its_steps_done` |
| K5, d | `_check_validated` | `validated_needs_…` |
| K6, R3 | `Index`: `draws` and a width, or `proof` | `no_shortfall_seen_is_not_zero` |
| K7, D3 | `Draws`, `Upgrade.confirmed`, `Upgrade.answer` | `the_answer_is_the_confirmation_on_fresh_draws` |
| K8, ISLAND-DATA-2 | `Index.covered`, `unjudged`; `COVERAGE` | `the_states_not_judged_are_inside_the_range`, `a_share_judged_that_is_not_known_…` |
| K9, f, R4 | `_once`, `scope`, `_check_row` | `one_figure_per_scope_and_period`, `a_row_has_a_figure_for_every_target_and_period` |
| K10, R12 | `Index._check_causes`, `Cause.sampled` | `causes_add_up_…` |
| K11 | `INDICES`, `IndexKind.rule` | `every_index_has_its_direction_…` |
| K12, K13, R1 | `SITE_INPUTS`, `SiteVersion`, `DesignVersion` | `a_site_version_names_every_input`, `a_row_has_its_own_design_id_…` |
| K14, R9, c | `Candidate` | `every_figure_of_a_candidate_has_its_source`, `a_failure_rate_says_what_it_is` |
| K15, a, b, R8 | `_build`, `_scalar`, `_finite` | `reading_fails_only_with_a_contract_error` (junk in one place per field) |
| R6, D6 | `Index.held_back` | `a_figure_held_back_decides_…` |
| R7, D7, D8 | `LimitCheck`, `Evaluated.fits`, `Upgrade.without_limits`, `Evaluated.dispatch` | `a_set_that_breaks_a_project_limit_…`, `a_set_that_cannot_serve_…` |
| R10, R11, C12, C14 | `KINDS`, `MINIMISE`, `currency`, `money_year`, `Pinned` | several |
| R13 | `MakeUp`, `Target.make_up` | `a_product_target_names_its_product_…` |
| Goal per scope | `Evaluated.target_states`, `Upgrade.curves` (one per target) | `each_scope_has_its_own_outcome` |
| HYBRID-GOAL-1 | `Target.share_of` | `a_share_says_what_it_is_a_share_of`, the template examples |
| App 2c | `cut`, `Cut` | `a_cut_result_keeps_…` |

**Choices the reviewers should see**
- `confirmed` exists only for an answer. Without one, the goal state is the search row's.
- A set with a unit without a price comes after all sets without one. The curve compares only sets that lack the same prices.
- With a share below 1 judged and no `unjudged`, a target reads "not decided" even when the whole range misses (K8 word for word).
- A lifetime-cost goal is "proven" only with every set simulated: the cost of a set left out is not known.
- With the cost of outages counted, the confirmation has its own lifetime cost from the fresh draws; the higher of the two high ends is compared with the low end of every other set.
- `connection_unknown`: the figure holds the battery and its range spans both figures, so only there has an exact figure with nothing open a range.
- Where an exact figure had something open, the load flow of the answer may change its value, its causes, whether a battery matters and the figures beside it, inside the range of the chosen row.
- A baseline that could not be worked out still has its row among the simulated sets, with no figure judged.
- A stated common cause: a figure of the goal counts it, or a unit of the answer has a common-cause group.
- `chosen` and `without_limits` are places in `simulated`, not copies of a row.
- The baseline row must equal the simulated set without upgrades, so it also carries the limit checks.
- `cut` trusts its count of cheaper sets; a reader can only check that count against the sets on offer.

## Done in PR 1b: store, readers, pins

`services/study_chain/record.py`, `services/study_chain/__init__.py`, `services/integrated_design/store.py`, `services/integrated_design/inputs.py`. Tests: `test_study_chain_design_group.py` (group), `test_integrated_design_store.py` (store), `test_integrated_design_inputs.py` (inputs), `test_integrated_design_routes.py` (routes).

| Condition (`.scratch/handoffs-2026-12-22/p0-verdict-app.md`) | In the code | Test (starts with `test_`) |
|---|---|---|
| 1a: a design run is invisible to the eight stages | `study_chain._without_design` | store: `a_design_run_is_invisible_to_the_eight_stages`; routes: `a_design_run_shows_in_no_study_step` |
| 1b: a group as an argument, the eight by default | `record.StageGroup`, `STUDY`, `DESIGN` | group: `no_stage_is_in_both_groups`, `a_group_refuses_the_stages_of_the_other`; store: `each_group_writes_only_its_own_stages` |
| 1c: the eight stages' records keep their bytes | `study_chain._write` | store: `the_records_of_the_eight_stages_keep_their_bytes`; group: `the_eight_steps_records_have_the_bytes_that_were_stored_before_the_design` (the digest comes from master's code) |
| 2a: a later run that failed | `store.store_result` (`made_from`), `store.read` | store: `a_later_run_that_failed_leaves_the_old_result_out_of_date`, `a_result_is_kept_only_beside_the_steps_it_was_made_from` |
| 2b: one reader, unreadable by name | `store.read`, `Result.from_dict`, `project_meta` | store: `a_design_that_does_not_fit_its_schema_is_unreadable`, `a_file_that_python_refuses_…`, `a_number_that_is_not_finite_raises_nowhere` |
| 2c: a cap, with the true numbers | `store.MOST_BYTES`, `contracts.cut` | store: `a_long_search_is_cut_and_keeps_its_true_numbers` |
| 2d: save, Save As, copy, export, import, other writers | same key as the chain | routes: all |
| 3a: outage inputs | `inputs.outage_inputs` | inputs: `each_outage_input_moves_the_digest` (one case per column) |
| 3a, second pass (17): the sizes a solve gave | `inputs.solved_sizes` | inputs: `a_solve_after_the_run_leaves_the_design_out_of_date`, `each_solved_size_moves_the_digest` |
| 3b: grid code, engine version | `inputs.grid_code`, `inputs.rules` | inputs: `the_grid_code_is_pinned_with_its_content`, `the_rules_…` |
| 3c: what the run read | `inputs.take` | inputs: `everything_is_taken_under_the_lock`, `a_run_has_the_settings_and_the_grid_code_that_are_pinned`, `an_edit_during_the_run_leaves_the_result_out_of_date`, `the_bytes_that_are_pinned_are_the_ones_copied` |
| 3d: the goal | `basis.DESIGN_CRITERIA`, `judged` | store: `the_goal_is_pinned_and_one_changed_during_the_run_is_refused` |
| 3e: unknown is never fresh, the read never waits | `record.evaluate`, `store._says_too_little`, `inputs.now` | store: `a_step_that_does_not_say_what_it_read_keeps_no_result`, `an_input_that_no_step_pinned_is_unknown`, `what_cannot_be_read_now_is_unknown_and_never_current`; inputs: `a_busy_project_starts_no_run_and_reads_unknown_at_once` |
| #3098 note 1: a missing key | `contracts._build` | contracts: `a_stored_result_that_lacks_a_field_is_refused` |
| note 2: another version first | `Result.from_dict`, `store.read` | contracts: `a_stored_result_of_another_schema_is_refused` |
| note 3: blank or doubled texts | `contracts._texts` | contracts: `the_texts_of_a_list_are_neither_blank_nor_doubled` |
| note 4: `stage` against the periods | `Result.__post_init__` | contracts: `a_candidate_is_bought_in_a_period_of_the_site` |

**Choices the reviewers should see**
- Every change of a field raises `SCHEMA_VERSION`: a result is read only with exactly the fields of its version.
- Version 3, for the design pages: `InputValue.source` has no default, so an engine that forgets it fails, and None says "not known"; `SWITCHGEAR` is the `Sized.id` of the shared switchgear; three ids of `NOT_MODELLED` apply only to some studies, each on its own. The record cannot know whether a line applies: that the engine names each one that does is for the tests of PR 2.
- Version 4, for the owner's decisions INPUT-ASSUMED-1 and ASSUMED-RANGE-1: `Check.assumed` has no default either, and None says "not known"; `Index.assumed_range` names the machines with an assumed good and bad case, and with a `cause` it decides no goal, whatever its range says. Its `good_only` (no default) names the machines without a published bad case, whatever the cause; such a figure reaches no goal and shows no set better than another. The causes are the words of `adequacy.assumed_ranges.Bracket.cause` (#3211). A machine is its component and its name in the network; a unit on offer is its candidate id. The record cannot know which machines of the site have assumed data: that none is left out is for the tests of PR 2.
- The rule stamp is a digest of the compiled code of the reliability engine (`inputs.RULE_MODULES`, and `RULE_HELPERS` for what it uses of larger modules). Comments and moved functions change nothing; a docstring or a new Python version does (GK A2 (14): fine). A test reads the engine's imports, so a new module fails it until it is listed, or named with the reason it changes no figure. The modules of PR 2 join the list. The grid-check engine is not in it.
- The settings are pinned from the open project, without those at their default, not as the file `solver_config.json`: a first save would create that file and change nothing.
- A blank cell, NaN and False are no input, because saving a network fills columns with them. 0 is one.
- An input that the result shows with another value than now makes it out of date, also when no pin moved.
- The cap is 300 kB for the result as it stands in the file, not a number of sets: a row takes 2 to 7 kB. Only simulated sets are cut, never below four, so it is an aim and no hard limit.
- A project that is not open reads "unknown", or "out of date" when a file or the grid code has changed.

**For PR 2:** `Now.inputs` (what changed, with the old and the new value) is filled by the engine that chooses which inputs a result shows; `take` and `now` do not know them. A run reads the network, the settings, the grid code and the files of `take` and nothing else of the project. Until PR 2 fills `Now.inputs`, every stored design reads "unknown" at best.

The same gap in today's reliability step is issue 84 of `.scratch/dc-template-study-chain/`.

## Table for the PR body (ALL-TEMPLATES-1)

Records: all nine shipped templates have an example that is stored and read back (`test_the_records_hold_an_example_of_every_shipped_template`). Running a design on any of them is missing until PR 2.

## Package G

Answered on 22 December: `type`; `absent` with `Absent(part, reason)` and the names in `contracts.PARTS`; `Product` with `bought_in_counts`; goals as `Target` with `share_of` and `make_up`; `heat` as a subject. No objection so far.

## Arrived on 22 December, for PR 1b

- Security (14) reviews PR 1b. A file nested very deep makes `json.loads` raise RecursionError, which is not a ValueError.
- UX (66): the 22 conditions in `p0-conditions.md` on `claude/integrated-design-p0` stand; keep that file. Sets that break a project rule have no GO on the page until they are drawn.

## For PR 3 (page), from UX (67) on 22 December

- `NOT_MODELLED` stands right beside the word "Validated" as visible muted text, not a tooltip and not folded, with the same words in the report. Lead-in: "Not covered by this result:". The items have no full stop.
- UX (68): the example of a storm is wrong where the entered grid outage rate already includes storms. Use "Events that the failure data do not include, such as a flood on the site", if GK GridSpine agrees. Pictures of the list beside "Validated" in Guided and Expert, one of them dark, and one with a stated common cause.
- Security is now (15), session_01G7qCujAQDSLirD9kF13t6G; GK GridSpine (10), session_01G7qCukigTbf5qMiHJFbkrA; UX (67), session_01G7qCujmycTjSmrzEcewJDk.

## For PR 2 (engine, flow, job)

- Issue 31 (a battery at the grid connection, a PR of its own) merges before PR 2.
- GK GridSpine (10): "A breaker or its relay fails to clear a fault" (0.01 per demand, one relay and breaker chain) is one `Sized` line. A trip without a fault (`protection_spurious_trip` in `bop.py`, 0.05 a year, 2 h, for the source bus) becomes an outage state of the bus or a `Sized` line. The 0.1 h a year is the time the bus is out; it equals the hours short only where the load hangs on that one bus. A run that does neither names it in `left_out`.
- GK A2 (14): an outage of a feeder or transformer in front of the critical load counts in "all load" too, from the same draws; an engine that cannot do that stores "all load" as not judged.
- The engine holds the battery unless the project states a control, and shows its help as `Beside` (`BATTERY_HELP`).
- GK A2 (12): an outage already running at the start of a modelled period may not be counted as a new event. The hours are right, the count of outages is not.
- An effect whose size is known for one figure of the goal needs a size in each; 0 is one.
- Planning lead (6), 22 December, for the simulation (issue 01, condition 5): PR 2 uses the two-group draws that Failure data (5) builds in `services/adequacy/mc.py` (issue 34, `claude/reliability-network-spec` @f1eb88d6), not the exact share built at e8eef065. the two-group sampling covers the grid connection too, not only the site transformer. With OUTAGE-DATA-4 (0.0362 failures a year, 509 h mean repair) plain draws leave one added generator undecided: 100,000 weeks give 2.5 h/yr (2.0 to 3.0) against a goal of 3; with the rate raised 40 times and the difference divided by 40, 2.4 (2.4 to 2.5). Script: `.scratch/integrated-design/repro/example_grid_connection.py` on `claude/reliability-network-spec` @a74f30aa.
- Planning lead (6): `Baseline.no_outage_data` leaves out a unit that cannot supply anything in the run: zero availability in every step, or reachable only through such a link, tested from the network and not by name. Test case: `subsea_tie` (normally open) and `mainland_supply` behind it in the microgrid. GK A2 (14) agrees with three limits (issue 01, condition 11, on `claude/reliability-network-spec` @c127b264): read from the size and the availability limits, never from the dispatch; for that run only; the result names the unit as "not in use in this run", and a test shows that it counts again once it gets availability. `Baseline.note` names every such unit; a list per unit can come as a later schema version (planning lead).
- The shared switchgear, ruled for PR 2 (issue 01, condition 9, on `claude/reliability-network-spec` @d44cd06d; the full text and the test cases are there): one `Sized` line on the upper end, for hours, energy and frequency. Every connection of every board in series, existing units included, x 0.103 h/yr, plus 0.30 h/yr for each breaker that alone feeds a load; counted from the network, never by name; for a goal on the critical load only what lies in its path. Data centre with a second transformer and two generators: 16 and 3, up to 2.84, reached; with one generator 5.19, not decided; microgrid with one diesel and a second feeder: 14 and 2, up to 2.95, reached. "Repair around the clock" stands in the words of the line. When the user's own common cause "shared switchgear" holds these units the line is left out, and `Index.assumed` says so (not `left_out`, which refuses "validated").
- GK A2 (14): an effect of known size that the site's row has must be named in the answer too, with size 0 where the answer needs none. Example: the line for rare outages, when the answer drew enough of them.
- GK A2 (14): when the rule stamp is what changed, the words are "The reliability calculation changed with an app update", not that an input changed.
- GK app (9): `take` compares the context's project with the folder under the lock, so a rename or Save As in between never mixes two projects. A stored result has a fixed size limit with a named refusal; give the size for the largest shipped template.
- Second pass (17): `DESIGN_CRITERIA["compliance"]` is empty. A limit the compliance step reads from the study basis (frequency band, voltage band, ramp at the connection) belongs in that list, or a change of it leaves the design "current".
- `services.adequacy.grid_connection` and `battery_relief` (#3126) join `RULE_MODULES`, in the PR that merges second.
- If the engine sizes the baseline itself and never reads the sizes of the last solve, `take` can drop them and the pin `solved_sizes` goes.
- PR 2 refuses the goal `lifetime_cost` by name before the run, until an engine fills it.
- A compliance step that crashes on a usable model is a failed job, not "not run".
- A share's reference is the failure-free delivery of the baseline as first dimensioned; the record cannot check that.
- Transformer row: `BOP_LIBRARY["power_transformer_above_10mva"]` on `claude/sourced-outage-data`, not merged, the name can still change.
- `claude/real-rate-1` changes the rate in `periodized_capital_costs`: an upfront cost worked back from a yearly one then comes out higher.
