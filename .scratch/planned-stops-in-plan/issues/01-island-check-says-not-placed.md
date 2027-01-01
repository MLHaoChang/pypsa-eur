# The island check and island study don't pass on the "not placed" lines

Status: needs-triage

A plan says which planned stops of process units it could not place
(`planned_stops_not_in_plan`). The island check and the island study solve with
the placed stops but don't pass those lines on to their results.

GK's ruling (d) on PR #3667 (comment 8252830411): fine for now, for the reason
given there; written here so it isn't lost.
