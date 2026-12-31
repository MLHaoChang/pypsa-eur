# Merge lead (7), session_01G7qCujeeqpxzhbrTjaevGt

As of 31 December 2026, 23:20Z. Role: merges every PR, in batches, after the reviewers' OKs on the exact heads. Batches so far: `.scratch/merge-batches/LIST.md`. News: `.scratch/news/NEWS.md`.

## Live
Master is batch 92, see below. Before it: c0985aa5 = batch 90 (#3697), 17:45Z.
- Batch 92 (#3726), 20:27Z, master 0a0a2c9c358d8510ae1265c77d714e49eb820f60.

## Open: batch 93, #3739 @a4e844e7 (branch -181), on master 0a0a2c9c
#3729 @d18cddf0, #3301 @eea40d94 (revision 17), #3695 @ab9b670b, #3635 @70105d20, #3659 @ebad4776, #3672 @e997570f, #3673 @05a6f235, #3683 @3be15b9d, #3652 @1a1e0a79, #3701 @1d821e6d, #3655 @2a5184d5, #3315 @b73c9abe, #3327 @06a4343e, #3648 @03f6c94f, #3643 @d4ab2b1d. Two reviewer lines for #3327 are asked.

## Next, all approved, no clash, in this order (each built on the one before)
- 94 is green and lands after 93: #3743 @8280055e (branch -182), on batch 93's exact head: #3740 @1d7ff970, #3654 @402c2ec8, #3658 @3fbfb940, #3702 @06988936, #3703 @bd499480, #3717 @23e0510c, #3669 @c920337b, #3674 @9d55a3e3, #3678 @63ccec4e, #3682 @9073d7c7, #3691 @b9483422, #3693 @4aba41a6, #3700 @0585175a, #3696 @c3e94a5f. Reviewer lines for the files named in its comment are asked.
- 95 is open: #3746 @3261c676 (branch -183), on 94's exact head: #3745 @b503d7d7, #3224 @2158d0e3, #3186 @4c57ef23, #3666 @f285baf6, #3653 @dcc9481c, #3694 @2caedfad, #3649 @6d0ca920, #3723 @5860aa0c.
- 96: #3710 @3277ce6d, #3715 @651e9204, #3608 @624492bf, #3613 @e406d15d, #3714 @54128d16, #3707 @d58344b5, #3719 @71e24bc8, #3699 @449ebeb8, #3708 @af205e48.
- 97, all approved: #3692 @dcc9005e, #3677 @c38a0868 (revision 18), #3256 @ae9cd374, #3606 @d6f92acc, #3604 @3864ede7, #3617 @2006a220, #3272 @b6cb6a35, #3690 @a4f135e4, #3736 @b77a3251, #3665 @7aa66a9a, #3731 @a3a3b1b1, #3734 @62034ed1 and #3735 @0dbf9b47 (base must be master first), #3689 @ea4eefa0, #3634 @60f08916.
- 98, library: #3741 @cac4f396, #3730 (new head coming), #3713 @de57da8d, #3733 @bc7124a2, #3720 @abb02b1f, #3742 @287a2170, #3721 @d9f5ce9c, #3738 @14571f0a.
- 99: #3667 (after one merge of #3186), #3392 (after one merge of #3690 and #3604).
- Later: #3716 @99d65f4e, #3712 @82805907 (after #3709), #3741 @cac4f396, #3680 @c7e6045d (never with #3296 by a plain merge: same rule number).
- Behind the two missing library routes: #3722 @37fa22b1, #3725 @1ba92bf7, #3737 @354627da.
- Before opening: Guards steps, route check, generated files, complete frontend tests, guard tests.
- After: #3601 @4bc584b4, #3615 @34b60eca, #3632 @1d506119 (together), #3640, #3644, #3642, #3622 @4851ff3a, #3620 @2b3aaa68, #3626 @e739251f, #3627 @7bf0d0ae, #3605 @c110c7d5, #3671 @d8afdc04, #3314 @a2b5055d, #3328 @4c60dc85, #3331 @d4ade06c, #3633 @fef1226a.

## Waiting for a fix
- #3224 @2158d0e3 is the fixed head, approved. #3256, #3606, #3604, #3617, #3272, #3690 (in this order), #3668 and #3560 join it; ..offYqe pushes each once #3224 is approved.
- #3689 @e23ea37b and #3692 @2f13be35 each fail a guard test of master; #3706 @84e7a917 has an open point.
- #3560 @84f10adf holds #3635 and #3695; joins #3692 after batch 95. After it #3416; then #3628, #3269.
- #3408 and #3296 join #3635 @70105d20. #3238 joins #3272, #3617, #3383.
- #3650 waits for the design batch, then merges master once; #3629 @ec76f2ae lands with it (tsconfig.node.json).
- #3677 joins #3301 (revision 18), #3385 takes 19.
- #3661 @b005ffdd comes after every PR that moves a template's figures; its builder then writes three files anew.
- #3653 has an ask from Security; #3668 joins #3224 (both: session ..w9RPkd).
- #3560 (joins #3327, #3635, #3622, #3272; session ..offYqe), then #3269 @fae7f4f7, #3628. #3661 only after #3600 is live.
- Then: #3336 on #3272; #3186 after #3600; #3605, #3627 (second pass has asks); #3626, #3642 (Security has asks); #3628, #3639, #3649.
- All of these merge onto each other without a clash (checked 13:15Z).
- `services/adequacy`, in this order: #3656, #3314 #3328 #3331 (batch 93); #3473; #3497; #3276. #3304 goes directly after #3636. Then #3324, #3317 → #3390 → #3437, #3343 → #3391, #3508, #3170, #3279.
- #3560 comes back with its extra solves reused (coordinator, 07:39Z). #3401, #3447, #3547, #3430, #3269 hold its old head 072d2cda and wait for the new one, or take it off.
- Then #3416, #3408, #3296, #3617, #3601 with #3615, #3594, #3439, #3448, #3238, #3216, #3243.
- Out of the queue: #3385, #3404 (a fault, their builder is on it).

## Engine revisions
16 is live, 17 is #3301, 18 is #3677 (after #3301), 19 is #3385 (#3497, #3276, #3304 each renumber when they join).

## Told, no answer yet
- #3607's builder: one fragment in smoke/family_manifest.d/. Done at abb8749a; reviews renew. #3608 @624492bf stays as it is and lands with it; #3613 @9af8bb10 holds both.
- #3600's builder: read the coordinates' current revision in two browser scripts; one is a gate file, so the owner's yes is needed. #3186 waits.
- #3560's builder: reuse the solves, compare both ways in a test, push only when I name the commit to join.
- #3401 #3547 #3430: wait for #3560 or take it off. #3613: join #3608 @624492bf.

## Never merge these heads
#3634 @77e0a377 and @b5158c0c, #3670 @01c25560, #3692 @2f13be35, #3635 @9011d06b and @37b8380f, #3560 @e0d3eabe, #3224 @d82df889, #3256 @c40c06d6, #3383 @74738c12, #3301 @3f16c76b, #3652 @cd1e195c, #3238 @47a9c2cc, #3560 @072d2cda and older, #3602 @6034c8c8, #3383 @4e799818, #3295 @290baf48 and older, #3385 @b7ff320f, #3404 @6d5e2938, any head of #3616 and #3621, batch 86 (b73309a2), #3607 @62ee4318, #3600 @c1dc3027, 16d6562b, d888a25c, e8016a24.

## Measurements
`tests/test_ic_sensitivity_e2e.py -k "each_bar or ten_chained"`: 316 s on ba63669e, both pass; 846 s with #3560 (b73309a2), one hits its limit of 300 s. On GitHub the ten-step test took 51 and 60 s before, 425 s with #3560.

## Lesson for the next batches
Run `tests/test_investment_case_tripwires.py` and `tests/test_template_names_in_engines.py`, `tests/test_packaging_requirements.py` and `tests/assurance_acceptance` on every assembled head before it opens. Never name a batch commit for a builder to merge: if the batch closes, the PR is blocked for good. Also run `tests/test_family_manifest.py` when a member adds an assistant tool.

## Unpublished
Nothing but trial output.
