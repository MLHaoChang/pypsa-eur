# Merge batches (kept by the merge lead)

Each batch contains the ones above it. Builders merge a batch only when the merge lead names it for their change.

## Being landed

| Batch | PR | Exact version | Members | State |
|---|---|---|---|---|
| 17–21 | #3347 | 332991a5 | #3112 #3094 #3100 · #3122 #3288 #3278 #3221 #3201 #3073 · #3059 #3191 #3183 · #3156 #3037 #3146 · #3225 #3209 #3229 #3222 #3268 #3249 | **live since 09:24Z**, master 01896793 |
| 22–26 | #3355 | f03f762c | #3110 #3121 #3285 #3286 #3287 · #3283 #3275 #3208 #3152 · #3281 #3282 #3297 #3311 #3259 #3302 #3349 · #3066 #3176 #3181 #3293 #3182 · #3330 #3316 #3078 #3154 | **live since 11:42Z**, master 4f40cbb7 |
| 27 | #3364 | 4a891adb | #3144 #3322 #3300 #3318 #3329 #3303 #3356 | **live since 15:03Z**, master 631971ac |

## Built (branches claude/batch-1222-NN)

| Batch | Branch | Exact version | Members | Open |
|---|---|---|---|---|
| - | #3044 | 2c016e44 | #3044 alone | all green, waits for master's run 51637618159 |
| 29 | 73 | 46d3e4f9 | #3325 #3298 #3321 #3380 | nothing |
| 30 | 74 | 0cef9af5 | #3213 #3340 #3341 #3348 #3257 | nothing |
| 31 | 75 | 1c55750b | #3174 with #3118 #3125 #3114 #3123 #3120 #3074 #3075 | one fix for Security on #3174 |

## Planned, in this order

A PR goes into the next batch as soon as its reviews are in on its last version; one that is late moves back.

1. Batch 32 = claude/batch-1222-77 @921ebbdd (join-a: #3185 #3211)
2. Batch 33 = claude/batch-1222-76 @cf2543b8 (join-b: #3264 #3326 #3164 #3337)
3. Batch 34 = claude/batch-1222-78 @d86b755e (#3198 #3064)
4. Batch 35 = claude/batch-1222-79 @40e905e7 (#3108 #3187)
4. Batch 36 = claude/batch-1222-80 @567fd9ae (#3280 #3308 #3319)
4. Batch 37 = claude/batch-1222-81 @ec65ac00 (#3126 #3305)
4. Batch 38 = claude/batch-1222-82 @7353f698 (#3361 #3248 #3346 #3333; next #3367 #3369)
4. Batch 39 = claude/batch-1222-83 @4ac026b2 (#3345 #3362 #3358 #3342), complete
4. Batch 40 = claude/batch-1222-84 @2c8e7e52 (#3363 #3360 #3375 #3309 #3376 #3372), complete
4. Batch 41 = claude/batch-1222-85 @ffb7ad1a (#3177 #3294 #3310 #3227), complete
4. Batch 42 = claude/batch-1222-86 @b48a4ff5 (#3099 #3131 #3133 #3159), one join being read
4. Batch 43 = claude/batch-1222-87 @291f3a97 (#3371 #3128; #3158 #3239 follow)
4. Batch 44 = claude/batch-1222-88 @97269c78 (#3377; next #3270)
4. After it: the island changes #3215 with #3197 #3199 #3212 #3204 #3142, then #3219 #3261
4. Then: #3158 #3239 #3115 #3243 #3276
4. #3323, #3309 → #3273 (both join batch 34 first), #3158 → #3239 → #3115 → #3243 → #3276
5. #3177 → #3294 → #3310 → #3312 → #3320; #3344 → #3353 → #3359; #3334; #3230
6. Join-c (#3305) → #3270 → #3277 → #3299 → #3324, #3295; after #3277: #3314 → #3328 → #3331 → #3343; form PR of #3126, E4-56, #3304
7. #3358 → E6-24, #3227, #3361, #3362
8. #3342, #3346, #3351, #3357 → #3354
9. #3216 → #3291; island chain #3215 #3197 #3199 #3212 #3204
10. #3099 → #3131 → #3133 → #3159 → #3315, #3327, #3248, #3231; #3333
11. #3218 → #3247; #3224 → #3256 → #3272 → #3336; #3360

Not in a batch: #3044 with #3067 and #3082 (own full test, after #3364), then #3065. #3366 is new.
Batch 31 waits for one fix in #3174 (Security). #3277 and #3312 wait for the engine gatekeeper's check of their new heads.

## Engine revision numbers

4 = master · 5 = #3264 #3326 #3337 · 6 = #3164 · 7 = #3126 · 8 = E4-56 · 9 = #3270 · 10 = #3277 · 11 = #3299 · 12 = E4-32 · 13 = E4-38 · 14 = #3304 · 15 = E4-42 · 16 = #3301 · 17 = E4-34/36 · 18 = E4-52 · 19 = E4-40 · 20 = #3243 · 21 = E4-43 part 2 · 22 = DC-GAS-SOURCE-2 · 23 = issue 34 · next free: 24

## Without a run of their own

These get their full test only with their batch: #3367 #3369 (same batch), #3382, #3372, #3371 (name the green test on the PR), #3365, #3384. #3381 goes into batch 29 once approved; #3374 follows #3342.
