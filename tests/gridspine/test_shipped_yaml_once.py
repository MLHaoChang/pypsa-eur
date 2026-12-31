# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
Shipped templates share parsing work. Every caller owns its whole result.
"""

import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

import pytest
import yaml

from gridspine.templates import grid_codes, yaml_read

from .test_shipped_yaml import SHIPPED

LOADERS = [yaml.SafeLoader]
if hasattr(yaml, "CSafeLoader"):
    LOADERS.append(yaml.CSafeLoader)


@pytest.mark.parametrize("loader", LOADERS)
def test_each_shipped_file_is_parsed_once_including_interleaved_reads(
    loader, monkeypatch
):
    expected = {path: yaml.load(path.read_text(), Loader=loader) for path in SHIPPED}
    monkeypatch.setattr(yaml_read, "FAST_LOADER", loader)
    monkeypatch.setattr(yaml_read, "_PARSED", {})
    with patch.object(yaml, "load", wraps=yaml.load) as parse:
        for _ in range(2):
            for path, data in expected.items():
                result = yaml_read.read_yaml(path)
                assert result == data and repr(result) == repr(data)
        assert parse.call_count == len(SHIPPED)
        for path in SHIPPED:
            parse.assert_any_call(path.read_text(), Loader=loader)


@pytest.fixture
def shipped(tmp_path, monkeypatch):
    monkeypatch.setattr(yaml_read, "SHIPPED", tmp_path.resolve())
    monkeypatch.setattr(yaml_read, "_PARSED", {})
    path = tmp_path / "codes.yaml"
    path.write_text("a: [{values: [one]}]")
    return path


def test_eight_callers_own_their_nested_values(shipped):
    barrier = Barrier(8, timeout=10)

    def read(number):
        barrier.wait()
        values = yaml_read.read_yaml(shipped)["a"][0]["values"]
        values.append(number)
        barrier.wait()
        return values

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert list(pool.map(read, range(8))) == [["one", n] for n in range(8)]
    assert yaml_read.read_yaml(shipped)["a"][0]["values"] == ["one"]


def test_changing_loader_reparses_even_without_libyaml(shipped, monkeypatch):
    class OtherLoader(yaml.SafeLoader):
        pass

    yaml_read.read_yaml(shipped)
    monkeypatch.setattr(yaml_read, "FAST_LOADER", OtherLoader)
    with patch.object(yaml, "load", wraps=yaml.load) as parse:
        yaml_read.read_yaml(shipped)
        parse.assert_called_once_with(shipped.read_text(), Loader=OtherLoader)


def _change(path):
    stat = path.stat()
    path.write_text(path.read_text().replace("one", "two"))
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert path.stat().st_size == stat.st_size
    assert path.stat().st_mtime_ns == stat.st_mtime_ns


def test_same_file_time_and_size_still_detect_a_shipped_edit(shipped):
    assert yaml_read.read_yaml(shipped)["a"][0]["values"] == ["one"]
    _change(shipped)
    assert yaml_read.read_yaml(shipped)["a"][0]["values"] == ["two"]
    assert len(yaml_read._PARSED) == 1


def test_parse_errors_are_retried_and_never_reuse_a_good_result(shipped):
    yaml_read.read_yaml(shipped)
    shipped.write_text("a: [")
    with patch.object(yaml, "load", wraps=yaml.load) as parse:
        for _ in range(2):
            with pytest.raises(yaml.YAMLError):
                yaml_read.read_yaml(shipped)
        assert parse.call_count == 2


def test_project_codes_use_the_bounded_reader_every_time(tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    profile = grid_codes.load_grid_code("eu_rfg_dcc_ce", raw=True)
    for project, title in [(first, "one"), (second, "six")]:
        project.mkdir()
        (project / "local.yaml").write_text(yaml.safe_dump({**profile, "title": title}))

    def title(project):
        return grid_codes.load_grid_code("local", extra_dirs=[project])["title"]

    with patch.object(yaml_read, "load_yaml", wraps=yaml_read.load_yaml) as bounded:
        assert title(first) == title(first) == "one"
        assert title(second) == "six"
        _change(first / "local.yaml")
        assert title(first) == "two" and title(second) == "six"
        assert bounded.call_count == 5
