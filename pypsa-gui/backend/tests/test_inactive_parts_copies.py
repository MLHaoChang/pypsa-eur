"""gridspine's copy of the switched-off parts' correction is the app's, function by function."""

import inspect

from gridspine.producers import inactive_parts as gridspine_copy
from services.solver import inactive_parts as app_copy


def _functions(module) -> dict[str, tuple[str, str]]:
    """Per function and class its docstring and its code; the two linters lay a docstring out differently."""
    return {
        name: (inspect.getdoc(f), inspect.getsource(f).replace(f.__doc__ or "", ""))
        for name, f in vars(module).items()
        if (inspect.isfunction(f) or inspect.isclass(f))
        and f.__module__ == module.__name__
    }


def test_every_function_of_gridspines_copy_is_the_apps():
    copied, own = _functions(gridspine_copy), _functions(app_copy)
    assert {"install", "_store_constraints", "_active_controls"} <= set(copied)
    assert copied == {name: own.get(name) for name in copied}


def test_the_app_does_not_need_gridspine_for_it():
    """The desktop build ships without gridspine."""
    assert "import gridspine" not in inspect.getsource(app_copy)
    assert "from gridspine" not in inspect.getsource(app_copy)
