"""Log every network copy, slice or export made while a cost fill is active on it."""

import os
import traceback

import pypsa

LOG = os.environ["COPYSPY_LOG"]


def wrap(name):
    if not hasattr(pypsa.Network, name):
        return
    orig = getattr(pypsa.Network, name)

    def f(self, *a, **k):
        try:
            from services.solver.periodized_costs import fom_is_scaled

            hot = fom_is_scaled(self)
        except Exception:
            hot = False
        if hot:
            st = [
                f"{os.path.relpath(s.filename, os.getcwd())}:{s.lineno}:{s.name}"
                for s in traceback.extract_stack()[:-1]
                if "pypsa-gui" in s.filename or "services" in s.filename
            ]
            with open(LOG, "a") as fh:
                fh.write(
                    f"{name}\t{os.environ.get('PYTEST_CURRENT_TEST')}\t{' < '.join(st[-7:][::-1])}\n"
                )
        return orig(self, *a, **k)

    setattr(pypsa.Network, name, f)


for nm in (
    "copy",
    "__getitem__",
    "__deepcopy__",
    "export_to_netcdf",
    "export_to_hdf5",
    "export_to_csv_folder",
    "export_to_excel",
):
    wrap(nm)
