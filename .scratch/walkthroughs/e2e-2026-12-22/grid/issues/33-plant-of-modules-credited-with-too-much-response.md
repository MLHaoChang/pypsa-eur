# A plant of modules is credited with too much response

Status: done
Severity: major
Rank: A
Review: GK A
Area: solver (found in the review of #3444; on master too)

## Evidence

A plant of 3 modules of 20 MW (`p_nom = 60`, `p_nom_mod = 20`, on/off decisions) that gives 52 MW.

- "Cover the loss of a unit" credits it with 128 MW of response. It has 8 MW.
- The operating reserve asks for 26 MW; the plan holds 8 MW.

## What is wrong

For a unit with modules, PyPSA's status counts the modules that run (0 to 3). `services/solver/scuc.py` and `services/solver/operating_reserve.py` multiply it by the size of the whole plant (`p_nom`), not of one module (`p_nom_mod`). With a size to choose, the plant's size limits the credit, but modules that are off seem to count too (read in the code, not run).

## Wanted

- The response of a plant is that of its running modules, in both places, for a fixed size and for a size to choose. The ramp rows read the same product.
- Stored plans that this changes read out of date (`solve_rules`).

## Answer (GK A)

The loss of such a plant is one module that runs. Its other running modules respond, each as far as it can ramp.
