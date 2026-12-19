# Gatekeeper A: standing rulings

Rulings recorded by gatekeeper A sessions (A, A2: gridspine, DC, grid-to-process, IC/adequacy engine; owner decision GK-SPLIT-1), moved out of `review-gk.md` so each gatekeeper loads only its own area. Rules both gatekeepers apply stay in [`review-gk.md`](review-gk.md); read it first. New A rulings land here, newest last.

## Standing rulings (GK A (32), recorded 2026-11-20)

- A gate that admits on a frozen input binds the exact input's digest, never a summary of it (e.g. min/max per period). A test shows a reversed ramp with the same min/max is refused (#1773 E4).
- A value read under a start lock and acted on by a worker after that lock is released is re-read under the lock the worker captures its revision under, and the worker fails on a mismatch (#1772 D1).
- An input of unknown reliability (e.g. a no-data feeder) is taken as failing (q=1) wherever it lies on any supply→critical path. Those paths are found exactly (node-disjoint paths), never by sampling a few cut sets. A far side fed only back through the pocket counts as not supplied (#1729 R2′/R2″).
- A byte-identity pin compares against a literal value or master's function, never against the same code run with an input monkeypatched to None (#1773 W1).

## Standing rulings (GK A (33), recorded 2026-11-21)

- A sizing or loop runner that skips the commercial layer admits a `commercial` block only on an allowlist of keys with no LP effect, never a deny-list. A test refuses an unknown key (#1711: a tariff adds €/MWh to the import Links' `marginal_cost` at solve time, which the loop does not apply).
- A tolerance boundary test pins the literal tolerance, never the code's own constant (#1786 M6a).
- A test of "an order change is refused" uses an exact permutation (`a[::-1]`), never a re-generated series (#1773 E4).

## Standing rulings (GK A2 (4) and GK A2 (5), recorded 2026-11-21)

- A pack never declares a channel it does not record (GK A2 (4)).
- Two modules that share a file format get a writer→reader contract test (GK A2 (4)).
- A contract error in one case reads "unknown" for that case only. The other cases are still judged (GK A2 (4)).
- An open-tie screen reads "not evaluated" (GK A2 (4)).
- An importer lists its defaults as assumed. A text value in an int field is a format error that names the field (GK A2 (4)).
- When formats share a file extension, each format sniffs the content. A file that two formats claim is refused, and the refusal names both. Any fallback is an explicit flag, never "this format has no sniff" (#1731 X6).
- A sniff or a reader turns any parser failure into a format refusal, never a raw exception (#1731).
- A written file that needs a sidecar marks itself, so a reader refuses it without the sidecar. Hand-written files are unaffected. An importer takes the sidecar from the files it is given, not only from disk, and never reports a sidecar it used as unread (GC-19 #1743).
- A docstring "known edge" states today's behaviour, and the edge is filed as an issue (#1742).
- A test of a mapping compares whole dicts against a hand-written mapping, never against the code's own constants, and includes a blank value (#1767, #1790).

## Standing rulings (GK A2 (7), recorded 2026-11-24)

- A screen or pack that skips rows it cannot judge uses one shared predicate in the card and the pack (`subsync_judged`). A row worse than the meta verdict reads unknown (GK A2 (7), #1930 H1/H2/J1).
- An output tree that a run replaces is staged in a unique directory per call, then swapped in by rename-aside, rename-in and deleting the aside copy. A run never clears a shared stage at entry (GK A2 (7), #1941 K1–K3).
- Exported pack text (TSO-facing) cites the engineering basis, never an internal GK or ruling reference (GK A2 (7), #1916 → #1931).

## Standing rulings (GK A (35), recorded 2026-11-24)

- A pre-run gate that predicts Monte Carlo resolution judges at the draws the MC can actually reach (mc_adequacy runs adaptively to MAX_DRAWS unless max_draws is pinned), never the requested count. A comparison across points pins max_draws=draws (GK A (35), #1927, DRAW-FLOOR-1).

## Standing rulings (GK A (36), recorded 2026-11-25)

- A reader that filters a ratings/duty table on NaN must flag the bus or row as partly evaluated, naming what was skipped. Flags are joined, never one hiding another (#1980).
- An emissions override per MWh of electric output wins over a fuel-curve slope on every CO2 surface, the LP price included. The slope or the carrier only fills snapshots with no override, and the no-load fuel stays at the carrier figure (#1965).
- A switchgear short-time check refers Ith over Tk to the rated Tkr: Ith·√(max(Tk,Tkr)/Tkr) ≤ Ithr. A cable withstand uses Ith over the clearing time, never Ik''·√t (#1980).
- A solve result is judged on the termination condition, never the status alone, and a study that judges the LP forces the AC PF stage off (#1979).

## Standing rulings (GK A (37), recorded 2026-11-25)

- A firm-capacity (reserve-margin) credit for supply that reaches the site only through a grid_import link is capped by that link, as a series: min(C_upstream, C_link) × a_upstream × a_link. The cap applies to the group behind each link, not to each generator, and uses each period's active link capacity. Which supply is behind a link is derived from topology, never from names. A copper-plate firm sum that credits supply beyond the PoC's rating is a defect (DC 01 PR2b-0).

## Standing rulings (GK A2 (8), recorded 2026-11-26)

- A strength row (SCR, ESCR, WSCR) judges the finite worst over the outages that do not island the PoC. It names each islanding outage as not evaluated and caps its verdict at unknown while any exists; when every outage islands the PoC it reads unknown with no value. The loss-of-supply fail stays on the planning-criteria row. An islanding outage never prints as SCR 0 (GK A2 (8), #2038 B2; reconciles GC-03 H4 with GK B4).

## Standing rulings (GK A (38), recorded 2026-11-26)

- In the grid_import firm-capacity cap, a branch counts as a path only if its rating in the period is > 0: s_nom × min s_max_pu for Lines and Transformers, p_nom × p_max_pu plus the direction for Links. An extendable branch counts as a path when its *_nom_max > 0 (#1998).
- The site is the eh_critical buses when any bus is flagged. Otherwise it is the chain ends: a grid_import's bus1 that is not the bus0 of another grid_import active in the period. A Load never makes a site (#1998, #2013).
- A wording key on a scorecard or report is emitted only where it changes the text, so unchanged reports keep their evidence hash (#2013 L1).

## Standing rulings (GK A (39), recorded 2026-11-28)

- A step sent to N shared plant controllers is ΔΣM/M_k on each controller's reference. Docs say "same reference MW", never "same MW" (GK A (39) ruling 1).
- A guard the generated script runs (`SystemExit`) gets a test that executes the script's own statements with a fake `psspy`, not a string match (#2072 M1).
- A pin of generated pack bytes or `data_hash` that differs between CI and local becomes a relative pin plus a report-level pin computed on master (#2062).

## Standing rulings (GK A (41), recorded 2026-12-02)

- A non-LP setting (a marker field the LP never reads) never enters `_network_input_fingerprint`. Its staleness goes on the stamp of the reader kind that consumes it (#2136 plan).
- A create path that fills an omitted field builds the same project as the old prefilled form. A distinct "unset" state that readers treat differently (architecture: `behind_architecture(None)`) is a behaviour change, not provenance; the server fills the declared default as set (#2176 option C).
- A value shown as "assumed" is recorded at write (the omitted fields), never inferred at read by equality with the current preset, which drifts. A legacy record with no list uses the named equality fallback and is never written back (#2176).
- A live-progress callback from a worker writes only to the record captured at start, under the lock captured from the study's own context (never re-resolved from the active project), and only while that record is still the slot's current one (#2186 L1/L2).
- A response that serves an alternate source resolves the run once per response, and labels the source only on a 2xx other than 204 that actually served that source (#2217 F1/F4).

## Standing rulings (GK A2 (10), recorded 2026-12-03)

- A resonance check on series capacitors is per capacitor and unit-free (D[k,k] = Z_par/(x_k+Z_par) against a literal margin), before and after an outage, never a whole-network condition number (#2291).
- A writer that newly accepts an element refuses up front, or stages, so that no bundle is left half-written when a later writer still refuses it (#2292).
- An importer that meets an unverified attribute name lists the element as unmapped; it never refuses the whole file (#2294).
- Tests never read git refs (`git show origin/master`); a master reference is a literal or a self-contained equivalent (#2294).
- Reasons on a row are joined, never one hiding another (#2300, restating GK A (36)).

## Standing rulings (GK A (42), recorded 2026-12-03)

- An "ignored" ledger row discloses an unread spec field; it does not model it. The issue says "disclosed as ignored", and a follow-up to model or remove the field is filed (#2284).
- A step or credit scaled by workload kind dispatches on the known kinds explicitly. Any other kind keeps the conservative value, never 0 (#2299 C2).
- A polled read path (flow or readiness) never takes the mutation lock or hashes the network before it knows there is something to judge (#2306 D1).

## Standing rulings (GK A (43), recorded 2026-12-03)

- A plan GO's conditions are recorded verbatim under `## Comments` in the issue file before review. Three of four PRs that session lacked them, and one GO had to be recovered from transcripts (#2310, #2311, #2304).
- A guard that turns a library error into ours covers every solve path that can reach the library call, island and survival included, not only `run_simulation` (#2310 G1).
- A setting read by only one reader (the sizing loop) never enters the shared network fingerprint. A plain solve that ignores it warns that it does (#2304 L1, applying GK A (41)).
- A durable pin reader hashes afresh under a bounded acquire (`LOCK_TIMEOUT_SECONDS`), with a `held_here()` refusal; never the poll cache and never a bare `with mutation_lock` (#2306 B1, joint with GK B under READ-EPOCH-1).
- An availability engine credits a unit at the same capacity the adequacy engines use: static `p_max_pu` folded in, and units with outages inside `p_max_pu` not credited as never-failing (#2311 R1).

## Standing rulings (GK A (44), recorded 2026-12-04)

- A read route judges the network through `ctx_read` (`services/network_read.py`), never a bare `ctx.network`, so a gated write during a read gives 409 `network_busy`, not a 500 or a mixed state (#2339).
- Downsampling a measured series uses a block mean, which keeps the energy, and records the largest step it hides. A real trace is never clipped to a synthetic envelope; its max becomes the recorded top (#2345).
- Cycle-life damage is rainflow counting (ASTM E1049) plus Miner's sum over the cycles, never N(mean DoD) (#2341 C1/C2).
- A digest part is gated by the same predicate the consumer uses to act on it, never a parallel check. Over-reporting staleness is acceptable; under-reporting is not (#2341).
- A result compared across project forks is ranked only when it is judged fresh against that fork's own saved inputs. "Unknown" freshness is not current (#2347 F1).
- A default-on modelling change does not silently enter a feature whose own basis discloses it as not modelled. It stays out, and the follow-up is filed (#2341 → issue 58).

## Standing rulings (GK A2 (11), recorded 2026-12-04)

- A read-back that newly checks more files must not refuse packs master accepted. The writer hashes the bytes on disk with explicit UTF-8; older pack versions keep master's check behind a version gate (#2301, coordinator option 1).
- A citation of a frozen set binds to a tracker freeze in state fresh. The freeze reads its inputs once, outside the lock, and derives both hashes from that read (#2313 G6/G7, #1345).
- A pass with no numeric value (e.g. far-side "no resonance in band") requires every row to qualify, fails closed on missing columns, and never shows an empty note (#2314).
- pandapower applies one K_G per (switch-fused) bus. The fault copy folds each generator's own K_G into its impedance, with a canary test pinning pandapower's behaviour clause by clause (#2321, #2327, #2330).
- A polled staleness check may read a recorded hash lock-free when the metadata is the commit point written last and a missing or unreadable record reads stale (#2354).

## Standing rulings (GK A (45), recorded 2026-12-04)

- A safety cap or truncation in an enumeration never yields a claim of absence. The result reads "not established", and the payload says it was capped (#2367).
- A check that can't judge a criterion returns "incomplete", never pass, and the worst limit is chosen among judged rows only (DC 46 P3).
- Slicing a time series into intervals must not drop events at slice boundaries: detect changes over the whole series, then assign them to intervals (#2377).
- A simulation over selected windows carries its state across adjacent windows, or refuses them. A per-window restart can hide ramp breaches and under-size energy (#2379).
- A patch over a library bug fails loudly if the library's rows are missing or renamed, and is tested to leave out-of-scope units byte-identical (#2372 G1/G2).
- When two constraint families share headroom (operating reserve and N-1), one unit of headroom never satisfies both: the requirement is added on the right-hand side (#2369 S1).
- A preparation step that splits rates (common-cause β) refuses a second application, and every consumer that can't model the split fails closed (#2356).

## Standing rulings (GK A (46), recorded 2026-12-08)

- A test that state carries across a joint compares the joined run with an independent unsplit run of the same series. It never compares two slices of one array, which can't fail (#2379).
- A fail-closed guard that an earlier check pre-empts on equal inputs is tested with mixed inputs where only the guard decides, plus its exact boundary (#2377).
- A stale run's saved copy is served only with every input outside the network (solver config, backup spec, billing config) captured at solve time. A copy missing any of them withholds, never mixes (#2409).
- A check against a time-varying limit compares per time step. The max over time is for display only (#2414 T1).
- A frozen card that depends on a derived limit records that limit's digest per time step, not only the rating, and a moved digest refuses (#2414).
- A new per-period or derived key appears in a payload only where its value varies, pinned by a hash computed on master for a static template (#2414; restates GK A (38) L1).
- While CI is down, a PR that changes a shared class's shape (e.g. COMPOSITE parts) runs the full backend suite locally and classifies each failure against master in the body (#2407).

## Standing rulings (GK A (47), recorded 2026-12-09)

- A GFM strength credit is a worst-case 60909 rerun with each unit at its own bus, never a flat sum over the pre-check's S_k'', which already holds other-bus converters (#2432 A1, #2460).
- N-1 over a location-dependent credit removes each single unit in turn and takes the worst. The largest unit isn't necessarily the worst (#2460 N1).
- A top-up target clears the near-edge band, and the band's upper edge is strict, so the result never ends near the edge. Pin it at exactly the target (#2460 N2).
- A search loop over an accepted numeric input refuses before looping when the answer exceeds its cap. Test that tiny, huge, inf and NaN inputs refuse promptly (#2461 R1).
- A remainder share is clamped at 0, so a share sum inside tolerance never emits a negative load (#2461 R2).
- A test on a weighted sum gives every candidate weighting column, and the period years, distinct non-unit values, so a wrong column or a dropped or doubled factor changes the literal (#2421).
- A chat apply binds the row the user saw: the route compares an `expect` of every shown field under the apply lock (#2462).

## Standing rulings (GK A (48), recorded 2026-12-10)

- A gridspine producer refuses a malformed seam dict (NaN, inf, bool-as-int, out-of-range counts, unknown keys, fractions not summing to 1) as a ContractError naming unit, class and field, before drafting (#2474 S2-1).
- Split units that share a source name carry a share on every one, and the shares sum to 1 within tolerance. Otherwise ingest refuses. A legacy file with no shares at all reads as before (#2474 S2-2).
- A layout places IT only where the UPS/BESS split lands, and the seam refuses any other placement by name (#2474).
- A project setting that exists but can't be read is a named error, never "none stored", and no reader falls back past it (#2479 G4-2).
- A fallback to another profile's limit is visible: user_choice plus an "(assumed)" note naming both profiles, never a silent cite (#2479 G4-4).
- A write gate is checked at write time under the store's lock from the resolver, every write path goes through that one seam, and records are never deleted, only hidden (#2491 G4-7).
- An older fingerprint recipe vouches for a stamp only while each newer recipe provably hashes a subset of its inputs, checked mechanically over a single-edit corpus. Stamps are written only under the newest recipe, and plain and exact never cross (FP-OLD-1).
- An "assumed" credit label covers every unit the engine can credit, not only the auto-rule's kind (#2477).

## Standing rulings (GK A (49), recorded 2026-12-10)

1. A fallback that picks a "default" value (e.g. condition `or "optimal"`) must not feed a decision that reads absence as meaningful. Decide from the saved source, not the display default (#2525).
2. A pinned digest literal's comment names the commit that last moved it. Before accepting a re-pin, recompute the digest yourself on the base and on master in this container, importing the worktree, not the main checkout (#2511).
3. A study run on a private context reads a frozen private copy of the project's sidecars, taken once at start, and records their digests. A later sidecar edit makes it stale or unknown, never current, and nothing the run writes reaches the project (#2554).
4. A user's pick binds to the exact job they saw (job_id), never "the latest". A persisted pick writes its data files first and its index last, records each file's sha, and reads unknown when the files don't match (#2551).
5. A freshness check is three-valued (fresh/stale/unknown), and any missing side is unknown (#2551).
6. Per-period application of a stress or scenario member mutates a copy and copies back only that period's time-series hours, so static attributes are never compounded across periods (#2552).
7. A split-element reader validates each share itself (finite, in (0,1]) as well as the sum, because a NaN sum passes a `>` tolerance check (#2547).

## Standing rulings (GK A (50) and GK A (51), recorded 2026-12-12)

1. A catalogue that restates an engine spec's fields and defaults is pinned to the spec by a test: keys, defaults, enum options, plus an explicit not-shown tuple (#2599).
2. A rerun that records its inputs before computing deletes the previous run's non-input artifacts when the inputs differ, so a failed, stopped or in-flight rerun never reads current (#2585).
3. A money or criticality reorder keeps master's floating-point order; pin it with == on an input where the orders differ (#2564).
4. A freshness check that wraps an older two-valued helper treats the helper's "missing → fresh" as unknown (#2565).
5. When two open PRs re-pin the same digest literal, the PR that merges second recomputes it at the trial merge with both changes present, names both PRs in the comment, and gets a GK re-review. Taking one side of the conflict is never a resolution (#2600/#2591, #2616).
6. A reworded engine string is grepped for every old form it can print (each f-string branch), not only the main sentence (#2629).
7. An apply that changes several values validates the cross-field rules (committable vs extendable, p_min ≤ p_max) on the would-be row (network plus every queued edit), and restores every touched cell on any exception during the set (#2622).

## Standing rulings (GK A (52) and GK A (53), recorded 2026-12-12)

1. A label that names a cause (envelope vs rating) names it only where that cause binds, and a mixed case reads neutral. A test that a code change is covered must fail when the change is reverted; check it with the revert mutant (#2652 E1/E2/T1).
2. A freshness basis records the effective input a reader reads where the file has other writers (campus file → `campus_f_hz`), plus an AST guard that no other solve-path reader opens it; unreadable reads unknown (#2653 A1/A2).
3. A schema removal keeps any dumped text that every stored marker carries (`SOURCES`) byte-identical, and puts new or changed row notes in a dict that is never dumped (`_ROW_NOTES`). A disclosure note must match the code's behaviour (#2659 L1).
4. A "has a cost" test on a Generator reads the time-varying `generators_t.marginal_cost` as well as the static one (#2662 C1).
5. A study moved off the shared lock re-reads the live revision under the lock of any final live apply, and withholds the apply if it moved (te 59 K1/K9, applying GK A (32) D1).
6. A study's final live apply is also withheld when the study's sidecar basis reads stale or unknown. The basis revision is captured at preflight, not in the worker's hold (#2671 items 1–2, GK A (53)).
7. A study never persists a value it derived from another stage's record (for example a RAM floor turned into reserve_margin) into the project's settings. Persist only the user's own choice (ε*), and re-derive the derived value from the fresh record at each solve. Otherwise a never-loosen max() ratchets, and the value outlives its source going stale (#2690, GK A (53)).

## Standing rulings (GK A (54), recorded 2026-12-15)

1. A new field in a stored result is emitted only where its value differs from the existing one (an optional Guided variant beside `text`), pinned by a whole-dict literal of the unchanged case (#2720, applying GK A (53) 3).
2. A pin or record file that exists but does not parse, or has the wrong shape, reads stale whatever the other side holds, with a get_state test (#2721 A1).
3. A name-pattern fold is tested with near-miss names (extra suffix, wider digit field) that must not fold; anchors alone are not proof (#2721 A2).
4. A sidecar read by one engine (the MC) enters only that engine's record basis, gated on the file existing, never `solve_capture.sidecars()`, which feeds solve write-back and every study's digests (DC 72, applying GK A (43)).

## Standing rulings (GK A (55), recorded 2026-12-16)

1. A disclosure sink (a "stored, not modelled here" note) adds a key only when there is a note. It never enters a digest, study_basis or record basis. A guard test pins the set of verdict-making callers (#2772).
2. A sampled-versus-closed-form choice keeps the exact closed form wherever sampling would read 0 with CI [0,0] (rare events), and the result names each pocket's method (DC COH 28 B).
3. A record whose freshness depends on a project file and that may lack a project_dir reads the file through its own context (`ctx=`), never the active project's (#2779).
4. An engine path that excludes a unit (ELCC baseline) is checked against every derived accumulator (pocket parts, groups), not only the total (#2781 E2).

## Standing rulings (GK A (56), recorded 2026-12-17)

1. An engine check that is not a chain stage is never recorded as one. Downstream stages pin a stage record whole, so a partial check filed under a stage claims that stage's coverage and stales everything downstream on each re-run. Record it beside the stages (DC 46c Q1).
2. A dynamic-model layout (.dyr ICON/CON order) is pinned only from at least two independent public parser tables. A model with a public parameter list but no public order is carried by name and refused as a record by name (NO_PUBLIC_LAYOUT). Implementation naming we cannot read is never guessed (DC 48 D1, R1).
3. A planned-outage or similar mask on a sampled fleet goes after common-cause shocks and before every accumulator, total and pocket parts alike, with the chain advancing underneath so hours outside the mask are bit-identical. An element the fleet does not sample (storage, feeders) is reported as not modelled in the result's summary, never silently credited (#2800 M2, #2804 G4).

## Standing rulings (GK A (57), recorded 2026-12-17)

1. A parity test between a refactored route and another caller of the same extracted function is circular. Pin the route's body with a whole-dict literal on a fixture (#2833 E2).
2. A result hook inside a loop catches only its module's named refusal, so the module validates every input up front and wraps its dependencies' refusals (for example rbd's ValueError) as its own. Never `except Exception` (#2829 B1, #2825 G2).
3. Report chapters that print engine numbers outside evidence_hash state their source's run identity (digest or ran_at), and say they are not covered by the staleness check (#2833 R1).

## Standing rulings (GK A (58), recorded 2026-12-18)

1. A caller sweep for a new refusal type checks every handler's branch, not only that it is caught. A handler that reads the type as "not applicable" silently changes behaviour (#2840: linked_outputs read DcBackupError as "not DC").
2. A freshness bracket around a live read re-resolves the context after the read and compares identity as well as revision: a swap replaces the object (#2847 T1b).
3. A stage that annotates rows it took from a cached frozen plan copies them first: a later stage dumps the same objects (#2839 M1).

## Standing rulings (GK A (59), recorded 2026-12-18)

1. A screen that sizes an unverified component's rating (C2 of a C-type) labels it as a specification, "sized by the screen (assumed): the vendor must meet", never as verified. It is judged at every corner against that nominal nameplate, with a hand case showing the check bites at nominal (#2850).
2. A mutant survivor that is "reachable only under a fixture we don't have" is not equivalent. It needs a fixture that kills it (#2850 N3).
3. A freshness bracket around a route-function read compares by identity every _state input the payload reads (solver_config, sweep records), not only the network revision and sidecar digests (#2863 R1).
4. A present but unreadable project block (planning) is refused by name. Only absent or None reads as "none" (#2866 Q1, applying GK A (48) G4-2).
5. A disclosure path that must never fail its caller emits a "could not be checked" line on failure, never [] (#2869 K3).
6. A plausibility rule with a partial coverage gap stays not_evaluated. The fix is to cover the gap, never a `partial` verdict (#851, GK A (45) 2).

## Standing rulings (GK A (60), recorded 2026-12-18)

1. A read never writes. A legacy stored value is migrated on the user's save; until then it is refused by name, and the refusal names the value (#2889 R5).
2. A rollback restores only what its own write changed, and only while that entry still holds the written value. It never writes back a whole earlier snapshot (#2889 Q2).
3. A refusal for missing or unusable data applies only to units the rule counts, never to units it excludes (behind an import, or inactive in every period) (#2884 A2).
4. Two rows that classify the same fleet share one classification builder; only their coefficients differ. The extracted builder's output is pinned by a whole-dict literal before and after the extraction (#2884 F1).
5. When a value a screen checks is missing or unreadable, every consumer surfaces the same named reason; none silently falls back to a template or default row (#2889 P2).

## Standing rulings (GK A (61), recorded 2026-12-19)

1. A test of a race fix drives the real route with the real record swapped between the read and the check. A direct call with a wrong digest, or a stub that ignores its argument, leaves the wiring untested (#2885 H3-T).
2. A pipeline stage that must never fail its run validates its input rows up front and raises its module's named refusal, naming the row and field. An index or `int()` on raw rows is a crash path (#2909 P1).
3. An export note or exported attribute claims a tool's behaviour (temperature or frequency correction, parameter meaning) only on a public source; otherwise it states only what was written (#2911 R5).
4. A field or column added to disclose a basis appears only when the basis applies, so outputs without it keep master's bytes (#2911 D2).

## Standing rulings (GK A (62), recorded 2026-12-19)

1. A display path that maps stored engine text to a house sentence never drops text it cannot map. It shows a plain "recorded in a form this version cannot show" line, because a run folder outlives its code (#2911 W1).
2. A refusal subclass that reuses its parent's handlers is checked at every handler for what text reaches the user, not only that it is caught. A handler that maps it to the parent's code or text is a defect of that handler (#2944 E1/N1).
3. A label-only template change is verified by three checks: the changed fields lie outside `record._LEDGER_VALUE_FIELDS`, saved projects read their own marker's ledger, and `write_sidecars` is byte-identical (#2940).
4. A priced or credited quantity reads only active participants, the same set the rule's own rows use (#2946 N1).

## Standing rulings (GK A (63), recorded 2026-12-19)

1. A survivor called equivalent because "the config path validates it" is checked against every entry point of the function. An engine API that takes typed objects directly bypasses the config validator, so the guard still needs a killing test (#2984 F1, extends GK A (59) 2).
2. A pass or a cut that rests on an assumed physical parameter (e.g. a torsional pulsation share) reads "(assumed <param>)", never plain, the same as AS11B-RVC-1 for X/R (DC chain 08 T2).
3. A sizing filter that stands in for a battery controller is causal. A zero-phase filter sees the future and under-sizes (DC chain 08 T4).
