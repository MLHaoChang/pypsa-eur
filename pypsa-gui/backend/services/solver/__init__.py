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

It does set two things for every solve of the process: HiGHS leaves its presolve out where a model has
whole-number decisions (`whole_numbers`, E1-39), and a plant whose modules must be planned one by one is planned in
stages (`module_stages`, E1-40).
"""

from services.solver import module_stages, whole_numbers

whole_numbers.install()
module_stages.install()
