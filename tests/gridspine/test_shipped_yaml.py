"""
The YAML files that ship with gridspine, read with libyaml's safe loader
(``gridspine/templates/yaml_read.py``): the same data as PyYAML's own loader.
"""

import importlib

import pytest
import yaml

from gridspine.schema.refusal import UnreadableYaml
from gridspine.templates import (
    campus_assets,
    grid_codes,
    unit_params,
    wecc_generic,
    yaml_read,
)

#: Each shipped file and the function that reads it by default.
SHIPPED = {
    campus_assets.DEFAULT_PATH: campus_assets.load_asset_library,
    grid_codes._DEFAULT: grid_codes._shipped,
    unit_params._DEFAULT: unit_params.load_unit_templates,
    wecc_generic.PATH: wecc_generic.load_generic,
}


def test_every_shipped_file_is_listed():
    assert set(SHIPPED) == set(campus_assets.DEFAULT_PATH.parent.glob("*.y*ml"))


@pytest.mark.parametrize("path", SHIPPED, ids=lambda p: p.name)
def test_both_loaders_build_the_same_data(path):
    # repr too: 1 == 1.0 == True, and a mapping's order does not count in ==
    ours, pure = yaml_read.read_yaml(str(path)), yaml.safe_load(path.read_text())
    assert ours == pure and repr(ours) == repr(pure)


def test_without_libyaml_the_pure_loader_is_used(monkeypatch):
    with monkeypatch.context() as m:
        m.delattr(yaml, "CSafeLoader", raising=False)
        assert importlib.reload(yaml_read).FAST_LOADER is yaml.SafeLoader
        assert yaml_read.read_yaml(wecc_generic.PATH) == yaml.safe_load(
            wecc_generic.PATH.read_text()
        )
    importlib.reload(yaml_read)
    assert yaml_read.FAST_LOADER is getattr(yaml, "CSafeLoader", yaml.SafeLoader)


def test_the_fast_loader_is_a_safe_one():
    with pytest.raises(yaml.YAMLError):
        yaml.load(
            "a: !!python/object/apply:os.getcwd []\n", Loader=yaml_read.FAST_LOADER
        )


def test_a_file_that_is_not_shipped_is_refused_with_pyyamls_own_text(tmp_path):
    f = tmp_path / "campus_assets.yaml"
    f.write_text("cable: [unclosed\n")
    with pytest.raises(yaml.YAMLError) as pure:
        yaml.safe_load(f.read_text())
    with pytest.raises(yaml.YAMLError) as ours:
        campus_assets.load_asset_library(f)
    assert type(ours.value) is type(pure.value) and str(ours.value) == str(pure.value)


@pytest.mark.parametrize("content", [b"a: \xff", b"a: &a [*a]", b"a: " + b"9" * 5000])
def test_a_file_that_is_not_shipped_is_read_with_the_bounds(tmp_path, content):
    f = tmp_path / "campus_assets.yaml"
    f.write_bytes(content)
    with pytest.raises(UnreadableYaml):
        yaml_read.read_yaml(f)


@pytest.mark.parametrize("path", SHIPPED, ids=lambda p: p.name)
def test_a_caller_owns_what_it_gets(path):
    first, pure = yaml_read.read_yaml(path), yaml.safe_load(path.read_text())
    nested = next(v for v in first.values() if isinstance(v, (dict, list)))
    nested.clear()
    assert yaml_read.read_yaml(path) == pure


def test_a_changed_file_is_read_again(tmp_path, monkeypatch):
    monkeypatch.setattr(
        yaml_read, "SHIPPED", tmp_path.resolve()
    )  # as a shipped file, so the fast loader
    f = tmp_path / "codes.yaml"
    for name in ("one", "two"):
        f.write_text(f"profiles: {{{name}: {{}}}}\n")
        assert set(grid_codes._shipped(f)) == {name}
