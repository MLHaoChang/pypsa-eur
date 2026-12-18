# Report: eight sections say "run the study first (the Goal step in Guided, Results → Reliability in Expert)" on a site type with no reliability verdict

Status: done (#2499)
Severity: major
Area: reports (e2e walkthrough 2026-12-09)

## What I saw

Eight sections (Cost at target, Sizing, Redundancy options, Optimisation levers, Techno-economic summary, Headline results, Prices and costs, Study pipeline and more) print `no Energy Hub ReferenceDesignReport has been stored — run the study first`. The Guided Results step for the same project says "No reliability verdict for this site type" and offers no study to run. The sentence names an internal class and sends the user to a step that does not exist for this site. 15 'Not established' notes in a 21-page PDF.

Why it matters: the instruction cannot be followed; the report reads as unfinished.

Suggested fix: for site types without a reliability study, drop these sections (SC-15 lists unsupported chapters as gaps; confirm the owner wants them listed here) and reword the rest without the class name.
