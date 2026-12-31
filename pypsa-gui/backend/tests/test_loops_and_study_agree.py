# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Compare feeder accounting through the project template and reliability paths."""

import pytest

from project_templates import eh_templates
from routers import projects
from services.adequacy import site_shortfall


@pytest.fixture
def template_network(client, monkeypatch, session_ctx, tmp_path):
    def create(template):
        source = tmp_path / template
        source.mkdir()
        network = eh_templates.BUILDERS[template]()
        network.export_to_netcdf(str(source / "network.nc"))
        eh_templates.write_sidecars(source, template)
        with monkeypatch.context() as patch:
            patch.setattr(projects, "_PROJECT_TEMPLATES_DIR", tmp_path)
            response = client.post(
                f"/api/projects/from_template/{template}",
                params={"name": f"feeder_agreement_{template}"},
            )
        assert response.status_code == 200, response.text
        return session_ctx(client).network

    return create


@pytest.mark.parametrize(
    ("template", "requires_feeder"),
    [("eh_microgrid", True), ("eh_h2_hub", False)],
)
def test_template_feeder_scope(template_network, template, requires_feeder):
    network = template_network(template)
    _, _, scope = site_shortfall.read_loop(network, None, None)
    assert bool(scope.critical_feeders) is requires_feeder
