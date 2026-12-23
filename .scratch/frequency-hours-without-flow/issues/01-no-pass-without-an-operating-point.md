Status: ready-for-human

# No frequency event passes on an island load flow that does not hold

Follows issue 02 of `island-flow-limits`. The check of every hour (E3-09) already counts such an
hour as not judged and names it. Left were three places that still read as a pass:

1. The rows of E1, of the stored energy after it, and of E6. They run on the import without losses.
   A pass becomes empty with "not checked: the island load flow does not hold: ...". A failure keeps
   its figures and limit, and its note says what they rest on. Closed tie only: with an open tie the
   hour already fails.
2. The settings search. It said how many hours it covers, not why the others are left out. The reason
   now comes from the frequency check's `not_judged_hours`. The status stays as it was: "incomplete"
   keeps meaning the search's cap.
3. The cuts. `campus_freq_cuts_summary.json` holds the hours used, of how many, and why the others
   are not. The cuts section shows it; a run without that file says "not recorded".

`EVENT_RULE` goes up, so a stored pass of this kind reads as out of date.

E4 (start from a dead bus) does not start from the island load flow and is unchanged. The table of
stored energy has no column for a reason, so its row is only empty; the row of E1 beside it says why.
