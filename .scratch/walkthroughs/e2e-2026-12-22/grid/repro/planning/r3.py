# ruff: noqa: E402, E731, F403, F405, F811, F841
import warnings

from common import *

warnings.filterwarnings("ignore")
for tag, sc in {"hi": {0: 0.6, 1: 1.6}, "hi2": {0: 0.6, 1: 2.2}}.items():
    run = D / ("run3" + tag)
    shutil.rmtree(run, ignore_errors=True)
    a, b = tables(tag, sc)
    for screen in (False, True):
        try:
            res = run_study(
                StudyConfig(
                    outdir=run,
                    k=1,
                    screen=screen,
                    from_external=a,
                    from_external_loads=b,
                )
            )
            print(tag, "screen", screen, res.selected.to_string())
        except Exception as e:
            print(tag, "screen", screen, type(e).__name__, e)
            s = stage_status(run)
            print(
                s["status"],
                s["bundles"],
                s["selected_hours"],
                {k: v["state"] for k, v in s["stages"].items()},
            )
