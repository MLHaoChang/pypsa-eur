"""
The `solver_service` decomposition.

`services/solver_service.py` is carved into this package; see
`docs/superpowers/specs/2026-09-04-backend-god-file-decomposition-design.md`.

This `__init__` deliberately re-exports NOTHING. `services.solver_service` is
the single import surface for everything in here — 40-plus call sites already
import from it, and a second export surface would let new call sites drift onto
the package while the old ones stay on the façade, which is how one module
becomes two half-migrated ones.

Modules here never import from `solver_service`. Dependencies run one way, and
`tests/test_solver_facade_surface.py` enforces it.

It does set nine things for every solve of the process: HiGHS leaves its presolve out where a model has
whole-number decisions (`whole_numbers`, E1-39), the rows of a model keep to the names of the assets
(`label_order`, E1-54), an asset that is always on counts as running in the hour before a window or a stage
(`always_on`, E1-57), a plant whose modules must be planned one by one is planned in stages (`module_stages`,
E1-40), an exact cover of the loss of a module starts from a simpler plan (`cover_start`, issue 37), a solve that
stops at a limit is a plan only with a valid point in hand (`stopped_solves`, E1-56), HiGHS uses a far smaller
regularization where a model has a quadratic cost (`quadratic_costs`), a run that is stopped ends
its solve at once (`own_process`), and no unit has a minimum up or down time of more than a year (`minimum_times`).
"""

from services.solver import (
    always_on,
    cover_start,
    label_order,
    minimum_times,
    module_stages,
    own_process,
    quadratic_costs,
    stopped_solves,
    whole_numbers,
)

label_order.install()
always_on.install()
cover_start.install()  # inside `whole_numbers` and `quadratic_costs`: its first solve needs the same options
whole_numbers.install()
quadratic_costs.install()
own_process.install()
module_stages.install()
stopped_solves.install()
minimum_times.install()
