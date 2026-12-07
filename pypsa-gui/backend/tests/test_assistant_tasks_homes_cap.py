# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""LC-50: the task-to-project map is bounded, least recently used out."""

from services import assistant_tasks


def test_homes_is_bounded_and_evicts_the_least_recently_used(monkeypatch):
    monkeypatch.setattr(assistant_tasks, "_HOMES_MAX", 3)
    monkeypatch.setattr(assistant_tasks, "_HOMES", assistant_tasks.OrderedDict())
    for name in ("a", "b", "c"):
        assistant_tasks._remember_home(name, "p-" + name)
    assistant_tasks._remember_home("a", "p-a")  # touch: b is now the oldest
    assistant_tasks._remember_home("d", "p-d")
    assert list(assistant_tasks._HOMES) == ["c", "a", "d"]
    assert len(assistant_tasks._HOMES) == 3
