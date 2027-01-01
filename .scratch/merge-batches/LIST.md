# Merge batches (kept by the merge lead)

Each batch contains the ones above it. Builders merge a batch only when the merge lead names it for their change.

## Being landed

| Batch | PR | Exact version | Members | State |
|---|---|---|---|---|
| 17–21 | #3347 | 332991a5 | #3112 #3094 #3100 · #3122 #3288 #3278 #3221 #3201 #3073 · #3059 #3191 #3183 · #3156 #3037 #3146 · #3225 #3209 #3229 #3222 #3268 #3249 | **live since 09:24Z**, master 01896793 |
| 22–26 | #3355 | f03f762c | #3110 #3121 #3285 #3286 #3287 · #3283 #3275 #3208 #3152 · #3281 #3282 #3297 #3311 #3259 #3302 #3349 · #3066 #3176 #3181 #3293 #3182 · #3330 #3316 #3078 #3154 | **live since 11:42Z**, master 4f40cbb7 |
| 27 | #3364 | 4a891adb | #3144 #3322 #3300 #3318 #3329 #3303 #3356 | **live since 15:03Z**, master 631971ac |
| 28 | #3370 | 876567d1 | #3313 #3332 #3220 | **live since 17:47Z**, master d9a21851 |
| - | #3044 | 19437a50 | #3044 alone | **live since 21:55Z**, master adeff468 |
| 29 | #3403 | c0d0929b | #3325 #3298 #3321 #3380 #3381 #3387 #3388 #3373 | **live since 23:14Z**, master 2886bb70 |
| 30 | #3405 | 737bb38c | #3213 #3257 #3340 #3341 #3348 #3398 #3400 | **live since 00:14Z, 25 December**, master f3af7ee1 |
| 31 | #3406 | c75de8e3 | #3074 #3075 #3114 #3118 #3120 #3123 #3125 #3174 | **live since 01:56Z**, master c995519a; removals checked |
| 32 | #3412 | d56d61dc | #3185 #3211 #3407 | **live since 02:00Z**, master 47b552ed; removals checked |
| 33 + 34 | #3424 | 04ceb3c0 | #3164 #3264 #3326 #3337 · #3064 #3198 | **live since 03:50Z**, master 9d57adb9; removals checked |
| 35 + 36 | #3425 | 37bf0f63 | #3108 #3187 · #3280 #3308 #3319 | **live since 04:33Z**, master e79fa898; removals checked. One rerun: a test of #3108 leaves a file behind that another test trips over; the fix is in batch 37 |
| 37 | #3432 | 0ef0a1ff | #3126 #3305 #3415 | **live since 05:06Z**, master 2ef1382b; removals checked |
| 38 | #3434 | e64f99fb | #3248 #3333 #3346 #3361 #3367 #3369 | **live since 06:32Z**, master 915fb2f8; removals checked |
| 39 | #3435 | ae27dd89 | #3342 #3345 #3358 #3362 | **live since 06:49Z**, master 00cbaa0a; removals checked |
| 40 | #3438 | b3283388 | #3309 #3360 #3363 #3372 #3375 #3376 #3402 | **live since 08:01Z**, master 9a5bf2d7; removals checked |
| 41 | #3440 | 71cf98c7 | #3177 #3227 #3294 #3310 | **live since 08:17Z**, master 4b5717fd; removals checked |
| 42 | #3441 | 072a6b75 | #3080 #3099 #3131 #3133 #3159 #3436 | **live since 11:27Z**, master a8b91306; removals checked |
| 43 | #3442 | d8830586 | #3115 #3128 #3158 #3239 #3371 | **live since 11:30Z**, master 4c565684; removals checked |
| 44 | #3451 | 2de419dd | #3270 #3377 | **live since 18:56Z, 28 December**, master 786edd91; removals checked |
| 45 | #3452 | 244e7240 | #3077 #3323 #3354 #3366 | **live since 19:42Z, 28 December**, master b34de5c0; removals checked. One rerun: a stopwatch test |
| 46 | #3462 | af763a03 | #3142 #3197 #3199 #3204 #3212 #3215 #3459 | **live since 22:19Z, 28 December**, master 723f3e58; removals checked |
| 47 | #3465 | a88e1834 | #3219 #3261 #3357 #3386 | **live since 22:25Z, 28 December**, master 1f6b93c5; removals checked |
| 48 | #3476 | 694bf5aa | #3143 #3166 #3168 #3192 #3193 #3194 #3195 #3446 #3461 #3467 #3065 | **live since 23:58Z, 28 December**, master 5a0e1ec4; removals checked |
| 49 | #3477 | b8e759c7 | #3068 #3072 #3153 #3379 #3393 #3409 #3410 #3421 | **live since 00:23Z, 29 December**, master 3aaf50a5; removals checked |
| 50 | #3481 | 546f78aa | #3180 #3344 #3353 #3359 #3413 #3457 #3460 | **live since 01:11Z, 29 December**, master 751a493a; removals checked |
| 51 | #3483 | 1db38461 | #3085 #3188 #3395 #3414 | **live since 02:07Z, 29 December**, master 8f0f1df4; removals checked |
| 52 | #3487 | 06c6370d | #3081 | **live since 05:10Z, 29 December**, master b527a39d; removals checked |
| 53 | #3491 | 9eb4b4b1 | #3218 #3247 #3267 #3382 #3389 #3426 #3429 | **live since 05:13Z, 29 December**, master 21fe9b3e; removals checked; #3267 closed by hand (its last commit was only a merge of master) |
| 54 | #3506 | 7f16fc6a | #3396 #3428 #3453 #3456 #3060 #3463 | **live since 08:37Z, 29 December**, master 1d5c169d; removals checked |
| 55 | #3507 | c3767560 | #3427 #3433 #3334 #3474 #3478 | **live since 08:46Z, 29 December**, master 51203623; removals checked |
| 56 | #3511 | 6f18fbbf | #3086 | closed: its content went live with batch 57 |
| 57 | #3512 | 4d169991 | #3086 #3475 #3492 #3509 #3510 | **live** 12:25Z as aa2b44ff; full test green on the same content; premerge ok; removals checked |
| 58 | #3513 | a4c157d1 | #3496 | its content went live with batch 59; alone it was red twice on one test that depends on load |
| 59 | #3515 | 6cfe2666 | #3496 #3444 #3454 #3472 #3488 #3501 #3479 #3480 #3486 #3502 #3471 #3514 | **live** 14:16Z as ea7245f6; full test green at the first run on the same content; premerge ok; removals checked and confirmed on the PR |
| 60 | #3518 | e684c56f | #3312 #3320 #3422 #3490 #3504 #3505 | closed: #3504 breaks 44 tests of test_chain_feedback_run.py together with master |
| 67 | #3533 | a2b3ed6a | #3516 #3528 #3443 #3419 #3469 #3532 | **closed, never land**: #3516 and #3351 disagree on a damaged note |
| 68 | #3540 | d9174275 | #3420 #3482 #3536 | **live** 02:59Z 30 Dec, master 6bab9e3d |
| 69 | #3542 | cca373f0 | #3290 #3493 #3466 #3538 #3494 #3539 | **live** 03:57Z 30 Dec, master ac4f72b3 |
| 70 | #3550 | 55dee5f2 | #3365 #3384 #3397 #3495 #3399 #3092 #3534 #3543 #3544 #3548 | **live 06:20Z 30 Dec, master 6d3dc7ef** |
| 71 | #3554 | bb21403f | #3277 #3299 #3230 #3450 #3545 #3549 | closed 07:57Z 30 Dec without a merge: a study took too long; built again with #3450's new head |
| 72 | #3557 | d37774a7 | #3551 #3555 #3553 #3419 #3469 #3535 #3549 | **live 08:58Z 30 Dec, master 97395856** |
| 73 | #3558 | 8b1794a0 | #3516 #3528 #3443 #3532 #3546 | **live 09:04Z 30 Dec, master 87926ac9** |
| 74 | #3562 (closed) | 979b30a2 | #3541 #3552 | never lands; both are in batch 76 |
| 75 | #3565 (closed) | 1ef80025 | #3277 #3299 #3230 #3450 #3545 #3563 | never lands: green, but a gate file would land in a version nobody reviewed; #3563 is in batch 77, the group gets new heads |
| 76 | #3566 (closed) | 5740ccef | #3541 #3552 | never lands (stood on batch 75); run cancelled by the coordinator |
| 77 | #3568 | f5769cf7 | #3563 #3541 #3552 | **live 14:19Z 30 Dec, master 9bb1ddb1** |
| 78 | #3570 | 373d73e0 | #3277 #3299 #3230 #3450 #3545 | **live 14:41Z 30 Dec, master 1111b389** |
| 79 | #3573 | d33c55c8 | #3537 #3468 #3564 #3569 | closed, replaced: #3564 has a new head |
| 79 | #3575 | 6d97ef15 | #3537 #3468 #3564 #3559 #3571 #3569 | closed, red: #3559 against the driver qa_investment_case |
| 79 | #3578 | 31ca72ca | #3537 #3468 #3564 #3571 #3574 #3577 #3569 | closed, red: #3468 against test_investment_case_tripwires |
| 80 | #3580 | 19834752 | #3368 #3378 #3576 #3572 | closed: held #3468 through batch 79 |
| 79 | #3581 | 89e7dcdc | #3537 #3564 #3571 #3574 #3559 #3577 #3569 | closed: #3571 without the renewed templateParity.generated.json |
| 80 | #3582 | 4fd7f2c4 | #3368 #3378 #3576 #3572 | closed: held #3571 through batch 79 |
| 79 | #3584 | c6bab626 | #3537 #3564 #3574 #3559 #3577 #3569 | landed 19:33Z 30 Dec as 30abbcc6 |
| 80 | #3585 | 39f6717b | #3368 #3378 #3576 #3572 | closed: #3572 moves a pinned digest of the export |
| 80 | #3586 | 7b4d625e | #3368 #3378 #3576 | closed: green, but blocked by premerge over a test name |
| 81 | #3588 | 3d2eafd7 | #3445 #3449 #3489 #3567 | closed: built on #3586 |
| 80 | #3589 | ed917703 | #3368 #3378 #3576 | landed 23:13Z 30 Dec as 919ebc2c |
| 81 | #3590 | 15335680 | #3445 #3449 #3489 #3567 | landed 23:18Z 30 Dec as bea8550d |
| 82 | #3592 | c589bb8f | #3591 #3561 #3571 #3374 #3572 | landed 02:03Z 31 Dec as cf449f89 |
| 83 | #3595 | c46da1c8 | #3593 #3470 #3484 #3579 | landed 02:44Z 31 Dec as afd1f0c6 |
| 84 | #3596 | d36f462a | #3485 #3583 | **live** 03:52Z 31 Dec, master 01dbd662 |
| 85 | #3599 | ba63669e | #3468 #3352 #3597 | **live 07:06Z 31 Dec, master 20b89ef8** |
| 86 | #3610 | b73309a2 | #3598 #3560 | closed: #3560 makes the sensitivity analysis several times slower, its test hit the 300 s limit |
| 87 | ~~#3624~~ | 16d6562b | with #3607 | closed: #3607's tool missing in the family manifest |
| 88 | ~~#3641~~, ~~#3645~~ | d888a25c, e8016a24 | with #3600, #3608 | closed: #3600's journey scripts; built on #3624 |
| 87 | #3646 | 56ee9ee1 | #3598 #3306 #3556 #3603 #3609 #3611 #3612 | LIVE 11:59Z 31 Dec, master 11a35113 |
| 88 (old) | #3647 | 8943df7c | #3315 #3327 #3301 #3614 #3623 #3618 | CLOSED: #3327 @ac702d04 fails test_battery_fade.py (many random sites) |
| 88 | #3676 | 8b2c2d61 | #3301 #3614 #3623 #3618 #3635 #3383 | **closed, never landed**: #3635 and #3383 have failing tests, #3301 fails with #3600 |
| 88 | #3686 | 1235a841 | #3614 #3623 #3618 #3630 #3602 #3619 #3637 #3607 #3625 #3638 #3651 | LIVE 15:12Z 31 Dec, master 05fac5e4 |
| 89 | #3684 | 47e478bd | #3600 | **closed**: built on #3676 |
| 89 | #3687 | d4767d86 | #3600 (holds #3656 @82082a04) | LIVE 15:35Z 31 Dec, master 68114034 |
| 90 | #3697 | 82efc205 | #3383 #3685 #3675 #3639 #3631 | LIVE 17:45Z 31 Dec, master c0985aa5 |
| 91 | #3698 | 2be04b15 | #3224 #3256 | **closed**: #3224 fails tests of master |
| 92 | #3718 | 645292c7 | #3704 #3660 #3662 #3664 #3666 #3679 #3681 #3688 | **closed**: #3666 fails two tests of master |
| 92 | #3726 | 6e47cfb2 | #3704 #3660 #3662 #3664 #3679 #3681 #3688 #3711 | **live** 31 December 20:27Z, 0a0a2c9c |
| 93 | #3727 | 4e2eeb74 | #3301 #3695 #3635 #3186 #3659 #3672 #3673 #3683 #3652 #3701 #3655 | **closed**: #3186 fails a frontend test |
| 93 | #3732 | d0be640c | #3729 #3301 #3695 #3635 #3659 #3672 #3673 #3683 #3652 #3701 #3655 #3315 #3327 #3634 #3648 #3643 | **closed**: #3634 leaves a generated file stale |
| 93 | #3739 | a4e844e7 | #3729 #3301 #3695 #3635 #3659 #3672 #3673 #3683 #3652 #3701 #3655 #3315 #3327 #3648 #3643 | **live** 31 December 23:58Z, c8aecf96 |
| 94 | #3743 | 8280055e | #3740 #3654 #3658 #3702 #3703 #3717 #3669 #3674 #3678 #3682 #3691 #3693 #3700 #3696 | **live** 1 January 00:05Z, 951c152f |
| 95 | #3746 | 3261c676 | #3745 #3224 #3186 #3666 #3653 #3694 #3649 #3723 | **closed, never land**: #3186 met an old test value (repaired by #3751), #3694 refused text in saved results |
| 95 | #3752 | f48a3433 | #3751 #3724 #3745 #3224 #3186 #3666 #3653 #3649 #3723 | **live** 1 January 02:42Z, bab0341b |
| 96 | #3749 | 0c2138c7 | #3747 #3710 #3715 #3608 #3613 #3714 #3707 #3719 #3699 #3708 | **never land**: holds #3746; four causes: #3751, #3694, #3719 (test names), #3699 (one pinned row); #3613 needs #3665 |
| 96 | #3758 | 19eae0e8 | #3747 #3710 #3715 #3608 #3714 #3707 #3719 #3708 | **live** 1 January 05:01Z, 5f46227c |
| 97 | #3762 | a1c24d96 | #3613 #3692 #3677 #3256 #3606 #3604 #3617 #3272 #3690 #3736 #3665 #3731 #3734 #3735 #3689 #3634 | **closed, never land**: #3731 and #3736 each miss an entry in a list a rule test reads |
| 97 | #3765 | 286adba5 | #3613 #3692 #3677 #3256 #3606 #3604 #3617 #3272 #3690 #3665 #3734 #3735 #3689 #3634 | **closed, never land**: #3692 changes a note test_close_in_start_year.py compares whole |
| 97 | #3767 | 9c11b44f | #3613 #3677 #3256 #3606 #3604 #3617 #3272 #3690 #3665 #3734 #3735 #3689 #3634 | **live** 1 January 05:49Z, 2a0923e4 |
| 98 | #3773 | 3bd5706f | #3769 #3754 #3741 #3730 #3713 #3733 #3720 #3742 #3721 #3709 #3712 #3722 #3725 #3744 #3737 #3731 #3736 #3764 | **closed, never land**: #3741 and #3725 each fail tests |
| 98 | #3785 | bc43dcaa | #3769 #3754 #3730 #3713 #3733 #3720 #3742 #3709 #3712 #3731 #3736 #3764 | **live** 1 January 09:29Z, 1bd6e6a0 |
| 99 | #3780 | 45ba0397 | #3748 #3738 #3728 #3667 #3680 #3716 #3705 #3706 #3392 #3692 #3768 | **closed, never land**: #3748 #3692 #3667 #3680 each fail a test |
| 99 | #3789 | d4b35d2d | #3760 #3777 #3738 #3728 #3716 #3705 #3706 #3392 #3768 | **live** 1 January 09:54Z, 2d2dd9ca |
| 100 | #3795 | a06385fe | #3692 #3699 #3670 #3408 #3667 #3680 #3721 #3725 #3744 #3722 #3737 #3750 | closed: #3408 back for a repair |
| 101 | #3798 | 8636d092 | #3741 #3778 #3629 #3650 #3763 #3694 #3753 #3755 #3759 #3761 #3756 #3757 | testing, on batch 100; closed: #3753 and #3759 back for a repair |
| 100, version 2 | #3807 | e5a3d572 | #3784 #3692 #3699 #3670 #3667 #3680 #3721 #3725 #3744 #3722 #3737 #3750 | **live** 1 January 13:48Z, 25351ecf |
| 101, version 2 | #3808 | eab550d4 | #3741 #3778 #3629 #3650 #3763 #3694 #3755 #3761 #3756 #3757 #3790 #3776 #3774 #3775 #3797 #3791 | **live** 1 January 13:58Z, e09511f5 |
| 102 | #3814 | 7232d8af | #3657 #3640 #3642 #3644 #3803 #3805 #3748 #3786 #3771 #3772 #3779 #3782 #3793 #3796 #3770 #3753 #3759 | closed: #3657 stopped one test |
| 102, version 2 | #3823 | aa04c855 | #3640 #3642 #3644 #3803 #3805 #3748 #3786 #3771 #3772 #3779 #3782 #3793 #3796 #3770 #3753 #3759 | testing, on master e09511f5 |
| 103 | #3819 | 208bf2fa | #3622 #3626 #3627 #3671 #3804 #3802 #3792 #3794 #3781 | will be closed: holds the old 102; version 2 follows |
| 66 | #3531 | e39461ca | #3351 | **live** 22:48Z, master 73d9cac8 |
| 65 | #3530 | aef68b05 | #3504 #3431 #3418 #3291 | **live** 22:41Z, master 43e327ff; one Gridspine job repeated (slow machine, 40-minute limit) |
| 64 | #3529 | fd31db6f | #3291 #3290 #3418 | **closed, never land**: stood on batch 63 |
| 63 | #3527 | 383a4b0c | #3420 #3482 #3504 #3419 #3469 #3431 | **closed, never land**: #3420 (#3482) and #3419 (#3469) each break an existing test |
| 62 | #3526 | 48becca4 | #3500 #3517 #3520 #3522 #3411 #3417 | **live** 19:20Z, master 2be80f1e; replaced #3524 and #3525 (#3516 and #3418 failed) |
| 61 | #3523 | 8f28cbc9 | #3312 #3320 #3422 #3490 #3505 #3458 | **live** 16:55Z, master a4619cc9 |

A batch lands when its full test is green on exactly the content that goes live: `git merge-tree --write-tree origin/master <head>` equals the head's own tree (SAME-TREE-1). Then premerge from a new checkout of master. A real failure in master's own run stops the next landing until it is explained.

## Built (branches claude/batch-1222-92 and claude/batch-1228-93 to 98, batch 55: claude/batch-1228-99-1), in landing order

The older branches claude/batch-1222-93 to 99 are out of use: they hold #3475. The first batch after #3086 takes #3475, #3479, #3480 (tests, GK app open) and #3471 (merges master itself first). Batches 48 to 55 land as built, then #3086 alone. From then on nobody joins by hand in a batch: a PR with a conflict merges master itself.

State of 29 December, 02:08Z. The version is the branch's head; every branch passes `test/test_ci_backend_filter.py`.

| Batch | Branch | Exact version | Members | Open |
|---|---|---|---|---|

## Next steps, in order

1. **Landing goes on (since 28 December, 17:05Z).** Batches 1 to 45 are live; the full test of master b34de5c0 is running.
2. Batches 44 and 45 are being tested, two at once; the next PR opens when one of them has landed.

A landing may stop the run on master that is still going; the newest one counts (MASTER-RUN-1). Look at its jobs before each landing.

## Not in a batch yet

Heads as of 28 December. "GK", "2nd", "SEC", "UX", "FIN" name the verdict that is still missing on that head.

- After #3351 @925b8765 (2nd): #3365 #3384 #3397
- One verdict short: #3399 @cb3a53e6 (2nd), #3401 @e4abb0bc (2nd; after #3374), #3411 @55eee25e (2nd), #3431 @cd698e35 (2nd), #3428 @df9a6c6e (2nd), then #3445 @dd2b5675 (2nd), #3443 @235e55cd (2nd), #3334 @4fbdf537 (2nd), #3396 @c5a5dfbf (2nd), then #3408 (new head)
- Two short: #3374 @a9c617b7 (SEC renewal, 2nd), #3444 @c6ba894e (SEC, 2nd), #3448 @bb2b00ff (SEC, 2nd), #3186 @7ecf71cf (GK, 2nd; set its base to master), #3418 @aab5be19 (2nd; after #3411), #3404 @49dbf753 (2nd; after #3277)
- The campus files, one after the other: #3291 (joins batch 52 now), #3383, #3448, #3224, #3238; then #3256 #3272 and #3216
- New heads to come: #3420 (after #3374), #3419, #3416 (joins #3396's clock), #3392, #3092, #3422 (after #3320)
- #3447 @306828a9 (GK, 2nd), #3454 (on #3444), #3455 (on #3374). #3060 joins batch 53 before its reviews. New: #3430 @66d39ead (after #3377), #3433 @936e3943 (after #3409 and #3357), #3437 @9a00e7ea (after #3390), #3439 (GridSpine GK: one ask), #3446 @8baa1e07, #3449
- After #3277 @da6d4af5 (the engine gatekeeper asks the owner): #3299 @70be0cfe with #3230 @fd7d0634 and #3450 (UX: five texts) (E4-32) in one batch · #3368 #3378 #3385 #3404 · #3324 · #3314 #3328 #3331 #3343 · #3295 #3317 #3390 #3391. #3312 waits the same way, then #3320.
- Approved, waiting for another PR or number: #3276 (after #3243), #3304, #3301, #3290 with #3352, #3296, #3231 with #3357, #3315 and #3327 (2nd renewal)
- #3427 (after #3195): not before the owner has seen its table of figures
- #3067, #3082, #3065, #3086 (new head first)

## Engine revision numbers

Live: 9 (#3270). Since 28 December a number is given at landing: #3277 keeps 10. Every other PR with a new number takes the next free one when its batch is built, #3374 first, with a short renewal by GK A2. The numbers the PRs carry now reserve nothing. If the owner's yes on #3277 is not there by 06:00Z on 29 December, #3374 goes first with 10 and #3277 gets a new number.

## Without a run of their own

Every PR that lands in a batch carries the label `lands-in-batch` and gets its full test only there. #3367 and #3369 land in the same batch. The first group of 28 December follows FINISH-FIRST-1: approved changes first.

To settle: my small commits in batches 45 to 52 are with the app and engine gatekeepers (batch 49: 512af31c, e096e4a1, 97c073ea, eba5e626, c6b1d5d1; batch 50: a6b55f7c, 70c7ade9, c3ae96d0; batch 51: dd2e6c07; batch 52: 6aba3fef, dd6a251d). The guide page load.critical_load.md is in batch 50 now (UX OK).

Batches 42 and 43 were tested twice with the same content: #3436 had brought master at batch 37 in, so premerge found two merge bases. Before opening a batch PR, check that `git merge-base --all origin/master <head>` prints one commit; with more, compare the deletions against each.
