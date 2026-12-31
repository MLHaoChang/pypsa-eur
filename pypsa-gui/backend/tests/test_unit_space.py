"""The space of one unit per kind (task 06): one table, one generated copy."""

from services.site_scene import unit_space


def test_the_view_reads_the_table_as_it_is_now():
    assert unit_space.GENERATED.read_text(encoding="utf-8") == unit_space.render_ts()


def test_every_row_has_its_columns_and_a_source():
    data = unit_space.table()
    for kind, row in data["kinds"].items():
        assert row["source"], kind
        assert set(data["columns"][row["template"]]) <= set(row), kind
        assert "free_space" in row, kind
        assert ("drawn_unit_size" in row) == ("drawn_unit_size_unit" in row), kind
        assert row["free_space"] is None or row["free_space"]["source"], kind
