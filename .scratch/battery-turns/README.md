# Checks for the count of interruptions (#3314, #3328, #3331, #3343)

Run from `pypsa-gui/backend` with `PYTHONPATH=$PWD:<repo root> OMP_NUM_THREADS=1`. HiGHS must be 1.16.1:
`python -c "import highspy;print(highspy.Highs().version())"`.

- `search.py 61 300 mixed plants run-up` and `search.py 62 300 none plants`: every single outage of random small sites is simulated and held against the upper end (`most_by_one_outage`). "else above" must be 0.
- `template_counts.py out.json`: the counts of all nine templates, 1,000 draws, seed 0. Compare with `template_counts_d4ade06c.json`. After #3656 (new failure data) they may move; then compare the count's figures with and without the join and explain the difference.
- `related_tests.txt`: the 199 backend test files to run on the joined head.
- `app_path.py`: a template's study through the app's own path, for the figures in #3343. Copy it to `tests/test_zz_app_path.py` on that branch; set `APP_OUT` and `APP_TIDS`. Do not commit it there.
- `app_path_long.py`, `app_path_templates.py`, `app_path_hub.py`: older variants of `app_path.py`, kept as they were; they fit older branches.
