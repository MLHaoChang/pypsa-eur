# One results header instead of six rows

Status: needs-triage
Size: M
Changes an owner decision: No. The card groups, tabs and their ids stay.

## What was seen

In Expert, Results stacks a title with subtitle, a project line, the groups, the group's name again, its tabs, their views and a Horizon filter row. On Dispatch at 1440x900 the page body starts 324 px down. In the prototype it starts at 201 px, which gives 123 px back to the chart.

## What it should do

- [ ] One title line carries the source, window and period.
- [ ] Tabs and views share a row; the Horizon filter is a control at its right end. While it filters, the standard "Showing for … Clear" chip shows.
- [ ] Each state GroupHeader carries today gets a named home:
  - out of date: a line above the tab's content, in the standing words "Out of date: the inputs changed after the last run. Run again to see the figures.", shown once;
  - failed run: a line in the same place, "Did not complete: …", with the hint it has today;
  - past run: the title line's source text, "From the run of <start>", in place of "from the latest solve";
  - investment case not run yet: the pill stays, on the Investment case tab.
- [ ] Narrow widths scroll or wrap without hiding a tab.

## Notes

The prototype hides GroupHeader in Expert, so none of these states show in it.

## Shots

![03-header-before](../shots/03-header-before.small.png)
![03-header-after](../shots/03-header-after.small.png)
