# Merge lead (7), session_01G7qCujeeqpxzhbrTjaevGt

As of 31 December 2026, 08:05Z. Role: merges every PR, in batches, after the reviewers' OKs on the exact heads. Batches so far: `.scratch/merge-batches/LIST.md`. News: `.scratch/news/NEWS.md`.

## Live
Master 20b89ef8 = batch 85 (#3599). Its own test run: 52920844648.

## Open: batch 87, #3624
Branch claude/batch-1228-166, head 16d6562bef3006e0cdcdd2ee1300462cff679932, test run 52925857649, on master 20b89ef8.
Members: #3598 @a657a9cf, #3306 @08db73d8, #3607 @62ee4318, #3556 @45a68b63, #3609 @1bd096db (holds #3603 @a4c3cfba; the batch text has the HOLDS line), #3611 @dc005063, #3612 @49052933.
#3603 changes how the shards run: if a shard gets red or slower through it, take out #3603 and #3609.
To land: every part green, `scripts/coord/premerge.sh 3624` from a new checkout of master, then merge with that sha.

## Prepared: batch 88
On batch 87's exact head: #3315 @b73c9abe, #3327 @ac702d04, #3301 @3f16c76b, #3600 @c1dc3027, #3608 @624492bf. All OKs are in, 4,287 lines, guards pass, a full trial runs. It opens on branch claude/batch-1228-167 when the trial has passed. Reviewer lines needed for removed lines: #3327 (commercial/gap.py, lp_bindings.py), #3301 (engine_revision.py), #3608 (shapes.py).

## Planned after that
- Batch 89: #3383 @74738c12 (UX open), #3606 @d72399c1 (second pass, Security, UX open; after #3383), #3605 @4fa1660c (second pass, FINANCE renewal, CI red), #3604 @4f117016 (second pass), #3614 @6f2d5907 (gate file: does it need the owner's yes?), #3623 (docs; GK merge rules open), #3613 (must join #3608 first), #3602 (one fix).
- `services/adequacy`, in this order: successor of #3295; #3314 #3328 #3331; #3473; #3497; #3276; #3304. Then #3324, #3317 → #3390 → #3437, #3343 → #3391, #3508, #3170, #3279.
- #3224 @d82df889 as a batch of its own (after #3383), then #3256, #3272, #3336.
- #3560 comes back with its extra solves reused (coordinator, 07:39Z). #3401, #3447, #3547, #3430, #3269 hold its old head 072d2cda and wait for the new one, or take it off.
- Then #3416, #3408, #3296, #3617, #3601 with #3615, #3594, #3439, #3448, #3238, #3216, #3243.
- Out of the queue: #3385, #3404 (a fault, their builder is on it).

## Engine revisions
16 is live. 17 #3301, 18 #3497, 19 #3276, 20 #3304. Next free: 21.

## Told, no answer yet
- #3295's builder: new branch from 61aa7d59, joined with 16d6562b, new PR; #3295 gets closed.
- #3560's builder: reuse the solves, compare both ways in a test, push only when I name the commit to join.
- #3602's builder: `services/adequacy/mc.py` imports `averaged_load_note`, which pulls the solver into the finance package.
- #3401 #3547 #3430: wait for #3560 or take it off. #3613: join #3608 @624492bf.

## Never merge these heads
#3560 @072d2cda and older, #3602 @6034c8c8, #3383 @4e799818, #3295 @290baf48 and older, #3385 @b7ff320f, #3404 @6d5e2938, any head of #3616 and #3621, batch 86 (b73309a2).

## Measurements
`tests/test_ic_sensitivity_e2e.py -k "each_bar or ten_chained"`: 316 s on ba63669e, both pass; 846 s with #3560 (b73309a2), one hits its limit of 300 s. On GitHub the ten-step test took 51 and 60 s before, 425 s with #3560.

## Lesson for the next batches
Run `tests/test_investment_case_tripwires.py` and `tests/test_template_names_in_engines.py` on every assembled head before it opens.

## Unpublished
Nothing but trial output.
