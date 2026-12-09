# PSS/E and PowerFactory case lists are sorted as text: hour 0, 109, 111, 12, 13, 135, 159, 167, 83

Status: ready-for-agent
Severity: minor
Area: grid (e2e walkthrough 2026-12-09)

## What I saw

Grid study results > Grid code & connection > 'PSS/E case' (and 'PowerFactory case'). Nine cases are listed as 'Period 2030, hour 0 / 109 / 111 / 12 / 13 / 135 / 159 / 167 / 83'. The backend sorts the bundle folders by name (`_psse_bundle_dirs`), and `p2030_h109` sorts before `p2030_h12`.

## Why it matters

The cases are the island critical hours a TSO engineer picks from. A list that jumps 0, 109, 111, 12 reads as broken and the chat tool sees the same order.

## Suggested fix

Fix small: sort the folders by (period, hour) as numbers in `_psse_bundle_dirs`, with a test (hours 9, 10, 100 come out in numeric order).
