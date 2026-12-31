# Evidence and working rules for every builder

For all builders, Claude and Codex alike. Reviewers ask for what is missing here. How to run each check is in `VALIDATION.md` of the handover folder (branch `claude/merge-batches-list`, `.scratch/handover/`).

## What the pull request shows

Copy this into the PR body under "Evidence". Leave out a line only with a reason ("no figures change"). Never write "passed" for something that didn't run; write "not run" and why.

```markdown
## Evidence

**Assignment:** CX-001-r1 (or task number) · **Tested commit:** <full sha> · **Base:** <full sha of master>

| Acceptance criterion | Test (file::name) | Result |
|---|---|---|
| ... | ... | passed / failed / not run: why |

**Before and after:** <tests red on the base>, <the same tests green on the tested commit>; failures that are on unchanged master too: <names>
**Deliberate faults (mutants):** <fault> → <test that turned red>, one line each
**Figures checked another way:** <by hand, closed formula, second engine or source; the two numbers and the tolerance>
**Speed and memory:** <measured before / after, machine, repeats; or "not measured, no claim">
**Pages:** <picture before / after, the clicks tried, Guided and Expert>
**Known limits and open risks:** ...

| Level | Command or run | Commit | Result |
|---|---|---|---|
| Local | ... | ... | ... |
| This PR's checks | <link> | ... | ... |
| Full test in the batch | filled in by the merge lead | ... | ... |
```

- The evidence is for the commit it names. After a push, renew the lines that the push can change and name the new commit.
- Two different programs or a hand calculation count as independent. The same code called twice doesn't.
- Long logs, tables and measurements go into a file in Git; the PR links to it.
- What must not be public stays out: private figures, keys, faults that are not public yet.

- This form is the "Evidence" part of the PR body and takes the place of the Before / After lines in the `pr` skill; the skill's other parts stay.
- **Text only** (documents, notes, no code): the tested commit, the checks that ran, and open risks are enough.

## Working with few tokens and little code

Correct results and the required reviews come before every saving.

1. **Look for it first.** Search the code, the installed packages and the open pull requests before you write something new, and name in the PR what you reused. A second version of something that exists is a finding.
2. **Read what you need.** Search, then open the lines around the hit; not whole files, logs or histories.
3. **Small test first, then wide.** The new test, then the file, then the affected tests, then the PR's checks. The full test runs once, in the batch.
4. **Don't try the same thing twice.** After two failures with the same cause: stop, write down what you know, look for the cause or ask. A repeated run needs a new reason.
5. **Measure before you claim** that something is faster or smaller, and give both numbers.
6. **Hand over briefly:** goal, state, next step, open points, links. Link to the evidence, don't copy it and don't retell the history.
