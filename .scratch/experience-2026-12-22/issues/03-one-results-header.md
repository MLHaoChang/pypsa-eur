# One results header instead of six rows

Status: needs-triage
Size: M
Changes an owner decision: No. The card groups, tabs and their ids stay.

## What was seen

In Expert, Results stacks a title with subtitle, a project line, the groups, the group's name again, its tabs, their views and a Horizon filter row. On Dispatch at 1440x900 the page body starts 324 px down. In the prototype it starts at 201 px, which gives 123 px back to the chart.

## What it should do

- [ ] One title line carries the source, window and period.
- [ ] Tabs and views share a row; the Horizon filter is a control at its right end and shows when it is filtering.
- [ ] Out-of-date, failed-run and past-run states stay visible (GroupHeader carries them today).
- [ ] Narrow widths scroll or wrap without hiding a tab.

## Notes

The prototype hides GroupHeader in Expert, so its failed and out-of-date words must be rehomed before this ships.

## Shots

![03-header-before](../shots/03-header-before.small.png)
![03-header-after](../shots/03-header-after.small.png)
