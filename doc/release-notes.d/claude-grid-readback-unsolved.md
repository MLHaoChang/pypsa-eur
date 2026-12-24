* Fix(gridspine): A campus check no longer reads pass when an hour or a one-transformer-out case it depends on has no load-flow solution. It reads unknown and names the case, a recommended transformer size says which cases it leaves out, and a study in which no hour solves is refused with a plain message.

* Fix(gridspine): An EMT or PSS/E recording that stops before the end of its test case no longer reads pass. Checks the recording cannot settle read unknown; a violation it shows still reads fail.

* Fix(pypsa-gui): Reading back an imperfect PowerFactory CSV (a blank, non-numeric or absurdly large value, a bus listed twice, an empty file, a file with only its header, a file that is not UTF-8) gives a message naming the file, the row and the column instead of a server error.
