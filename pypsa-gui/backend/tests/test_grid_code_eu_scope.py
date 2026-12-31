"""The readiness scorecard shows whom the EU reactive range binds (library review G3)."""

from services.adequacy import grid_readiness as G
from tests.test_grid_readiness import PROFILE, _project, _rows


def test_the_reactive_range_row_carries_the_scope_of_the_dcc(tmp_path):
    d, n = _project(tmp_path, "eh_datacenter")
    source = _rows(G.grid_readiness(d, n, PROFILE))["reactive_range"]["source"]
    assert "DCC Art. 15(1)(a)" in source
    assert "binds new sites connected to the transmission system (Art. 3(1))" in source
    assert (
        "on a distribution grid the value is indicative and the national rule decides"
        in source
    )
