## Changes proposed in this Pull Request

Where the run sizes the grid connection, the peak check and the readiness facts read the size as entered. A connection entered at 0 MW and sized to 30 MW counted as 0 (E8-15).

- **Solved size.** They now read the size the run chose, in each period the part that is in service then, against the same period's peak. The worst period is named.
- **Before the run** the size is "not known yet". The check passes only where the site's other supply covers the peak without it.
- **Built at 0 MW** reads as "the plan builds no grid connection", not as an entered 0.
- **A fixed connection** counts from its build year on.
- **Limits that are a share of the connection.** The oscillation row, before and after the battery, compares the swing and the connection of the same stage and shows the worst one. With one swing for all stages it passes where the swing fits the smallest size the load runs on, fails where it exceeds the limit on the full size, and is "not decided" in between, with the reason.
- **Limits read at the full size.** The voltage change and the reactive need are largest there. The harmonic rows say which kind of limit they have, a voltage or a share of the current that gets looser for a smaller connection. They say it only where the connection grows by stage.

**No template row changes its value or verdict:** all their connections are fixed, without a build year. All 53 readiness rows are equal before and after in the nine templates measured (the generic site is not among them). The firm import of the staged data center (15 MW) and the staged concentrator (25 MW) now also names its period, 2027.

## Tests

- `tests/test_peak_check_solved_connection.py`: solved, unsized, built at 0, staged and later-built connections; a connection of 10 MW, then 30 MW, with a swing of 0.2 MW and a limit of 1 %: not decided with one swing, fail where the swing is known to be in the first stage.
- `scripts/coord/prepush.sh`: PREPUSH_RESULT

## Not covered

- The reliability engines' own reading of staged links is a separate pull request (E5-26).

Release note: `doc/release-notes.d/claude-peak-check-solved-connection.md`.

Session: session_01G7qCunu65TwcJf3FSH2pXE

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCunu65TwcJf3FSH2pXE
