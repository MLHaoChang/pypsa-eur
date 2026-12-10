# Figure tables other than the headline ones declare no right_columns

Status: ready-for-agent
Severity: polish
Area: reports (follow-up of #2512)
Source: UX 2 (1) on #2512

## What

The report viewer now right-aligns the columns a table lists in `right_columns` and sets only those in the mono font. Tables that declare none (for example the template assumptions "Value" column) show their figures left-aligned in the text font, unlike the headline tables.

Fix: declare `right_columns` on the other figure tables where the writer builds them (`services/reports/chapters.py`, `evidence.py`), leaving the evidence hash alone (the declaration is applied at assembly).
