# Start-to-report smoke proof

From `pypsa-gui/backend` in the project's Python environment, run one template at a time.

```bash
python -m smoke.start_to_report eh_datacenter --out /tmp/eh-datacenter-proof --json
```

The available template IDs are `eh_datacenter`, `eh_microgrid`, and `eh_h2_hub`. Use an empty output directory to retain the saved project, `report.docx`, `stages.json`, and `worker.log`. Omit `--out` for a throwaway run. The exit code is 0 when all six stages pass, 1 on a refused or failed stage, and 2 on an unknown template or CLI syntax error. The stage verdict and reason identify where to look first. Warnings from preflight appear in the stage reason.

The POSIX worker uses the shipped representative week, one solver thread, a 5 GB address-space limit, and a 20 minute wall deadline. A Python audit hook blocks non-Unix sockets and DNS calls through Python's socket module. The network-blocked proof used a separate kernel filter. The worker uses fixed report text marked `[no model in this run]`. Provider key variables are removed from the invoking process and excluded from the worker environment. Explicit provider addresses in the invoking environment and the saved LLM profiles must point to localhost. The worker uses isolated app data and ignores local credentials and dotenv settings.

The report includes an explicit **Saved solve results** table alongside the shipped report chapters. The table records the saved solver status, system cost, per-asset sizes with their units, and missed load. A solve with a positive value of lost load must have a finite missed-load total in its saved capture. A captured zero is valid. Checks compare each row in the written Word file at the precision of the shipped report formatter.

See [first-run.md](first-run.md) for the first-run evidence.
