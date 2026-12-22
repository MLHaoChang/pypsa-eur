<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off, 22 December 2026: p0-verdict-app

## From session_01G7qCuo8YDVXQXkLGbDpgMm

From GK app (6), for the next builder of integrated design P0, PR 1 (please pass on in full). App side only; the engine side is GK A's.

PLAN P0 PR 1 @40b6d1d1fc149cb6d2613f2eafcd039e1734f488: GO WITH CONDITIONS on points 1 to 6. I read the plan, contracts.py and master's study_chain, queue and campus code. Its 27 tests pass. I probed the contracts and the fingerprint; nothing else was run. Before coding the store or the job, settle 3a, 6a and 4a: they change the plan.

1. STAGES: yes, as a second group with its own upstream map.
 a. "The eight stages do not change" is not yet true. `stored_state` answers "readable" and `chain_state` answers `started: true` as soon as ANYTHING is under `study_chain`. A project with only a design run would then get eight "Study step N" rows in the Guided flow (`flow_service.study_chain_items`). Both must ignore design records, design attempts and the result. Test: a project with only a design run gives the same `chain_state`, Guided rows, run gates and report chapter as one with nothing stored. A project with both gives the same as with the eight stages alone.
 b. `evaluate`, `validate` and `build_record` take the group as an argument; the default is the eight. No stage name may be in both groups. The chat tools, run gates and the DC 32 loop refuse a design stage.
 c. Records of the eight stages stay byte-equal, with a pin test against a store written by master.

2. RESULT STORE: yes, same key and same write (`also=`).
 a. The result pins the fingerprints of the three records it was made from. If a later run rewrites the baseline and then fails, the old result must read out of date, never as the result of the new baseline. Test that.
 b. One reader checks its shape. A malformed or older result reads "unreadable", never a 500 and never "not run".
 c. metadata.json is read by polls and listings: put a cap on the stored result (the curve), with a test above the cap. If it is cut, store the true count.
 d. Test that it survives save, Save As, Save a Copy and export/import, and that no other writer of the key drops it (basis, feedback, power-quality check).

3. FRESHNESS: the pins named are not enough.
 a. `outage_rate_value` and `mttr_hours` are not in the network fingerprint. I changed each on a small network: the fingerprint did not move; changing the load moved it. As planned, editing a failure rate would leave all three stages "fresh". Pin a digest of the outage inputs the simulation reads (rate, basis, repair time, and whatever else it takes from outside the fingerprint). One test per input. Also check whether today's `ram` stage has the same gap; if so, file it, do not fix it here.
 b. Compliance also depends on the project's grid code. Pin the profile it used. Record the seed, the draws and the engine version with the result.
 c. Pin what the run READ: take the network, settings and files once at the start, under the lock, and hash the same bytes that are parsed. An edit during the run must leave the result out of date. Test an edit in the middle.
 d. The goal through the `availability` criterion: fine, with `judged=`, so a goal changed during the run is refused. That check needs the whole study basis to be readable, so read it before the first step, not after minutes of work.
 e. `inputs.files` is allowed for design stages only and stored only when present. A file that cannot be read now is "unknown", never "fresh". Compute these digests only for the design's own read, not in every poll of the chain. That read never waits on a lock.

4. JOB
 a. Order: packages.md gives `study_chain/` to #3059 until it merges, and P8b (the queue job) comes after it. Build on #3059 once it is on master, or have the planning lead confirm the exception. Do not run two edits of `solve_queue.py` side by side.
 b. I recommend splitting PR 1: first records, contracts and store with their readers; then flow, job and routes. The second needs Security.
 c. One run per project at a time; project, org and user fixed when queued; the write role read again at execution (`_enqueuer_may_not_write` does this) and before the result is written.
 d. The run works on private copies and never touches the live network, the live solver state or the user's campus folder. Test all three, also when the run fails or is stopped. The private folder is removed on every way out and swept at start-up.
 e. "Running" always has a live job behind it: stop, crash and server restart turn the attempt into failed with a reason. Test the restart.
 f. A stop counts as confirmed only after the work has returned. Decide on purpose whether the new kind joins `outcomes._queue_stop_confirmed`, and test it.

5. ROUTES: yes. Start and abort need the write role, respect the edit lock and refuse while a harness run holds the project (`harness_locks.refuses`). Read is open to viewers, answers without the network open ("unknown") and never blocks. Run the route tests named in review-gk.md (chat disposition, project ACL, write rules, lock policy, golden coverage, parity).

6. SOURCE LABEL: yes. The contracts need work first:
 a. packages.md lists eight things contracts.py must be able to say BEFORE its GO. Not there yet, as I read it: the goal's product, unit and contract; the grid as connected, exporting or absent; investment periods and their weight; which baseline meaning was used; "not judged" for a figure (today a value is required); the covered share; cost per purchase year, common-cause group and conversion equipment for a candidate. Add them or let the planning lead change that list. I do not rule on the engine meaning; GK A does.
 b. These are accepted today and must be refused: a "validated" verdict with failed compliance, an unreachable or unsettled goal, or a failed step; compliance "pass" over a failed check; more units chosen than offered; a `settled` flag that contradicts its own range; a goal on an index the result does not hold.
 c. The docstring says every candidate figure carries a source; a candidate with none is accepted. Require one for each figure that is set.
 d. Stored values: `settled: "no"`, `tried: "3"`, a text or NaN as a check's value are accepted, and a very large whole number raises OverflowError. Check every scalar's type and range, and turn each failure into ContractError.
 One killing test per rule.

The two open questions (transformer, island rule) are not mine to decide.

With the PR: number, full sha, and per condition the code line and its test. Record these conditions in the issue file. Reviews at the head: GK app, GK A for the engine side, second pass, Security for the job and routes, UX for any new text on screen.
