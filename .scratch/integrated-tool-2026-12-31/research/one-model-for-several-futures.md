# One model for several futures

Preliminary prototype. The solve timings and dimensions are measured. The
per-future cost allocation and missed-load fields still need independent
verification before they can support a design or product decision.

Prototype measurements for issue 112, using the shipped template builder seam
(`project_templates.eh_templates.BUILDERS`) and the pinned environment:
PyPSA 1.1.2, linopy 0.8.0 and HiGHS 1.16.1. The smoke tool is
`pypsa-gui/backend/smoke/one_model_futures.py`; it is not application code.

## What was verified

PyPSA 1.1.2's `Network.set_scenarios` duplicates static and time-dependent
component data under a scenario index and stores normalized scenario weights.
The one-future `--check` run compares the native common model with a separately
built and solved model (objective and extendable capacities). It passed for
`eh_microgrid`, 168 hours. A deliberate first run exposed a bad boolean
MultiIndex selection in the prototype and failed before correction; the
corrected run passed.

The tool scales load, gas/diesel marginal cost, and solar/wind availability in
deterministic futures. It solves each future separately, then one weighted
common model. Every solve uses one Highs thread and runs serially. JSON output
is kept in `/workspace/scratch/154-*`, outside the checkout.

## Measurements

The representative-week runs are in `/workspace/scratch/154-microgrid-{2,3,5}.json`
and `/workspace/scratch/154-datacenter-3.json`; the one-future parity result is
`154-check2.json`. Each records per-unit capacities, objective, reconstructed
investment, weighted operating cost, missed load, build/solve seconds and peak
RSS. The full-year two-future run on the smaller `eh_microgrid` template is
`154-microgrid-2-year.json`; it completed below the 6 GiB / 60 minute guard.

The common design uses one capacity vector for all futures. Its reported cost
per future is the common investment plus that future's operating cost; missed
load is derived from post-solve bus balance. The objective decomposition is
also recorded as investment plus weighted operating cost. Storage-specific
objective terms are retained in the authoritative objective residual rather
than silently dropped from the table.

## Limits found and user view

This prototype does not combine the stochastic scenario index with the app's
multi-period investment-period model, whole-unit commitment, or commercial
rules. The app's current commercial bindings explicitly reject one-model
scenario networks at `services/commercial/lp_bindings.py:1910` and `:2111`;
the relevant site facts and built-rings paths read the scenario flag but do not
construct such a network. These are app rules on this checkout, not a claim
that every PyPSA model rejects them. PyPSA 1.1.2's `set_scenarios` itself
raises `NotImplementedError` when scenarios are changed a second time.

A user-facing version would show one common design, its investment and
operating cost, and a row for each future with cost premium versus that
future's own best design and missed load. It should state that this is a
common first investment under weighted futures, not “calculate all projects
at once”.

## Proposal

Do not expose this in the app yet. Keep the prototype as an engineering
measurement until the multi-period, commitment and commercial rules have
explicit semantics and the objective residual has a product-level cost
breakdown. If offered later, limit it to single-period continuous LP templates,
one solver thread, explicit scenario weights, and the per-future cost table.
