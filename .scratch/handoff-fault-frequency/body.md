## Changes proposed in this Pull Request

_AI-generated description._

In the reliability simulation a battery covered for a failed unit or connection at once, without anything in the project saying that it can. Now it counts as help against an overloaded or full grid connection only where the project states an automatic control that starts it within seconds, with its own chance to fail (owner decisions BATTERY-RELIEF-1 and -2).

```text
one step, one draw
  something is out, a grid connection is up, and the load exceeds what is left?
    no   -> the battery serves as before (also: every connection out, off the grid, cut-off section)
    yes  -> it gives what it would have given with nothing out (planned peak shaving)
            the rest: only with a stated control that watches every connection in use and starts this time
```

- **The figure the other way stands beside the result** (`batteries.beside`), from the same draws. When the app can't tell which connection limits the site, the range covers both figures and a goal reads as met or missed only when both agree.
- **Five optional fields on a battery** (StorageUnit and Store): control, connections it watches, start time (at most 60 s), chance to fail, source. Same limits through the API, the bulk edit, the workbook and the assistant. Renaming a connection renames it in the batteries that watch it.
- **Two Links that are one cable or transformer** (`physical_connection`) fail together, so one connection drawn as two Links gives the result of one. The form field for it comes with #3120, so this merges after #3120.
- **Engine revision 3** marks an older energy hub study as out of date where this may change it.
- The reserve margin and the outage sweep are not changed. Their notes say that they still count the batteries in full.

**Contains #3111** until that merges. Review the diff against its branch.

**Before and after**, through the app: every figure compared on the nine templates is the same. The figure changes where a battery had to cover for a failure. Two connections of 60 MW, 80 MW of load and a battery of 25 MW and 100 MWh: 102.2 h/yr before, 173.7 after, 109.3 with a control that fails in 10 % of its starts. The full list is in `.scratch/battery-relief/before-after.md`. **The owner sees it before this merges.**

**Two rulings go beyond the owner's decisions**, and the list names both: a battery always counts for planned maintenance, and it is not counted after a failure when the app can't tell which connection limits the site.

**Not in this PR**
- The form, its texts and the guides: the next PR. Until then the fields are set through the API, the workbook or the assistant. The report and the assistant say how each battery counts; the result pages do not yet, so no release should fall between the two PRs.
- Transformers as grid connections: `.scratch/battery-relief/issues/01-real-transformers-as-connections.md`.
- Saved reports and exported workbooks keep their old figures unmarked, as they do for #3111: `.scratch/battery-relief/stored-figures.md` lists every place.
- Other gensets still pick up at once when one fails.

**For the engine reviewer:** the loops take a connection only by its role or its grid-side bus. A site where only a Link's carrier says "grid" is therefore "not known" there, and the energy hub study refuses it.

**Time and memory**, on a quiet machine
- Certificate of the staged data centre: 10 s and about 575 MB, before and after.
- Worst case, where the second figure is needed (two connections of 60 MW, one year, 1,000 draws, the simulation alone): 0.7 s and 410 MB before, 2.4 s and 477 MB after.

**Mutation check:** still running on the changed engine files. The survivors, or why they change nothing, go here before the review verdicts.

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly.
- [ ] The description is human-written and any AI-generated content is marked. (AI-written, and marked.)

**If applicable:**
- [ ] Changes in configuration options are reflected in `scripts/lib/validation`.
- [ ] For new data sources or versions, [these instructions](https://pypsa-eur.readthedocs.io/en/latest/data_sources.html) have been followed.
- [ ] New rules are documented in the appropriate `doc/*.md` files.

Session: session_01G7qCujZiBEkeCEKka7LKRG

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCujZiBEkeCEKka7LKRG
