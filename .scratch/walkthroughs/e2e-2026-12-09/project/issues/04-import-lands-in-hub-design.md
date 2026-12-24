# 04 A freshly imported grid opens in the Hub design stepper with a raw horizon warning

Status: needs-triage (2026-12-22: not rechecked)

Steps 5 and 6, shots/18-psse-opened. After PSS/E import (14-bus grid) and for the 3-Bus Tutorial, Guided mode opens on "Hub design" (ten sections, energy-hub picks) and a banner reads "Modelled horizon nyears=0.000 is far from 1.0 — this scales CAPEX in the LP via periodized_cost…". A grid-planning user gets hub wording and solver jargon on first open.

Suggested fix: for a non-hub network, Guided opens a grid-appropriate start, and the horizon banner says in plain words what to change. For the UX/UI general area and the Guided results owners; not small.

