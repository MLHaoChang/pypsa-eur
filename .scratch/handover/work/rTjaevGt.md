# Merge lead (7), session_01G7qCujeeqpxzhbrTjaevGt

As of 1 January 2027, 12:12Z. Role: merges every PR, in batches, after the reviewers' OKs on the exact heads. Batches so far: `.scratch/merge-batches/LIST.md`. News: `.scratch/news/NEWS.md`.

## Live
The last line here is master.
- Batch 92 (#3726), 20:27Z, master 0a0a2c9c358d8510ae1265c77d714e49eb820f60.
- Batch 93 (#3739), 23:58Z, c8aecf96. Batch 94 (#3743), 00:05Z on 1 January, master 951c152ff79c247e385006d5490f8d6867f6bd3f.
- Batch 95 (#3752), 02:42Z, master bab0341b5ee4b11cf852d72d3122dcadedf04776.
- Batch 96 (#3758), 05:01Z, master 5f46227c2f5cc4bb6df3a01febe9cee66d1567a4.
- Batch 97 (#3767), 05:49Z, master 2a0923e49bbb439b4eaddda33cd12e0dd23e494e.
- Batch 98 (#3785), 09:29Z, master 1bd6e6a07307a74e3e87d003f3e33f897d01c488.
- Batch 99 (#3789), 09:54Z, master 2d2dd9cac88aa1beffb95b0a6ff9c63688037d8f.

## Next, all approved, no clash, in this order (each built on the one before)
- 100 is open: #3807 @e5a3d572 (branch -196), on master: #3784 @be6ca9fb (owner said yes; lands only if its own Integration jobs are green), #3692 @9d18abbe, #3699 @eb2b1ea1, #3670 @4bf99ac4, #3667 @a41b8374, #3680 @26d9c66d, #3721 @d9f5ce9c, #3725 @7466622d, #3744 @a30c1d9c, #3722 @37fa22b1, #3737 @354627da, #3750 @1cd2b1db. Its 11 removal lines must be repeated on #3807.
- 101 is open: #3808 @eab550d4 (branch -197), on 100's exact head: #3741 @ba53d8c9, #3778 @6809e169, #3629 @42562e8f, #3650 @62124191 (owner said yes to both), #3763 @bbd7cba3, #3694 @c9cab296, #3755 @3b059e5f, #3761 @e2f1e3a5, #3756 @f48b86da, #3757 @eb4f00ad, #3790 @d13e624c, #3776 @183b8b1a, #3774 @b77c09a6, #3775 @a3566555, #3797 @1a816a4b, #3791 @3e52c34f. Five removal lines for #3650.
- In repair: #3408, #3753, #3759, #3783.
- 102 (next branch -198), complete: #3657 @129b70ad, #3640 @7bb771d3, #3642 @9663b7e1, #3644 @0acea20c, #3803 @c91f5573, #3748 @19de56de, #3766 @8848416f, #3786 @80405036, #3771 @fe4239de, #3772 @4b0c843c, #3779 @3f163a3d, #3782 @fe1844ab, #3794 @706d1482, #3796 @4d54c0ba, #3770 @14d6650b, #3633 @fef1226a.
- 103, complete: #3601 @4bc584b4, #3615 @34b60eca, #3632 @1d506119, #3622 @4851ff3a, #3626 @e739251f, #3627 @7bf0d0ae, #3671 @d8afdc04, #3800 @c49c1431 (last).
- After: #3783 @688e339f (merges master after 103), #3793 @a479b360 (needs Security), #3787 @d3c8c8ba (after #3756); after their join #3385 #3497 #3508.
- Later: #3416 (one correction after 100 is live, then a new yes of the owner); #3296 (after #3680); #3560 (after #3692).
- Later: #3296 takes rule number 7 once #3680 is live. #3416 joins #3695 and needs FINANCE again.
- Before opening: Guards steps, route check, generated files, complete frontend tests, guard tests (on every single batch head, not only on the top one), and two collections of all backend tests with equal names.
- After: #3601 @4bc584b4, #3615 @34b60eca, #3632 @1d506119 (together), #3640, #3644, #3642, #3622 @4851ff3a, #3620 @2b3aaa68, #3626 @e739251f, #3627 @7bf0d0ae, #3605 @c110c7d5, #3671 @d8afdc04, #3314 @a2b5055d, #3328 @4c60dc85, #3331 @d4ade06c, #3633 @fef1226a.

## Waiting
- #3416: seven tests to correct (list with the coordinator), then reviews and the owner's yes on the new head.
- #3560: joins #3692 once 100 is live; back to the coordinator if one of its nine figures moves. #3401, #3447, #3547, #3430, #3269, #3628 come after it.
- #3661: after every PR that moves a template's figures. Heads to be checked again: #3601 #3615 #3632, #3640, #3644, #3642, #3622, #3620, #3626, #3627, #3605, #3671, #3314 #3328 #3331, #3633, #3668, #3336, #3238, #3594, #3304, #3276, #3317 → #3390 → #3437.

## Engine revisions
18 is live (#3677). 19 is #3385, 20 is #3497 with #3508, 21 is #3304; #3276 renumbers when it joins.

## Never merge these heads
#3634 @77e0a377 and @b5158c0c, #3670 @01c25560, #3692 @2f13be35, #3635 @9011d06b and @37b8380f, #3560 @e0d3eabe, #3224 @d82df889, #3256 @c40c06d6, #3383 @74738c12, #3301 @3f16c76b, #3652 @cd1e195c, #3238 @47a9c2cc, #3560 @072d2cda and older, #3602 @6034c8c8, #3383 @4e799818, #3295 @290baf48 and older, #3385 @b7ff320f, #3404 @6d5e2938, any head of #3616 and #3621, batch 86 (b73309a2), #3607 @62ee4318, #3600 @c1dc3027, 16d6562b, d888a25c, e8016a24.

## Measurements
`tests/test_ic_sensitivity_e2e.py -k "each_bar or ten_chained"`: 316 s on ba63669e, both pass; 846 s with #3560 (b73309a2), one hits its limit of 300 s. On GitHub the ten-step test took 51 and 60 s before, 425 s with #3560.

## Lesson for the next batches
Run `tests/test_investment_case_tripwires.py` and `tests/test_template_names_in_engines.py`, `tests/test_packaging_requirements.py` and `tests/assurance_acceptance` on every assembled head before it opens. Never name a batch commit for a builder to merge: if the batch closes, the PR is blocked for good. Also run `tests/test_family_manifest.py` when a member adds an assistant tool.

## Unpublished
Nothing but trial output.
