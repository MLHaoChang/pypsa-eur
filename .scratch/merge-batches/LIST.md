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

## Built (branches claude/batch-1222-NN), in landing order

State of 24 December, 23:20Z. A PR goes into the next batch as soon as its reviews are in on its last version; one that is late moves back.

| Batch | Branch | Exact version | Members | Open |
|---|---|---|---|---|
| 30 | 74 | 737bb38c | #3213 #3257 #3340 #3341 #3348 #3398 #3400 | #3405: one job runs again, all others green |
| 31 | 75 | c75de8e3 | #3074 #3075 #3114 #3118 #3120 #3123 #3125 #3174 | #3406: full test runs |
| 32 | 77 | d56d61dc | #3185 #3211 #3407 | #3407 in review; its PR opens next |
| 33 | 76 | 5c014a91 | #3164 #3264 #3326 #3337 |  |
| 34 | 78 | 04ceb3c0 | #3064 #3198 |  |
| 35 | 79 | d74233ce | #3108 #3187 |  |
| 36 | 80 | 37bf0f63 | #3280 #3308 #3319 |  |
| 37 | 81 | 7979ad30 | #3126 #3305 | **on hold**: one small change for sites with several batteries is being written |
| 38 | 82 | 5ddb6c9b | #3248 #3333 #3346 #3361 #3367 #3369 | renewals of #3367 and #3369; #3389 #3396 #3408 may follow |
| 39 | 83 | a67f2b2e | #3342 #3345 #3358 #3362 |  |
| 40 | 84 | 323208c6 | #3309 #3360 #3363 #3372 #3375 #3376 #3402 | nothing |
| 41 | 85 | d0c88f0e | #3177 #3227 #3294 #3310 |  |
| 42 | 86 | f3849b2c | #3080 #3099 #3131 #3133 #3159 |  |
| 43 | 87 | 5f722026 | #3115 #3128 #3158 #3239 #3371 |  |
| 44 | 88 | 07d6980c | #3270 #3377 | #3377: renewals |
| 45 | 89 | 52e819f4 | #3077 #3323 #3354 #3366 |  |
| 46 | 90 | 6fd682cc | #3142 #3197 #3199 #3204 #3212 #3215 | the join is being read |
| 47 | 91 | 52f8ed6b | #3219 #3261 #3357 #3386 | renewals of #3219 and #3261 |
| 48 | 92 | d6d12967 | #3143 #3166 #3168 #3192 #3193 #3194 #3195 | renewals of six |
| 49 | 93 | 0588ef8d | #3379 | starts here; #3359 may follow |

## Not in a batch yet

- Heads or renewals coming: #3153 #3072 #3180 #3060 · #3081 #3085 #3092 #3068 · #3359 #3186 · #3389 #3396 #3408 · #3393 · #3395 · #3384 #3397 · #3374 #3401 · #3399 · #3291 · #3392
- After #3277: #3299 with #3230 and E4-32 · #3368 #3378 #3385 #3404 · #3324 · #3314 #3328 #3331 #3343 · #3295 #3317 #3390 #3391. #3277 and #3312 wait for the engine gatekeeper.
- Approved, waiting for another PR: #3276 (after #3243), #3304, #3301 #3334, #3320, #3218 #3247 #3382, #3290 with #3352, #3267 #3296, #3188 #3224 #3256 #3272
- #3067, #3082, #3065, #3086

## Engine revision numbers

4 = master · 5 = #3264 #3326 #3337 · 6 = #3164 · 7 = #3126 · 8 = E4-56 · 9 = #3270 · 10 = #3277 · 11 = #3299 · 12 = E4-32 · 13 = E4-38 · 14 = #3304 · 15 = E4-42 · 16 = #3301 · 17 = E4-34/36 · 18 = E4-52 · 19 = E4-40 · 20 = #3243 · 21 = E4-43 part 2 · 22 = DC-GAS-SOURCE-2 · 23 = issue 34 · next free: 24

## Without a run of their own

These get their full test only with their batch: #3367 #3369 (same batch), #3382, #3372, #3371 (name the green test on the PR), #3365, #3384. #3381 goes into batch 29 once approved; #3374 follows #3342.
