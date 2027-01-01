"""python3 -m pytest .scratch/handover/tools/test_check_assignment.py (no network)."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import check_assignment as c

B = "pypsa-gui/backend/"


def package(**change):
    return {"id": "CX-001-r1", "task": 105, "state": "RESERVED_CODEX", "branch": "codex/cx-001", "depends": [],
            "files": [B + "services/table/**", B + "tests/test_table.py"], **change}


@pytest.fixture
def ask(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(c, "github", lambda: pytest.fail("the network was used"))
    (tmp_path / "data").mkdir()
    (tmp_path / "work").mkdir()

    def run(*target, open_=None, merged=(), assignments=None, tasks=None, note="", branches=""):
        kept = {"assignments": assignments or [package()], "tasks": tasks or {}}
        (tmp_path / "data" / "assignments.json").write_text(json.dumps(kept))
        (tmp_path / "data" / "branch-files.tsv").write_text("branch\tfile\n" + branches)
        (tmp_path / "work" / "abc.md").write_text(note)
        (tmp_path / "prs.json").write_text(json.dumps({"open": open_ or {}, "merged": list(merged)}))
        code = c.main([*(target or ["CX-001-r1"]), "--prs", str(tmp_path / "prs.json"), "--data", str(tmp_path)])
        return code, capsys.readouterr().out

    return run


def test_a_free_package_is_free(ask):
    assert ask(open_={"7": {"branch": "x", "files": [B + "services/table_other.py"]}}) == (0, "free: CX-001-r1\n")


@pytest.mark.parametrize("file", [B + "services/table/a.py", B + "services/table/deep/b.py", B + "tests/test_table.py"])
def test_an_open_pull_request_on_its_files_refuses(ask, file):
    code, said = ask(open_={"7": {"branch": "claude/x", "files": [file]}})
    assert code == 1 and "#7" in said and file in said


def test_its_own_pull_request_does_not_refuse_it(ask):
    assert ask(open_={"7": {"branch": "codex/cx-001", "files": [B + "services/table/a.py"]}})[0] == 0


def test_another_assignment_refuses_until_it_is_released(ask):
    other = package(id="CX-002-r1", task=106, branch="codex/cx-002", files=[B + "services/table/a.py"])
    code, said = ask(assignments=[package(), other])
    assert code == 1 and "CX-002-r1" in said
    assert ask(assignments=[package(), {**other, "state": "RELEASED"}])[0] == 0


def test_an_older_or_released_assignment_gives_no_permission(ask):
    assert ask("CX-001-r1", assignments=[package(id="CX-001-r2")])[0] == 1
    assert ask(assignments=[package(state="RELEASED")])[0] == 1


def test_a_file_reserved_by_a_task_refuses_until_it_is_live(ask):
    task = {"status": "ASSIGNED_WAITING", "platform": "claude", "files": [B + "tests/test_table.py"]}
    assert ask(tasks={"93": task})[0] == 1
    assert ask(tasks={"93": {**task, "status": "MERGED"}})[0] == 0
    assert ask(tasks={"105": task})[0] == 0  # the package's own task


@pytest.mark.parametrize("name", ["services/table/a.py", "table/a.py", "services/table/", B + "services/table/**", "test_table.py", "tests/test_table.py"])
def test_a_note_on_unpublished_work_refuses(ask, name):
    code, said = ask(note=f"# Me\n## Unpublished\nOn my machine: `{name}`.\n")
    assert code == 1 and "work/abc.md" in said


def test_a_note_on_finished_or_other_work_does_not_refuse(ask):
    assert ask(note="# Me\n## Done\n`services/table/a.py`\n## Unpublished\n`services/tables/a.py`, `other_table.py`, `a.py`, `cd pypsa-gui/backend/`, `pypsa-gui/backend/tests/`\n")[0] == 0


def test_a_pushed_branch_without_a_pull_request_refuses(ask):
    code, said = ask(branches=f"claude/wip\t{B}services/table/a.py\n")
    assert code == 1 and "claude/wip" in said


def test_a_dependency_must_be_merged(ask):
    needs = [package(depends=["104", "#3352"])]
    code, said = ask(assignments=needs, tasks={"104": {"status": "APPROVED", "platform": "claude"}})
    assert code == 1 and "104" in said and "#3352" in said
    assert ask(assignments=needs, tasks={"104": {"status": "MERGED", "platform": "claude"}}, merged=[3352])[0] == 0
    assert ask(assignments=[package(depends=["#3352"])], open_={"3352": {"branch": "x", "files": []}}, merged=[3352])[0] == 1


def test_a_list_of_files_is_checked_like_a_package(ask):
    assert ask(B + "services/new.py")[0] == 0
    assert ask(B + "services/table/a.py")[0] == 1  # CX-001-r1 has it


def test_a_check_that_fails_is_not_free(tmp_path):
    assert c.main(["CX-001-r1", "--data", str(tmp_path), "--prs", "missing.json"]) == 2


def test_a_package_of_another_team_is_refused(ask):
    code, out = ask("CX-001-r1", "--team", "codex-b", assignments=[package(team="CODEX-C")])
    assert code == 1 and "belongs to CODEX-C" in out
    assert ask("CX-001-r1", "--team", "CODEX-C", assignments=[package(team="CODEX-C")])[0] == 0
    assert ask("CX-001-r1", "--team", "CODEX-A")[0] == 0  # the first four name no team


def test_two_teams_cannot_have_one_branch_and_an_old_revision_is_void(ask):
    two = [package(), package(id="CX-002-r1", files=["other.py"])]
    assert "same branch" in ask("CX-001-r1", assignments=two)[1]
    again = [package(), package(id="CX-001-r2", team="CODEX-B")]
    assert "CX-001-r2 has replaced it" in ask("CX-001-r1", assignments=again)[1]
    assert ask("CX-001-r2", assignments=again)[0] == 0


def test_a_shared_file_needs_the_coordinators_word(ask, tmp_path):
    ask()
    (tmp_path / "data" / "shared-files.json").write_text(json.dumps({"a/types.ts": "one at a time"}))
    mine = package(files=["a/types.ts"])
    assert "shared file: one at a time" in ask("CX-001-r1", assignments=[mine])[1]
    assert ask("CX-001-r1", assignments=[{**mine, "shared": ["a/types.ts"]}])[0] == 0


def test_a_file_with_rules_is_refused_even_when_the_row_names_it(ask, tmp_path):
    ask()
    (tmp_path / "data" / "shared-files.json").write_text(json.dumps({"AGENTS.md": "rules: the owner's yes"}))
    assert ask("CX-001-r1", assignments=[package(files=["AGENTS.md"], shared=["AGENTS.md"])])[0] == 1


def test_a_file_the_coordinator_released_is_free_for_this_package_only(ask):
    held = {"7": {"branch": "claude/x", "files": [B + "tests/test_table.py", B + "services/table/a.py"]}}
    one = package(files=[B + "tests/test_table.py"], released={B + "tests/test_table.py": "line 40 only"})
    assert ask(open_=held, assignments=[one])[0] == 0
    # the other files of the same package stay guarded, and so does the next package
    assert ask(open_=held, assignments=[{**one, "files": [*one["files"], B + "services/table/**"]}])[0] == 1
    assert ask(open_=held, assignments=[package(files=[B + "tests/test_table.py"])])[0] == 1
