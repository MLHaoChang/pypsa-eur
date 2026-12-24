# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""No new template name or data-centre word in an engine (package G, G1). The rules are in ``smoke.template_names``."""

import pytest

from smoke import template_names as T


@pytest.mark.parametrize(
    "code, lines",
    [
        ('if tid == "eh_datacenter":\n    pass', ['if tid == "eh_datacenter":']),
        ("eh_site.build()", ["eh_site.build()"]),
        ('x = "eh_microgrids"', []),  # another word
        ('x = f"the {n} data centre"', ['x = f"the {n} data centre"']),
        (
            'x = "Data-center load"\ny = "datacentres"',
            ['x = "Data-center load"', 'y = "datacentres"'],
        ),
        (
            "UPS_MW = 3\nIT_LOAD = 4\nups_loss = 5\nCUPS = backups_x",
            ["UPS_MW = 3", "IT_LOAD = 4", "ups_loss = 5"],
        ),
        ("eh_microgrid_x = 1", ["eh_microgrid_x = 1"]),
        ("p = it_load + it_loads", ["p = it_load + it_loads"]),
        ('x = "the IT load"', ['x = "the IT load"']),
        ('x = "it loads the file"', []),  # the verb
        ('x = "a UPS"\ny = "ups"\nz = "UPSET"', ['x = "a UPS"']),
        ("# a data centre\nx = 1  # eh_microgrid", []),
        ('x = "UPS"  # why', ['x = "UPS"']),  # a reworded comment changes nothing
        (
            '"""A data centre."""\n\n\ndef f():\n    """IT load."""\n\n\nclass C:\n    "UPS"',
            [],
        ),
        ('x = """one\n  a data centre\nthree"""', ["a data centre"]),
        ('x = 1\n"""a UPS, no docstring"""', ['"""a UPS, no docstring"""']),
        ('a = "UPS"\na = "UPS"', ['a = "UPS"', 'a = "UPS"']),  # each one counts
        ('x = "UPS", "UPS"', ['x = "UPS", "UPS"']),  # one line once
    ],
)
def test_what_counts_as_a_name(code, lines):
    assert T.lines_in(code) == lines


@pytest.fixture
def small(tmp_path, monkeypatch):
    """One engine module and an empty store."""
    root, store = tmp_path / "repo", tmp_path / "store"
    (root / "engine/sub").mkdir(parents=True)
    store.mkdir()
    module = root / "engine/sub/a.py"
    module.write_text('x = "eh_microgrid"\n')
    monkeypatch.setattr(T, "ROOT", root)
    monkeypatch.setattr(T, "STORE", store)
    monkeypatch.setattr(T, "ENGINES", ("engine",))
    monkeypatch.setattr(T, "LEFT_OUT", ("engine/left_b.py",))
    return module


def test_a_new_line_is_named_until_it_is_stored(small):
    (problem,) = T.problems()
    assert (
        "engine/sub/a.py" in problem
        and 'x = "eh_microgrid"' in problem
        and T.COMMAND in problem
    )
    T.write()
    assert T.problems() == []
    small.write_text('x = "eh_microgrid"\ny = "eh_microgrid"\n')
    (problem,) = T.problems()
    assert 'y = "eh_microgrid"' in problem and 'x = "eh_microgrid"' not in problem


def test_one_line_out_and_another_in_does_not_pass(small):
    T.write()
    small.write_text('x = "eh_site"\n')
    assert len(T.problems()) == 2


def test_a_line_that_moves_passes(small):
    T.write()
    small.write_text('def f():\n    x = "eh_microgrid"\n')
    assert T.problems() == []


def test_a_module_that_is_gone_or_clean_leaves_no_stored_file(small):
    T.write()
    small.write_text("")
    assert "no longer there" in T.problems()[0]
    small.unlink()
    (problem,) = T.problems()
    assert "engine/sub/a.py" in problem
    T.write()
    assert T.problems() == [] and not list(T.STORE.iterdir())


def test_a_new_module_is_found_and_one_left_out_is_not(small):
    T.write()
    small.with_name("left_b.py").write_text('x = "UPS"\n')
    assert len(T.problems()) == 1  # another folder
    small.with_name("left_b.py").unlink()
    (small.parents[1] / "left_b.py").write_text('x = "UPS"\n')
    assert T.problems() == []


def test_the_engines_name_no_template_beyond_what_is_stored():
    assert T.problems() == []


def test_every_module_left_out_exists():
    assert [f for f in T.LEFT_OUT if not (T.ROOT / f).is_file()] == []


def test_the_real_templates_are_the_ones_looked_for():
    from project_templates import eh_templates

    assert set(T.template_ids()) == {*eh_templates.TEMPLATE_META, "eh_site"}
