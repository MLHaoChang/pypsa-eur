# Merge batches (kept by the merge lead)

Each batch contains the ones above it. Builders merge a batch only when the merge lead names it for their change.

## Being landed

| Batch | PR | Exact version | Members | State |
|---|---|---|---|---|
| 17–21 | #3347 | 332991a5 | #3112 #3094 #3100 · #3122 #3288 #3278 #3221 #3201 #3073 · #3059 #3191 #3183 · #3156 #3037 #3146 · #3225 #3209 #3229 #3222 #3268 #3249 | full test green; waits for master's run |
| 22–26 | #3355 | f03f762c | #3110 #3121 #3285 #3286 #3287 · #3283 #3275 #3208 #3152 · #3281 #3282 #3297 #3311 #3259 #3302 #3349 · #3066 #3176 #3181 #3293 #3182 · #3330 #3316 #3078 #3154 | full test running |

## Built (branches claude/batch-1222-NN)

| Batch | Branch | Exact version | Members | Open |
|---|---|---|---|---|
| 27 | 70 | d564e61a | #3144 #3322 #3300 #3318 #3329 #3303 | nothing |
| 28 | 71 | be16029b | #3313 #3332 | nothing |
| 29 | 73 | cb1ce1ef | #3325 #3298 #3321 | Security on #3321, GK on one test line |
| 30 | 74 | b27a45de | #3213 #3340 #3341 #3348 #3257 | nothing |
| 31 | 75 | 3acdff36 | #3174 with #3118 #3125 #3114 #3123 #3120 #3074 #3075 | Security, second pass |

## Planned, in this order

1. #3187 (ready), #3280 → #3308 → #3319, #3323 (#3323 meets #3332 in three files)
2. Reliability joins a, b, c (#3185 #3211 · #3264 #3326 #3164 #3337 · #3305)
3. #3126 (after the joins), then its form PR, then E4-56
4. #3198, #3108, #3064, #3227; #3158 → #3239 → #3115 → #3243 → #3276
5. #3099 → #3131 → #3133, #3159 → #3315, #3327, #3248, #3231
6. #3177 → #3294 → #3310; #3334; #3344 → #3353
7. #3270 → #3277 → #3299 → #3324; after #3277: #3314 → #3328 → #3331 → #3343
8. #3216 + #3291; #3224 → #3256 → #3272 → #3336; #3354 after #3323

## Engine revision numbers

4 = master · 5 = #3264 #3326 #3337 · 6 = #3164 · 7 = #3126 · 8 = E4-56 · 9 = #3270 · 10 = #3277 · 11 = #3299 · 12 = E4-32 · 13 = E4-38 · 14 = #3304 · 15 = E4-42 · 16 = #3301 · 17 = E4-34/36 · 18 = E4-52 · 19 = E4-40 · 20 = #3243 · 21 = E4-43 part 2 · 22 = DC-GAS-SOURCE-2 · 23 = issue 34 · next free: 24
