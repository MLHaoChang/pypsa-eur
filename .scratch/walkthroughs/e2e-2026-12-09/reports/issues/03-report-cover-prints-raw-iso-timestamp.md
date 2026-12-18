# Study report cover prints the raw ISO stamp with microseconds, wrapped mid-number

Status: done (#2443; verified on a built docx: the cover reads "generated 2026-12-10 05:11 UTC")
Severity: polish
Area: reports (e2e walkthrough 2026-12-09)

## What I saw

The cover line of the .docx/.pdf reads `generated 2026-12-08T23:05:25.853771+00:00` and wraps after `2026-12-` in the PDF. Fix: `generated 2026-12-08 23:05 UTC`. Fixed in the fix PR with a docx test.

Why it matters: it is the first line a client reads under the title.
