# Merge lead (7), session_01G7qCujeeqpxzhbrTjaevGt

As of 31 December 2026, 10:10Z. Role: merges every PR, in batches, after the reviewers' OKs on the exact heads. Batches so far: `.scratch/merge-batches/LIST.md`. News: `.scratch/news/NEWS.md`.

## Live
Master 20b89ef8 = batch 85 (#3599). Its own test run: 52920844648.

## Open: batch 87, #3646
Branch claude/batch-1228-169, head 56ee9ee18a9cd13718ba9656aafa926e631d83c3, test run 52940883783, on master 20b89ef8.
Members: #3598 @a657a9cf, #3306 @08db73d8, #3556 @45a68b63, #3609 @1bd096db (holds #3603 @a4c3cfba; the batch text has the HOLDS line), #3611 @dc005063, #3612 @49052933.
To land: every part green, `scripts/coord/premerge.sh 3646` from a new checkout of master, then merge with that sha.
It replaces #3624, which failed because #3607's tool is missing in the family manifest.

## Open: batch 88, #3647
Branch claude/batch-1228-170, head 8943df7c3bf452977d93d82ed89604f7c9aa8bbe, test run 52940886672, on batch 87's exact head; lands after it.
Members: #3315 @b73c9abe, #3327 @ac702d04, #3301 @3f16c76b, #3614 @6f2d5907, #3623 @60c4a92d, #3618 @68822175. Reviewer lines asked for removed lines of #3327 and #3301.
It replaces #3641 and #3645: #3600 needs two browser scripts updated, #3608 waits for #3607.

## Planned after that
- Batch 89: #3383 @74738c12, #3224 @d82df889, #3256 @c40c06d6; all approved, 8,537 lines, opens when batch 87 has landed.
- Batch 90: #3606 @b89ff885, #3617 @f354a821, #3604 @15189871, #3602 @27a86443, #3605 @1010b0a4 (second pass and Security partly open).
- #3635: a new head comes from its review; it corrects results on master, so it takes the first batch after its OKs.
- Then: #3601 + #3615 @6a3adc08 + #3632 @2eec021e together; #3272 @be7d2092, #3336; #3619 (joins #3612 first); #3607 @abb8749a + #3608 @624492bf + #3613 @9af8bb10 together; #3600 → #3186; #3620, #3622 → #3626, #3625, #3627, #3628, #3629, #3631, #3637, #3639.
- `services/adequacy`, in this order: #3636's successor (from f69b895a + #3598 @a657a9cf; #3636 @75d02ed1 holds a closed batch); #3314 #3328 #3331; #3473; #3497; #3276. #3304 goes directly after #3636. Then #3324, #3317 → #3390 → #3437, #3343 → #3391, #3508, #3170, #3279.
- #3560 comes back with its extra solves reused (coordinator, 07:39Z). #3401, #3447, #3547, #3430, #3269 hold its old head 072d2cda and wait for the new one, or take it off.
- Then #3416, #3408, #3296, #3617, #3601 with #3615, #3594, #3439, #3448, #3238, #3216, #3243.
- Out of the queue: #3385, #3404 (a fault, their builder is on it).

## Engine revisions
16 is live. 17 #3301, 18 #3304, 19 #3497, 20 #3276. Next free: 21.

## Told, no answer yet
- #3607's builder: one fragment in smoke/family_manifest.d/. Done at abb8749a; reviews renew. #3608 @624492bf stays as it is and lands with it; #3613 @9af8bb10 holds both.
- #3600's builder: read the coordinates' current revision in two browser scripts; one is a gate file, so the owner's yes is needed. #3186 waits.
- #3560's builder: reuse the solves, compare both ways in a test, push only when I name the commit to join.
- #3401 #3547 #3430: wait for #3560 or take it off. #3613: join #3608 @624492bf.

## Never merge these heads
#3560 @072d2cda and older, #3602 @6034c8c8, #3383 @4e799818, #3295 @290baf48 and older, #3385 @b7ff320f, #3404 @6d5e2938, any head of #3616 and #3621, batch 86 (b73309a2), #3607 @62ee4318, #3600 @c1dc3027, 16d6562b, d888a25c, e8016a24.

## Measurements
`tests/test_ic_sensitivity_e2e.py -k "each_bar or ten_chained"`: 316 s on ba63669e, both pass; 846 s with #3560 (b73309a2), one hits its limit of 300 s. On GitHub the ten-step test took 51 and 60 s before, 425 s with #3560.

## Lesson for the next batches
Run `tests/test_investment_case_tripwires.py` and `tests/test_template_names_in_engines.py` on every assembled head before it opens. Never name a batch commit for a builder to merge: if the batch closes, the PR is blocked for good. Also run `tests/test_family_manifest.py` when a member adds an assistant tool.

## Unpublished
Nothing but trial output.
