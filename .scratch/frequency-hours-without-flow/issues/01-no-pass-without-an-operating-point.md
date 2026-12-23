Status: ready-for-agent

# No frequency event passes on an island load flow that does not hold

Follows issue 02 of `island-flow-limits`. The check of every hour (E3-09) already counts such an
hour as not judged and names it. Left were three places that still read as a pass:

1. The rows of E1, of the stored energy after it, and of planned islanding (E6). They run on the
   import without losses. A pass becomes empty with "not checked: the island load flow does not
   hold: ...". A failure keeps its figures and limit, and its note says what they rest on. The
   tables of stored energy and of planned islanding get a `note` column for it. Closed tie only:
   with an open tie the hour already fails.
2. The settings search. It said how many hours it covers, not why the others are left out. Now the
   page, the hub tile, the report, the workbook, the assistant, the apply card and the refusal say
   it. The status stays as it was: "incomplete" keeps meaning the search's cap.
3. The cuts. `campus_freq_cuts_summary.json` holds at how many hours every event was judged, and why
   not at the others. The cuts section shows it; a run without that file says "not recorded".

For 2 and 3 the reasons are the frequency check's own: `not_judged_hours`, and the hours of the
losses table without a flow (`frequency.no_flow_hours`, which `hour_verdicts` uses too). The second
is needed because an hour that fails counts as judged, also where most of its events never ran.

`EVENT_RULE` goes up, so a stored pass of this kind reads as out of date.

E4 (start from a dead bus) does not start from the island load flow and is unchanged.
