# Merge batches (kept by the merge lead)

Each batch contains the ones above it. Builders merge a batch only when the merge lead names it for their change.

## Being landed

| Batch | PR | Exact version | Members | State |
|---|---|---|---|---|
| 17–21 | #3347 | 332991a5 | #3112 #3094 #3100 · #3122 #3288 #3278 #3221 #3201 #3073 · #3059 #3191 #3183 · #3156 #3037 #3146 · #3225 #3209 #3229 #3222 #3268 #3249 | **live since 09:24Z**, master 01896793 |
| 22–26 | #3355 | f03f762c | #3110 #3121 #3285 #3286 #3287 · #3283 #3275 #3208 #3152 · #3281 #3282 #3297 #3311 #3259 #3302 #3349 · #3066 #3176 #3181 #3293 #3182 · #3330 #3316 #3078 #3154 | full test green; waits for master and GK A on a79e9cf8 |

## Built (branches claude/batch-1222-NN)

| Batch | Branch | Exact version | Members | Open |
|---|---|---|---|---|
| 27 | 70 | d564e61a | #3144 #3322 #3300 #3318 #3329 #3303 | nothing |
| 28 | 71 | be16029b | #3313 #3332 | nothing |
| 29 | 73 | cb1ce1ef | #3325 #3298 #3321 | Security on #3321, GK on one test line |
| 30 | 74 | b27a45de | #3213 #3340 #3341 #3348 #3257 | nothing |
| 31 | 75 | 3acdff36 | #3174 with #3118 #3125 #3114 #3123 #3120 #3074 #3075 | Security, second pass |

## Planned, in this order

A PR goes into the next batch as soon as its reviews are in on its last version; one that is late moves back.

1. #3187 (joins batch 31 first), #3280 → #3308 → #3319, #3323 (meets #3332 in three files) → #3354
2. Batch 32 = claude/batch-1222-77 @486f4c20 (join-a: #3185 #3211)
3. Batch 33 = claude/batch-1222-76 @ff817bbc (join-b: #3264 #3326 #3164 #3337), with #3126 once it holds this batch; then join-c (#3305), the form PR of #3126, E4-56
4. #3198 → #3358 → E6-24, #3108, #3064, #3227, #3345
5. #3342, #3346 (both need batch 30), #3351 and #3357 (need batch 29)
6. #3158 → #3239 → #3115 → #3243 → #3276
7. #3216 → #3291
8. #3099 → #3131 → #3133 → #3159 → #3315, #3327, #3248, #3231; #3333
9. #3177 → #3294 → #3310 → #3312 → #3320; #3334; #3344 → #3353 → #3359
10. #3270 → #3277 → #3299 → #3324, #3295; after #3277: #3314 → #3328 → #3331 → #3343
11. #3309 → #3273; #3218 → #3247; #3224 → #3256 → #3272 → #3336

Not in a batch: #3044 with #3067 and #3082 (own full test).
Waiting for the owner's word on the engine gatekeeper's approval: #3230, #3277, #3309, #3312.

## Engine revision numbers

4 = master · 5 = #3264 #3326 #3337 · 6 = #3164 · 7 = #3126 · 8 = E4-56 · 9 = #3270 · 10 = #3277 · 11 = #3299 · 12 = E4-32 · 13 = E4-38 · 14 = #3304 · 15 = E4-42 · 16 = #3301 · 17 = E4-34/36 · 18 = E4-52 · 19 = E4-40 · 20 = #3243 · 21 = E4-43 part 2 · 22 = DC-GAS-SOURCE-2 · 23 = issue 34 · next free: 24
