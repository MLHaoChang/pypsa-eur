# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Stored designs retain their result-page bytes across shipped template reads."""

import json
from time import perf_counter
from unittest.mock import patch

import pytest
import yaml

from gridspine.templates import grid_codes, yaml_read
from services.integrated_design import store, words
from tests import test_integrated_design_store as designs

LOADERS = [yaml.SafeLoader]
if hasattr(yaml, "CSafeLoader"):
    LOADERS.append(yaml.CSafeLoader)


@pytest.mark.parametrize(
    "result", [designs.RESULT, designs.LATER], ids=["first", "later"]
)
@pytest.mark.parametrize("loader", LOADERS)
def test_design_view_bytes_match_fresh_parsing(tmp_path, result, loader, monkeypatch):
    monkeypatch.setattr(yaml_read, "FAST_LOADER", loader)
    (tmp_path / "metadata.json").write_text("{}")
    designs._run(tmp_path, result)

    def views():
        return [
            json.dumps(words.view(store.read(tmp_path, now))).encode()
            for now in (None, designs.NOW)
        ]

    def fresh(path):
        return yaml.load(path.read_text(), Loader=yaml_read.FAST_LOADER)

    with patch.object(grid_codes, "read_yaml", side_effect=fresh) as reader:
        expected = views()
        assert reader.called
    assert views() == views() == expected


@pytest.mark.parametrize("loader", LOADERS)
def test_one_hundred_stored_designs_parse_the_shipped_file_once(
    tmp_path, monkeypatch, loader
):
    source = tmp_path / "metadata.json"
    source.write_text("{}")
    designs._run(tmp_path)
    metadata = source.read_bytes()
    projects = [tmp_path / str(n) for n in range(100)]
    for project in projects:
        project.mkdir()
        (project / "metadata.json").write_bytes(metadata)

    monkeypatch.setattr(yaml_read, "FAST_LOADER", loader)
    monkeypatch.setattr(yaml_read, "_PARSED", {})
    with patch.object(yaml, "load", wraps=yaml.load) as parse:
        start = perf_counter()
        states = [store.read(project).state for project in projects]
        elapsed = perf_counter() - start
    assert states == [store.UNKNOWN] * 100
    assert parse.call_count == 1
    parse.assert_called_once_with(grid_codes._DEFAULT.read_text(), Loader=loader)
    assert elapsed < 5, elapsed
