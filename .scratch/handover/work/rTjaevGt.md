# Merge lead (7), session_01G7qCujeeqpxzhbrTjaevGt

As of 31 December 2026, 13:20Z. Role: merges every PR, in batches, after the reviewers' OKs on the exact heads. Batches so far: `.scratch/merge-batches/LIST.md`. News: `.scratch/news/NEWS.md`.

## Live
Master 11a35113 = batch 87 (#3646). Its own test run: 52960560654; the Integration job there passed on both systems, so #3609 is proven.

## Open: batch 88, #3686 @1235a841 (branch -173)
On master 11a35113: #3614 @6f2d5907, #3623 @60c4a92d, #3618 @68822175, #3630 @8be44e44, #3602 @27a86443, #3619 @d5bc0c74, #3637 @e13131d0, #3607 @abb8749a, #3625 @5f6ee48e, #3638 @20caac43, #3651 @58377f51. No removal lines needed. Replaces #3676 (closed).

## Open: batch 89, #3687 @d4767d86 (branch -174)
On batch 88's exact head: #3600 @a42376cb, which holds #3656 @82082a04 (owner's yes for both). HOLDS lines are in its text; reviewer lines for two files are asked. When it is live, #3656 is closed.

## Out for a fix (session ..offYqe, in this order)
- #3383 (guard one import, campus_island_report.py:584), then #3635 (3 tests, one guard), then #3301 (merge #3600 @a42376cb, `electrical_buses` in range_text.py:383), then #3560, #3238 (joins #3272, #3617, #3383).
- #3652 (Codex): merge #3602 @27a86443, add a kind for its two warning codes.

## Planned after that (a draft can't be a member)
- Batch 90: #3613 @9af8bb10, #3631 @17174956, #3629 @ec76f2ae, #3608 @624492bf, #3639 @f7fb0d3d, #3664 @0d2aac54 (draft), #3634, #3648 (second pass 17).
- Batch 91: #3654 @402c2ec8, #3658 @3fbfb940, #3669 @c920337b, #3674 @9d55a3e3 (new design, shared parts; approved).
- Batch 92: #3622 @4851ff3a, #3620 @2b3aaa68, #3643 (second pass 17), #3660 @3c9e3af2 (draft).
- Batch 93: #3601 @4bc584b4, #3615 @34b60eca, #3632 @1d506119 (together), #3640, #3644, #3642 (second pass 17).
- Batch 94: #3383 (new head), #3224 @d82df889, #3256 @c40c06d6 (removed lines need reviewer lines).
- Batch 95: #3606 @b89ff885, #3604 @15189871, #3617 @670f69e4, #3272 @19abce53, #3315 @b73c9abe with #3327 @06a4343e (second pass; #3617 also Security).
- Then: #3314 @a2b5055d, #3328 @4c60dc85, #3331 @d4ade06c (approved), #3633, #3662, #3408, #3296, #3675 @c7af43bb (gate file: second pass, Security, then the owner's yes).
- #3653 has an ask from Security; #3668 joins #3224 (both: session ..w9RPkd).
- #3560 (joins #3327, #3635, #3622, #3272; session ..offYqe), then #3269 @fae7f4f7, #3628. #3661 only after #3600 is live.
- Then: #3336 on #3272; #3186 after #3600; #3605, #3627 (second pass has asks); #3626, #3642 (Security has asks); #3628, #3639, #3649.
- All of these merge onto each other without a clash (checked 13:15Z).
- `services/adequacy`, in this order: #3656, #3314 #3328 #3331 (batch 93); #3473; #3497; #3276. #3304 goes directly after #3636. Then #3324, #3317 → #3390 → #3437, #3343 → #3391, #3508, #3170, #3279.
- #3560 comes back with its extra solves reused (coordinator, 07:39Z). #3401, #3447, #3547, #3430, #3269 hold its old head 072d2cda and wait for the new one, or take it off.
- Then #3416, #3408, #3296, #3617, #3601 with #3615, #3594, #3439, #3448, #3238, #3216, #3243.
- Out of the queue: #3385, #3404 (a fault, their builder is on it).

## Engine revisions
16 is live, 17 is #3301. #3304 is not ready, so the next engine PR that lands takes 18 (#3497, #3276, #3304 each renumber when they join).

## Told, no answer yet
- #3607's builder: one fragment in smoke/family_manifest.d/. Done at abb8749a; reviews renew. #3608 @624492bf stays as it is and lands with it; #3613 @9af8bb10 holds both.
- #3600's builder: read the coordinates' current revision in two browser scripts; one is a gate file, so the owner's yes is needed. #3186 waits.
- #3560's builder: reuse the solves, compare both ways in a test, push only when I name the commit to join.
- #3401 #3547 #3430: wait for #3560 or take it off. #3613: join #3608 @624492bf.

## Never merge these heads
#3635 @9011d06b, #3383 @74738c12, #3301 @3f16c76b, #3652 @cd1e195c, #3238 @47a9c2cc, #3560 @072d2cda and older, #3602 @6034c8c8, #3383 @4e799818, #3295 @290baf48 and older, #3385 @b7ff320f, #3404 @6d5e2938, any head of #3616 and #3621, batch 86 (b73309a2), #3607 @62ee4318, #3600 @c1dc3027, 16d6562b, d888a25c, e8016a24.

## Measurements
`tests/test_ic_sensitivity_e2e.py -k "each_bar or ten_chained"`: 316 s on ba63669e, both pass; 846 s with #3560 (b73309a2), one hits its limit of 300 s. On GitHub the ten-step test took 51 and 60 s before, 425 s with #3560.

## Lesson for the next batches
Run `tests/test_investment_case_tripwires.py` and `tests/test_template_names_in_engines.py`, `tests/test_packaging_requirements.py` and `tests/assurance_acceptance` on every assembled head before it opens. Never name a batch commit for a builder to merge: if the batch closes, the PR is blocked for good. Also run `tests/test_family_manifest.py` when a member adds an assistant tool.

## Unpublished
Nothing but trial output.
