"""Each row of the project list stands on its own: what one project's files hold does not decide for the others."""

import json

import pytest

DAMAGE = {
    "a count in words": {"bus_count": "many"},
    "a list for a date": {"created_at": [1]},
    "a number too large": {"objective": 1e999},
    "a number with 401 digits": {"objective": 10**400},
    "text that is no UTF-8": {"created_at": "\ud800"},
}


@pytest.fixture
def rows(client, api_project, project_storage_dir):
    good, bad = api_project("good"), api_project("bad")
    path = project_storage_dir(bad) / "metadata.json"

    def read(content: bytes | None = None, **values):
        meta = json.loads(path.read_text()) | values
        path.write_bytes(json.dumps(meta).encode() if content is None else content)
        answer = client.get("/api/projects/")
        assert answer.status_code == 200, answer.text
        listed = {p["name"]: p for p in answer.json()}
        assert listed[good]["details_unreadable"] is False
        return listed[bad]

    return read


@pytest.mark.parametrize("values", DAMAGE.values(), ids=DAMAGE)
def test_a_project_with_unreadable_details_keeps_its_row(rows, values):
    row = rows(**values)
    assert row["details_unreadable"] is True
    assert row["id"] and row["my_access"] == "edit"
    assert row["bus_count"] == 0 and row["objective"] is None


@pytest.mark.parametrize(
    "content",
    [b"\xff\xfe{", b"[1]", b"[" * 200_000, b"5", b"null", b"", b'{"bus_count": 7'],
)
def test_a_project_whose_record_cannot_be_read_is_marked(rows, content):
    row = rows(content)
    assert row["details_unreadable"] is True
    assert row["bus_count"] == 0 and row["id"]


def test_a_project_that_reads_well_is_not_marked(rows):
    row = rows(bus_count=7)
    assert row["bus_count"] == 7 and row["details_unreadable"] is False


def test_a_child_with_unreadable_details_keeps_its_parent(
    client, api_project, project_storage_dir
):
    base = api_project("base")
    made = client.post(f"/api/projects/{base}/scenarios", json={"name": "child"})
    assert made.status_code in (200, 201), made.text
    path = project_storage_dir("child") / "metadata.json"
    path.write_text(json.dumps(json.loads(path.read_text()) | {"bus_count": "many"}))
    listed = {p["name"]: p for p in client.get("/api/projects/").json()}
    assert listed["child"]["details_unreadable"] is True
    assert listed["child"]["parent_project"] == base
