GK plan for the four contract/close PRs (E5-26, E5-09, E5-20, E5-12)
Merge order: #3143 -> E5-26, E5-09 (either first) -> E5-20 (contains both). #3166 -> E5-12. #3166 needs #3143 first. #3168 needs #3143; #3166 and #3168 share case_rules lines.
Reviewers per PR: finance (3) figures and rules; (18) code and tests; UX (68) the new notes, and for E5-20 the "start year" field.
E5-26: without_contracts() must feed the solve, the cache key AND the cash; own config untouched; a kept contract is whole; rule contract_on_new_plant reaches fixed fees only.
E5-09: credit only for the party that receives the export revenue; outside buyers first; refusal limit on the plant's total; solve_ppa ignores the credit line.
E5-20: first year from the plant actually built; indexation without base year; the E5-09 credit in the contract's own years; hash unchanged when start_year is empty.
E5-12: only the first investment moves; tax reads the typed close; no new rate demanded; the stored-case rule reads start years from the network.
