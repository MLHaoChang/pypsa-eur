# An unusual value is confirmed before the run

Status: ready-for-agent
Blocked by: 101; the owner's answer on how warnings are confirmed
Size: 2 PRs: server about 500, page part about 400
Can start before the new pages: server yes, after 101; the page part with task 52's slice 2 and the owner's yes to the new design

Owner, 31 December 2026: PRE-RUN-CHECK-1. Facts: `../solve-years.md` (master 20b89ef806). Builder track: **Checks**. Led by: planning lead; page part: page lead. Reviewed by: GK app, SP18, Security (a route changes), Design check for the page part.

## What

Replaces: "Warnings never block Run" (W3, `flow_service.py:47`) and the line of `../orders/52-guided-step-14-check-and-calculate.md` "only a missing or wrong input blocks", for unusual values only.

Three kinds of findings, one field `kind` on each item:
- **missing or wrong:** stops the run. As today.
- **unusual value** (out of the usual range, a result that will be partial, a choice with a known cost such as N-1 with a long run time): the run starts only when the user has confirmed it. A confirmation is today's stored acknowledgement (`flow_acks.json`, with the value's hash), so a changed value asks again and an unchanged one doesn't.
- **assumed or template value, unseen step:** never stops; listed and counted, as task 52 says.

Each of today's warnings is put into one of the last two kinds, in one table in `flow_sections.py` beside its section; a new warning without a kind fails a test.

**Server:** every start route (plan, study, loops, integrated design, queue) refuses with the list of unconfirmed unusual values. The start may carry "confirmed" with the hashes the user saw; the server confirms exactly those and refuses if another one has appeared since. The assistant starts a run through the same route and shows the same list in its card (rule 8); it never confirms by itself.
**Page part:** on the check page, unusual values stand above Calculate with one sentence each and a link to the field; the button reads "Confirm n and calculate". A read-only member sees them and can't confirm.

## Done when

- No run of any kind starts with an unconfirmed unusual value, also from the queue, the assistant and the outside tools.
- A value confirmed once and not changed doesn't ask again; changed, it does.
- All templates as delivered start without a question, or the question is right; the list of what each template asks goes to the owner.

## Tests

Per start route: unusual value, refused; confirmed, starts; value changed, refused again. Mutant: accept any hash.

## Found while building the rules (CODEX-C, CX-011, 31 December 2026)

Two points for the part that connects the rules (not in CX-011's files):

1. `validation_service.py:1562` writes `p_max_pu` with three decimals and `flow_service.py:947` uses that text as the value: 1.1001 and 1.1002 then share one confirmation, although the input changed. The confirmation needs the full value.
2. Two findings `capex_budget_asset_not_covered` can share code and an empty name; `flow_service.py:1649` stores only the first. Every confirmed finding must be stored.

Each needs an end-to-end test: change the input after confirming, and confirm two findings of one kind.
