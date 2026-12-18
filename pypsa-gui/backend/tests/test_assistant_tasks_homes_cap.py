# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""LC-50: the task-to-project map is bounded, least recently used out."""

import pytest
from fastapi import HTTPException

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


def test_a_read_keeps_the_entry_past_the_next_insert_at_the_cap(monkeypatch):
    from services import chat_tools

    monkeypatch.setattr(assistant_tasks, "_HOMES_MAX", 2)
    monkeypatch.setattr(assistant_tasks, "_HOMES", assistant_tasks.OrderedDict())
    assistant_tasks._remember_home("old", "p-old")
    assistant_tasks._remember_home("new", "p-new")

    class Stop(Exception):
        pass

    def stop():
        raise Stop

    monkeypatch.setattr(chat_tools, "_acting", stop)
    with pytest.raises(Stop):  # the home was found, the lookup went on
        assistant_tasks._read_home("old")
    assistant_tasks._remember_home("third", "p-third")
    assert list(assistant_tasks._HOMES) == ["old", "third"]


def test_an_unknown_task_home_is_task_not_found():
    with pytest.raises(HTTPException) as exc:
        assistant_tasks._read_home("no-such-task")
    assert exc.value.status_code == 404
