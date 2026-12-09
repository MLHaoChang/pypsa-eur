# 06 A fork of a planning project keeps its kind

Status: done

A scenario fork (`create_scenario`) and the study option forks (`services/study/forks.py`) do not copy `project_kind`, so a fork of a planning → dynamics project comes out as a plain capacity-expansion project, and issue 01 leaves `gridspine/` out of forks for that reason. With this issue a fork keeps its base's kind and carries `gridspine/` without `run/` (`project_contents.TABLE`: add `FORK` to the `gridspine` entry with `skip={FORK: ("run",)}`). The forked study's dispatch-source paths name the base project; decide whether the fork keeps or clears them.

Journey fit: decide/compare (scenario forks) for planning projects, Expert.

## Comments

Triage 2026-12-01: decide whether a fork keeps or clears the base's dispatch-source paths; the rest is specified.

**2026-12-08** Owner decision PIO06-FORK-1: a fork clears the base's dispatch-source paths; the user re-picks a source.

Decided 2026-12-08 (PIO06-FORK-1): a fork keeps the base's `project_kind` but clears the dispatch-source paths (`from_dispatch`, `from_network`, `from_external`, `from_external_loads`); the user re-picks a source in the fork. Built: `project_contents` carries `gridspine` in `FORK` (skip `run`), `create_scenario` copies the kind, `gridspine_service.clear_dispatch_source_in_dir` runs on both fork paths.
