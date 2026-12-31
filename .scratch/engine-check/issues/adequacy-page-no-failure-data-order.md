# The Adequacy page's next step: missing failure data should come before the assumed ranges

Status: needs-triage
Severity: minor, wording only
Found: review note of #3486, for the next change to the page

In `AdequacyTab.tsx` (`next`), a verdict that is not a fail shows `assumed.text` whenever the study has assumed ranges. For an undecided verdict where the missing failure data is what holds it back (`summary.no_failure_data_holds`), that reason should stand first, as `headline.ts` and `services/adequacy/verdict_line.py` already treat it.
