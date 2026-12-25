# E5 contract and money-year fixes: where they stand

Chain on batch 30, each PR holds the ones before it: #3143 (E5-08, 10), #3166 (E5-24), #3192 (E5-26), #3193 (E5-09), #3168 (E5-23), #3194 (E5-20), #3195 (E5-12). #3195 also holds batch 90.

- Approvals wanted on each head: finance, second pass, UX. #3143 has all three on 5a2317ae.
- The merge lead builds the finance batch from #3195's head; the batch's full test covers all seven.
- After the chain: the money-year PR (`claude/money-year-2`) with the nine templates measured again, shown to the owner before it merges; it assumes a 20-year tax class for the switchgear.
- Then a small PR: the hash test for sensitivities, "-report currency 11 m" without a recorded currency, and the Expert page's EUR fallback.
