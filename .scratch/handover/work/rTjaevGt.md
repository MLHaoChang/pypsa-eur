# Merge lead (7), session_01G7qCujeeqpxzhbrTjaevGt

As of 1 January 2027, 04:12Z. Role: merges every PR, in batches, after the reviewers' OKs on the exact heads. Batches so far: `.scratch/merge-batches/LIST.md`. News: `.scratch/news/NEWS.md`.

## Live
Master is batch 92, see below. Before it: c0985aa5 = batch 90 (#3697), 17:45Z.
- Batch 92 (#3726), 20:27Z, master 0a0a2c9c358d8510ae1265c77d714e49eb820f60.
- Batch 93 (#3739), 23:58Z, c8aecf96. Batch 94 (#3743), 00:05Z on 1 January, master 951c152ff79c247e385006d5490f8d6867f6bd3f.
- Batch 95 (#3752), 02:42Z, master bab0341b5ee4b11cf852d72d3122dcadedf04776.

## Next, all approved, no clash, in this order (each built on the one before)
- 96 (one rerun of shard 4/8 used, slow machine) is open: #3758 @19eae0e8 (branch -186), on 95's exact head: #3747 @55780699, #3710 @3277ce6d, #3715 @651e9204, #3608 @624492bf, #3714 @54128d16, #3707 @d58344b5, #3719 @1bd3cf57, #3708 @af205e48.
- 97 is open: #3767 @9c11b44f (branch -189; without #3731, #3736 and #3692, which are being repaired), on 96's exact head; removal lines for #3613 #3272 #3690 #3665 are asked: #3613 @e406d15d, #3692 @dcc9005e, #3677 @c38a0868 (revision 18), #3256 @ae9cd374, #3606 @d6f92acc, #3604 @3864ede7, #3617 @2006a220, #3272 @b6cb6a35, #3690 @a4f135e4, #3736 @b77a3251, #3665 @7aa66a9a, #3731 @a3a3b1b1, #3734 @62034ed1 and #3735 @0dbf9b47 (base must be master first), #3689 @ea4eefa0, #3634 @60f08916.
- 98, library, with #3754 @3e59b1af first (owner said yes; SECOND PASS line asked): #3741 @cac4f396, #3730 @35c90e98, #3713 @de57da8d, #3733 @bc7124a2, #3720 @abb02b1f, #3742 @287a2170, #3721 @d9f5ce9c, #3709 @3f446e44, #3712 @82805907, #3722 @37fa22b1, #3725 @1ba92bf7, #3744 @de04deb7 (needs two lines in a test list, new head), #3737 @354627da. Bases of #3730, #3733, #3742 go to master before it lands.
- 99: #3748 @3af7c4ac (only after #3730 is live), #3738 @14571f0a, #3728 @4b086df0, #3667 @e91ada04, #3680 @295c0375 (one test case moves, GK A2 judges first), #3716 @99d65f4e, #3705 @3f9faea9, #3706 @98150391, #3392 @0aa5e421.
- 100: #3750 @1cd2b1db, #3753 @f7ae8444, #3629 @42562e8f, #3650 @62124191 (owner said yes to both), #3699 @4d5a679b (one more pinned key), #3670 @4bf99ac4 (UX line asked), #3755 @3b059e5f, #3408 @9c13d1f8, #3759 @30e03bb1, #3761 @e2f1e3a5. 101: #3756 @f48b86da, #3694 @47e7f309 (reviews open). Then #3385 (revision 19) and #3508 (20), joined by hand once 97 is live.
- Later: #3296 takes rule number 7 once #3680 is live. #3416 joins #3695 and needs FINANCE again.
- Before opening: Guards steps, route check, generated files, complete frontend tests, guard tests (on every single batch head, not only on the top one), and two collections of all backend tests with equal names.
- After: #3601 @4bc584b4, #3615 @34b60eca, #3632 @1d506119 (together), #3640, #3644, #3642, #3622 @4851ff3a, #3620 @2b3aaa68, #3626 @e739251f, #3627 @7bf0d0ae, #3605 @c110c7d5, #3671 @d8afdc04, #3314 @a2b5055d, #3328 @4c60dc85, #3331 @d4ade06c, #3633 @fef1226a.

## Waiting for a fix
- #3224 @2158d0e3 is the fixed head, approved. #3256, #3606, #3604, #3617, #3272, #3690 (in this order), #3668 and #3560 join it; ..offYqe pushes each once #3224 is approved.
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
17 is live, 18 is #3677 (batch 97), 19 is #3385, 20 is #3508, then #3304 and #3497 (21, 22); #3276 renumbers when it joins.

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
