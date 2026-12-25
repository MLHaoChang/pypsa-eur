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

A batch lands when its full test is green on exactly the content that goes live: `git merge-tree --write-tree origin/master <head>` equals the head's own tree (SAME-TREE-1). Then premerge from a new checkout of master. A real failure in master's own run stops the next landing until it is explained.

## Built (branches claude/batch-1222-NN), in landing order

State of 25 December, 03:25Z. The version is the branch's head; every branch passes `test/test_ci_backend_filter.py`.

| Batch | Branch | Exact version | Members | Open |
|---|---|---|---|---|
| 44 | 88 | 2de419dd | #3270 #3377 | #3377 @8f7fd290: four renewals (what changed since 293986ae: the workbook's verdict sentence, the page journeys' words, a declaration) |
| 45 | 89 | 244e7240 | #3077 #3323 #3354 #3366 |  |
| 46 | 90 | 14d895a5 | #3142 #3197 #3199 #3204 #3212 #3215 | second pass (18) reads the join |
| 47 | 91 | 1a40b9bc | #3219 #3261 #3357 #3386 | complete |
| 48 | 92 | e5206e6a | #3143 #3166 #3168 #3192 #3193 #3194 #3195 | complete |
| 49 | 93 | ec6dec90 | #3068 #3072 #3153 #3379 #3393 #3409 #3410 #3421 |  |
| 50 | 94 | 9b6e810d | #3180 #3344 #3353 #3359 #3413 |  |
| 51 | 95 | 068589b1 | #3085 #3188 #3395 #3414 | tests of 375 files are green; joins to be read: #3085 with #3359, and #3395 |
| 52 | 96 | bab094b4 | #3081 | starts here; same tests; the join in solver_service.py and commit 6aba3fef (typed_topology.py) are to be read |

## Next steps, in order

1. **Landing has stopped after batch 43, as agreed.** Batches 1 to 43 are live, and the full test of master 4c565684 is green.
2. Next is batch 44 (branch 88). Batch 44 needs four renewals on #3377, batch 50 a second pass on #3413; both wait for the coordinator or for 28 December, 17:00Z.

A landing may stop the run on master that is still going; the newest one counts (MASTER-RUN-1). Look at its jobs before each landing.

## Not in a batch yet

- Ready for the next batch: #3365 #3384 #3397 (after #3351)
- One verdict short: #3399, #3401 (after #3374), #3404 (after #3277 and others), #3411, #3291, #3418 (after #3411), #3060, #3186 (set its base to master)
- New: #3431, #3429, #3426, #3428, #3445 (after #3428), #3443, #3444 (needs Security too), #3277 and #3299 (new heads), #3447 (after batch 52), #3448 (order with #3383), #3450 (E4-32; with #3299 and #3230 in one batch, after #3277)
- Heads coming: #3092 · #3238 (joins the cable rule; not in 94) · #3374 at a9c617b7 (holds batch 52; lands after numbers 10 to 23, or those get numbers above its 24) · #3389 #3396 #3408 · #3392 · #3416 (joins #3396's clock) · #3419 · #3420 (after #3374) · #3422 (after #3320) · #3383 (after #3291)
- After #3277: #3299 with #3230 and E4-32 · #3368 #3378 #3385 #3404 · #3324 · #3314 #3328 #3331 #3343 · #3295 #3317 #3390 #3391. #3277 and #3312 wait for the engine gatekeeper.
- Approved, waiting for another PR: #3276 (after #3243), #3304, #3301 #3334, #3320, #3218 #3247 #3382, #3290 with #3352, #3267 #3296, #3224 #3256 #3272
- #3427 (after #3195): not before the owner has seen its table of figures
- #3067, #3082, #3065, #3086

## Engine revision numbers

4 = master · 5 = #3264 #3326 #3337 · 6 = #3164 · 7 = #3126 · 8 = #3377 · 9 = #3270 · 10 = #3277 · 11 = #3299 · 12 = E4-32 · 13 = #3368 · 14 = #3304 · 15 = #3390 · 16 = #3301 · 17 = E4-34/36 · 18 = #3378 · 19 = #3385 · 20 = #3243 · 21 = E4-43 part 2 · 22 = DC-GAS-SOURCE-2 · 23 = #3391 · 24 = #3374 · 25 = #3404 · 26 = E4-17 and E4-16 · 27 = the full rule for several batteries · 28 = claude/cable-length (on #3390) · next free: 29

## Without a run of their own

Every PR that lands in a batch carries the label `lands-in-batch` and gets its full test only there. #3367 and #3369 land in the same batch. The first group of 28 December follows FINISH-FIRST-1: approved changes first.

To settle before batches 49 and 50: a reviewer reads 512af31c and e096e4a1 (batch 49: three test files record their solve inside the project, needed since #3153; tests only). Batch 50 lacks the guide page load.critical_load.md, so tests/test_catalogue_guide.py fails there.

Batches 42 and 43 were tested twice with the same content: #3436 had brought master at batch 37 in, so premerge found two merge bases. Before opening a batch PR, check that `git merge-base --all origin/master <head>` prints one commit; with more, compare the deletions against each.
