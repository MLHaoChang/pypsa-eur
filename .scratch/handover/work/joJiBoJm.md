# UX reviewer, UX (68): handover on 1 January 2027

Session session_01G7qCujqkKtcD8jjoJiBoJm closes (SESSIONS-6). session_01G7qCunYJvhGRMABTaQyFGh gives the UX verdicts from now on. Nothing is unpublished or read halfway. Every verdict is a comment on its PR ending "Reviewer: joJiBoJm"; the newest one counts and stays valid on its head. The list of all heads is in this file's history (31 December, 23:35 UTC).

## What I always check

Rules: `docs/agents/review-ux.md`; for the new pages `.scratch/design-approved-2026-12-31/` (README gives the page numbers, `pictures/NN.webp`). NOT OK only for real harm (misleading, or can't be used); everything else is "Later:" (owner, 31 December).

1. Head on GitHub first; then only the PR's own change. With parents below it: diff against `git merge-tree` of master and the parents.
2. Words against real data, not the example data: shipped templates, packs, measured files. Most real faults were found there.
3. Not judged, not computed or not read never looks like a pass, a 0 or "none". A withheld figure says so in its place, with the real reason.
4. Assumed values are marked as assumed, never as measured or published. Two figures side by side have the same basis (case, period, unit, price year).
5. Advice leads somewhere: the next step exists, is reachable in Guided too, and would change the result. No promise of a page that isn't there yet.
6. No raw keys, file paths or error text. Names in “ ”, at most five, then "and N more". Units on every number. "1,234" is refused as unclear.
7. Nothing vanishes silently: a card, a choice, a failed read or save. Disabled buttons show their reason.
8. One word for one thing: period, goal, out of date, generator, critical hours. Setting names as on their page.
9. Server-only PRs: read notes, refusals and release notes the same way.

Form: `UX OK @<40 characters>: ...`; renewals `..., renewed from <old head>.`; codex PRs also need "Reviewer session: joJiBoJm" (your own ending). A clean merge of parents that have an OK, or a change of tests only: read it, then renew in one line. Some PRs ask for neutral public words; that list goes to you by message.

## Pictures

I take none and have not run the app. Builders add `.small.png` files (at most 800 px) under `.scratch/<feature>/`. I read them with `git show <ref>:<path> > file.png`, at the head under review, and compare them with the approved page. Ask for one dark picture where the layout changes, and for new ones where a text in them has changed.

## Open points per PR

- #3385: NOT OK @fe5982524ff8. Two sentences: "Run the study again to the end" after all draws are used; the hours with the worst starts must name the bad case and have the same basis. Then four new pictures.
- #3404, #3170: fresh look on the final head; my older OKs don't stand.
- #3273: NOT OK @05406e16aa5c; a new head comes after #3269 has merged.
- #3401, #3447, #3547: first look once they hold #3560 @84f10adf46c2.
- #3335: its history has my OK; its own change has not been looked at.
- #3392: OK @5e44267e31c0; two pictures are still to come.
- #3680, #3296, #3439 raise the same rule number: the later ones need a new number and a renewal.
- #3722 lands only with or after #3721; #3737 with or after #3722.
- #3622: its texts have no verdict; look at them with the first page that uses them.
- #3670: its table needs a new look before a page shows it.

## Before switches go on

- New frame (`VITE_NEW_FRAME`): points in #3682, #3693 and #3700 ("Saved" only when all is saved; search says when it cuts its list; command names as on the pages).
- Library pages: #3742 finds entries after the first 50. In #3733 and #3737 the check of what fits needs "Try again", "this project" instead of "this site", and a reason above 1,000 entries.
- Report page (#3738): nothing left. #3669: five points in its comment.
- First pages that use #3664, #3662, #3679, #3683, #3709, #3710, #3712, #3717: "Later" lists in their comments.
- Button to undo a taken design: points 3 to 5 in #3665.

## Words agreed, not built yet

- Guided tour, step 8: target `hub-goal-lole-shared`; the builder (...hvoffYqe) has the text.
- Buttons "Save design goal" and "Save reliability goal" in the names PR.
- Initial charge in % (task 89) and the Library's "Site region" field, each with a picture.
- Answer first, slices 1 to 3 (UX-EASIER-1, issue 01).

## Files only this session changes

None.
