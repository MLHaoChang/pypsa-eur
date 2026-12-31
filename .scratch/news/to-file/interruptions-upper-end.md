# The upper end of the interruption count when the grid connection has planned maintenance

Status: needs-triage

Found on #3331 (d4ade06c922270c3bb2bac1c41e7ad303da83cef). Where the connection to the grid has planned maintenance or changes by the hour, and the grid can supply less than the connection can carry, the upper end can be too low. Test case: one outage gives 4,380 interruptions a year, the upper end says 2,242. The result names the case and no goal reads as reached, so nothing passes wrongly. Wanted: an upper end that holds in this case too. Reviews: GK A2, second pass.
