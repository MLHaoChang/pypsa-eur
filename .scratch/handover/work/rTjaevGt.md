# Merge lead (7), session_01G7qCujeeqpxzhbrTjaevGt

As of 31 December 2026, 11:45Z. Role: merges every PR, in batches, after the reviewers' OKs on the exact heads. Batches so far: `.scratch/merge-batches/LIST.md`. News: `.scratch/news/NEWS.md`.

## Live
Master 20b89ef8 = batch 85 (#3599). Its own test run: 52920844648.

## Open: batch 87, #3646
Branch claude/batch-1228-169, head 56ee9ee18a9cd13718ba9656aafa926e631d83c3, test run 52940883783, on master 20b89ef8.
Members: #3598 @a657a9cf, #3306 @08db73d8, #3556 @45a68b63, #3609 @1bd096db (holds #3603 @a4c3cfba; the batch text has the HOLDS line), #3611 @dc005063, #3612 @49052933.
To land: every part green, `scripts/coord/premerge.sh 3646` from a new checkout of master, then merge with that sha.
It replaces #3624, which failed because #3607's tool is missing in the family manifest.

## Open: batch 88, #3676 @8b2c2d61 (branch -171)

On batch 87's exact head: #3301 @3f16c76b, #3614 @6f2d5907, #3623 @60c4a92d, #3618 @68822175, #3635 @9011d06b, #3383 @74738c12. Needs reviewer lines for removed lines of #3301 and #3383. Replaces #3647 (closed: #3327 @ac702d04 failed test_battery_fade.py).

## Planned after that
- Batch 89: #3600 @a42376cb alone, holding #3656 @82082a04 (owner's yes for exactly these heads; a later commit on #3656 is not in it). The batch text needs HOLDS lines for #3656 @82082a04, #3317 @35bcd393 and #3335 @c1df9de5; the four reviewers are asked for OKs on those two older commits.
- Batch 90: #3224 @d82df889, #3256 @c40c06d6, #3606 @b89ff885, #3604 @15189871; all approved. Needs reviewer lines for removed lines of #3256.
- Batch 91: #3602 @27a86443, #3619 @d5bc0c74, #3607 @abb8749a, #3608 @624492bf, #3613 @9af8bb10, #3637 @e13131d0, #3630 @8be44e44 (gate files; owner's yes for this head); all approved.
- Batch 92: #3622 @4851ff3a, #3625 @5f6ee48e, #3631 @17174956 (Security line), #3638 @20caac43, #3629 @ec76f2ae (second pass, Security), #3639 @f7fb0d3d, #3652 @cd1e195c.
- Batch 93: #3272 @667624dd, #3620 @2b3aaa68, #3314 @a2b5055d, #3328 @4c60dc85, #3331 @d4ade06c (GK).
- #3617: one number changes (test_sixty_hz.py), session ..offYqe. #3315 @b73c9abe and #3327 (new head from ..R6JHCau) land together; #3560, #3628 wait for them, #3269 @fae7f4f7 for #3560. #3661 only after #3600 is live.
- Then: #3336 on #3272; #3186 after #3600; #3601 + #3615 + #3632 (Security has asks); #3605, #3627 (second pass has asks); #3626, #3642 (Security has asks); #3628, #3639, #3649.
- All of batches 88 to 92 merge onto each other without a clash.
- `services/adequacy`, in this order: #3656, #3314 #3328 #3331 (batch 93); #3473; #3497; #3276. #3304 goes directly after #3636. Then #3324, #3317 → #3390 → #3437, #3343 → #3391, #3508, #3170, #3279.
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
