# Merge lead (7), session_01G7qCujeeqpxzhbrTjaevGt

As of 31 December 2026, 17:10Z. Role: merges every PR, in batches, after the reviewers' OKs on the exact heads. Batches so far: `.scratch/merge-batches/LIST.md`. News: `.scratch/news/NEWS.md`.

## Live
Master 68114034 = batch 89 (#3687). Its own test run: 52991747159, red in one timing test (3.15 s, limit 3 s), explained. Batch 88 (#3686) and 89 landed today; #3656 can be closed, #3661 may go.

## Open: batch 90, #3697 @82efc205 (branch -175)
#3383 @8f5de15e, #3685 @ad3cc700, #3675 @54ca31d6 (gate file, owner's yes for this head), #3639 @f7fb0d3d, #3631 @17174956. Reviewer lines for three files are asked.

## Open: batch 91, #3698 @2be04b15 (branch -176)
On batch 90's exact head: #3224 @d82df889, #3256 @c40c06d6. Reviewer lines for 18 files are asked.

## Out for a fix
- #3408, #3296 and #3560 join #3635 @70105d20.
- #3560 (..offYqe): two asks from a reviewer; holds #3695 too. After it #3692 @2f13be35 and #3416 join it. Then #3628, #3269.
- #3238 joins #3272, #3617, #3383.
- #3652 (Codex): merge #3602 @27a86443, add a kind for its two warning codes.
- #3650 (..w9RPkd): waits for the design batch, then merges master once; #3629 @ec76f2ae lands with it (both and the design change tsconfig.node.json).
- #3677 (..w9RPkd): joins #3301 @eea40d94, revision 18.

## Planned after that, all approved
- Batch 92: #3704 @dd0a1bac (draft, two reviews missing), #3301 @eea40d94 (revision 17), #3695 @ab9b670b and #3635 @70105d20 (renewals running), #3186 @d8b5ba04.
- Batch 93: #3606 @b89ff885, #3604 @15189871, #3617 @670f69e4, #3272 @19abce53, #3668 @15727a32, #3634 @77e0a377, #3648 @03f6c94f, #3701 @1d821e6d (second pass missing).
- Batch 94: #3315 @b73c9abe, #3327 @06a4343e, #3613 @9af8bb10, #3608 @624492bf, #3690 @e7182faa (two reviews missing).
- Batch 95, new design: #3654 @402c2ec8, #3658 @3fbfb940, #3669 @c920337b, #3674 @9d55a3e3, #3678 @63ccec4e, #3682 @9073d7c7, #3691 @b9483422, #3693 @4aba41a6, #3700 @0585175a, #3696 @c3e94a5f.
- Batch 96: #3601 @4bc584b4, #3615 @34b60eca, #3632 @1d506119 (together), #3640, #3644, #3642.
- Batch 97: #3694 @2caedfad, #3622 @4851ff3a, #3620 @2b3aaa68, #3643 @d4ab2b1d, #3660 @3c9e3af2.
- Batch 98: #3626 @e739251f, #3627 @7bf0d0ae, #3605 @c110c7d5, #3666 @d39278f2, #3679 @31b6e56b, #3688 @d1aca273, #3671 @d8afdc04.
- Batch 99: #3314 @a2b5055d, #3328 @4c60dc85, #3331 @d4ade06c, #3633 @fef1226a.
- One or two reviews missing: #3659 @ebad4776, #3673 @05a6f235, #3683 @3be15b9d, #3672 @e997570f, #3702 @06988936, #3703 @bd499480.
- #3653 has an ask from Security; #3668 joins #3224 (both: session ..w9RPkd).
- #3560 (joins #3327, #3635, #3622, #3272; session ..offYqe), then #3269 @fae7f4f7, #3628. #3661 only after #3600 is live.
- Then: #3336 on #3272; #3186 after #3600; #3605, #3627 (second pass has asks); #3626, #3642 (Security has asks); #3628, #3639, #3649.
- All of these merge onto each other without a clash (checked 13:15Z).
- `services/adequacy`, in this order: #3656, #3314 #3328 #3331 (batch 93); #3473; #3497; #3276. #3304 goes directly after #3636. Then #3324, #3317 → #3390 → #3437, #3343 → #3391, #3508, #3170, #3279.
- #3560 comes back with its extra solves reused (coordinator, 07:39Z). #3401, #3447, #3547, #3430, #3269 hold its old head 072d2cda and wait for the new one, or take it off.
- Then #3416, #3408, #3296, #3617, #3601 with #3615, #3594, #3439, #3448, #3238, #3216, #3243.
- Out of the queue: #3385, #3404 (a fault, their builder is on it).

## Engine revisions
16 is live, 17 is #3301, 18 is #3677 (after #3301). The next one takes 19 (#3497, #3276, #3304 each renumber when they join).

## Told, no answer yet
- #3607's builder: one fragment in smoke/family_manifest.d/. Done at abb8749a; reviews renew. #3608 @624492bf stays as it is and lands with it; #3613 @9af8bb10 holds both.
- #3600's builder: read the coordinates' current revision in two browser scripts; one is a gate file, so the owner's yes is needed. #3186 waits.
- #3560's builder: reuse the solves, compare both ways in a test, push only when I name the commit to join.
- #3401 #3547 #3430: wait for #3560 or take it off. #3613: join #3608 @624492bf.

## Never merge these heads
#3635 @9011d06b and @37b8380f, #3560 @e0d3eabe, #3383 @74738c12, #3301 @3f16c76b, #3652 @cd1e195c, #3238 @47a9c2cc, #3560 @072d2cda and older, #3602 @6034c8c8, #3383 @4e799818, #3295 @290baf48 and older, #3385 @b7ff320f, #3404 @6d5e2938, any head of #3616 and #3621, batch 86 (b73309a2), #3607 @62ee4318, #3600 @c1dc3027, 16d6562b, d888a25c, e8016a24.

## Measurements
`tests/test_ic_sensitivity_e2e.py -k "each_bar or ten_chained"`: 316 s on ba63669e, both pass; 846 s with #3560 (b73309a2), one hits its limit of 300 s. On GitHub the ten-step test took 51 and 60 s before, 425 s with #3560.

## Lesson for the next batches
Run `tests/test_investment_case_tripwires.py` and `tests/test_template_names_in_engines.py`, `tests/test_packaging_requirements.py` and `tests/assurance_acceptance` on every assembled head before it opens. Never name a batch commit for a builder to merge: if the batch closes, the PR is blocked for good. Also run `tests/test_family_manifest.py` when a member adds an assistant tool.

## Unpublished
Nothing but trial output.
