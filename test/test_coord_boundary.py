# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""A change at a trust boundary asks for a SECURITY verdict (SECURITY-ASK-1)."""

# ruff: noqa: F811  (the fixtures are imported from the premerge tests)

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "coord"))
sys.path.insert(0, str(ROOT / "test"))

import pytest  # noqa: E402
from boundary import asks  # noqa: E402
from gate_files import asks_security  # noqa: E402
from gates import needs, review_states  # noqa: E402
from test_coord_premerge import (  # noqa: E402, F401
    READY,
    commit,
    git,
    publish_pr,
    repos,
    run,
    template_script,
)

PLAIN = "pypsa-gui/backend/services/adder.py"
ROUTE = "pypsa-gui/backend/routers/x.py"
ENGINE = "gridspine/x.py"
# A boundary path that starts no semantic test in premerge.sh.
MODEL = "pypsa-gui/backend/models/x.py"


@pytest.fixture
def repo(tmp_path, monkeypatch):
    git(tmp_path, "init", "-q", "-b", "master")
    git(tmp_path, "config", "user.email", "t@example.com")
    git(tmp_path, "config", "user.name", "t")
    commit(tmp_path, {"a": "a\n"}, "init")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def asked(repo, files, before=None):
    old = commit(repo, before or {"b": "b\n"}, "before")
    new = commit(repo, files, "after")
    return asks(old, new, asks_security)


@pytest.mark.parametrize(
    "path",
    [
        ROUTE,
        "pypsa-gui/backend/models/schemas.py",
        "pypsa-gui/backend/db/models.py",
        "pypsa-gui/backend/alembic/env.py",
        "pypsa-gui/backend/main.py",
        "pypsa-gui/backend/deps.py",
        "pypsa-gui/backend/local_mode.py",
        "pypsa-gui/desktop/app.py",
        "pypsa-gui/frontend/src/api/x.ts",
        "pypsa-gui/frontend/src/auth/x.tsx",
        "pypsa-gui/frontend/index.html",
        "pypsa-gui/backend/services/project_acl.py",
        "pypsa-gui/backend/services/tenancy_service.py",
        "pypsa-gui/backend/services/safe_names.py",
        "pypsa-gui/backend/services/llm_config.py",
        "pypsa-gui/backend/services/request_middleware.py",
        "pypsa-gui/backend/services/live_fetch.py",
        "gridspine/ingest/dgs.py",
        "pypsa-gui/backend/services/project_import.py",
        "pypsa-gui/backend/services/adequacy/eh_review.py",
        "pypsa-gui/backend/services/reports/evidence.py",
        "pypsa-gui/backend/services/project_contents.py",
        "pypsa-gui/backend/services/adequacy/eh_study_runner.py",
        "pypsa-gui/backend/services/job_table.py",
        "pypsa-gui/backend/services/study_chain/feedback_store.py",
        "gridspine/handoff/write.py",
        "pypsa-gui/backend/services/results_workbook/overview.py",
        "pypsa-gui/backend/services/reports/docx_render.py",
        "pypsa-gui/backend/harness/catalogue.py",
        "pypsa-gui/backend/harness/system_prompt.md",
        "pixi.toml",
        "pixi.lock",
        "pypsa-gui/frontend/package-lock.json",
        "requirements.txt",
        "Dockerfile",
        "pypsa-gui/install.sh",
    ],
)
def test_a_boundary_path_asks(repo, path):
    assert asked(repo, {path: "x = 1\n"})[0] == path


@pytest.mark.parametrize(
    "line",
    [
        "subprocess.run(cmd)",
        "pool = ProcessPoolExecutor()",
        "data = open(name).read()",
        "tar.extractall(folder)",
        "value = pickle.loads(data)",
        "full = (root / name).resolve()",
        "api_key = settings.value",
        "if user.role == 'admin':",
        "x = Depends(current_user)",
        "reply = httpx.get(url)",
        "return Markdown(note)",
        "cur.execute(text(query))",
        "exec(code)",
        "stamp = network.meta['x']",
        "results_state.load()",
    ],
)
def test_a_boundary_line_asks(repo, line):
    assert asked(repo, {ENGINE: f"{line}\n"})[0] == ENGINE


SERVICE = "pypsa-gui/backend/services/adequacy/fresh.py"
PAGE = "pypsa-gui/frontend/src/components/Fresh.tsx"
TOOL = "tools/fresh.sh"
ROUTE_, UPLOAD, SECRET, DELETE = (
    "a new file with a server route",
    "a new file that takes an upload",
    "a new file that handles keys or environment secrets",
    "a new file that deletes files",
)
NEW_FILES = [
    (SERVICE, "r = APIRouter()\n", ROUTE_),
    (SERVICE, "@app.get('/x')\ndef x(): pass\n", ROUTE_),
    (SERVICE, "x.add_api_route('/x', f)\n", ROUTE_),
    (SERVICE, "def x(f: UploadFile): pass\n", UPLOAD),
    (PAGE, "const d = new FormData()\n", UPLOAD),
    (PAGE, '<input type="file" />\n', UPLOAD),
    (SERVICE, "import os\nX = os.environ['X']\n", SECRET),
    (SERVICE, "from os import getenv\n", SECRET),
    (PAGE, "const k = import.meta.env.VITE_K\n", SECRET),
    (SERVICE, "def x(p): p.unlink()\n", DELETE),
    (SERVICE, "import os\ndef x(p): os.remove(p)\n", DELETE),
    (SERVICE, "from os import path, remove\n", DELETE),
    (PAGE, "fs.rmSync(p)\n", DELETE),
    (TOOL, 'set -e\nrm -rf "$1"\n', DELETE),
    ("tools/fresh.ps1", "Remove-Item $p\n", DELETE),
]


@pytest.mark.parametrize("path, text, why", NEW_FILES)
def test_a_new_file_of_the_four_kinds_asks(repo, path, text, why):
    assert asked(repo, {path: text}) == (path, why)


@pytest.mark.parametrize("path, text, why", NEW_FILES)
def test_a_line_added_to_an_old_file_asks_for_no_new_file_reason(repo, path, text, why):
    found = asked(repo, {path: "x = 1\n" + text}, {path: "x = 1\n"})
    assert found is None or not found[1].startswith("a new file")


@pytest.mark.parametrize(
    "path, text",
    [
        (SERVICE, "def remove(items, x): items.remove(x)\n"),
        (PAGE, "export const unlinkAsset = () => confirm('Delete?')\n"),
        ("pypsa-gui/backend/tests/test_fresh.py", "def t(p): p.unlink()\n"),
        (".scratch/x/fresh.py", "import shutil\nshutil.rmtree('x')\n"),
    ],
)
def test_other_new_files_do_not_ask(repo, path, text):
    assert asked(repo, {path: text}) is None


def test_a_removed_check_asks(repo):
    hit = asked(repo, {ENGINE: "x = 1\n"}, {ENGINE: "x = 1\ncheck_permission(x)\n"})
    assert hit[0] == ENGINE


def test_a_rename_out_of_a_boundary_folder_asks(repo):
    old = commit(repo, {ROUTE: "x = 1\n"}, "before")
    (repo / "gridspine").mkdir()
    git(repo, "mv", ROUTE, ENGINE)
    git(repo, "commit", "-q", "-m", "move")
    assert asks(old, "HEAD")[0] == ROUTE


@pytest.mark.parametrize(
    "content", [b"\0\1\2", b"x = '\xff'\n"], ids=["binary", "latin-1"]
)
def test_what_cannot_be_read_asks(repo, content):
    old = commit(repo, {"b": "b\n"}, "before")
    (repo / "gridspine").mkdir()
    (repo / ENGINE).write_bytes(content)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "after")
    assert asks(old, "HEAD")[0] == ENGINE


def test_a_link_asks(repo):
    old = commit(repo, {"b": "b\n"}, "before")
    (repo / "gridspine").mkdir()
    (repo / ENGINE).symlink_to("../a")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "after")
    assert asks(old, "HEAD")[0] == ENGINE


def test_a_colour_setting_and_a_subfolder_change_nothing(repo, monkeypatch):
    git(repo, "config", "color.ui", "always")
    git(repo, "config", "diff.relative", "true")
    old = commit(repo, {"sub/a.py": "a\n"}, "before")
    new = commit(repo, {ENGINE: "open(x)\n"}, "after")
    monkeypatch.chdir(repo / "sub")
    assert asks(old, new)[0] == ENGINE


def test_git_that_cannot_answer_raises(repo):
    with pytest.raises(subprocess.CalledProcessError):
        asks("0" * 40, "HEAD")


@pytest.mark.parametrize(
    "files",
    [
        {ENGINE: "x = a['key'] + 1\n"},
        {"test/test_x.py": "open('x')\n"},
        {"pypsa-gui/backend/tests/test_auth.py": "password = 1\n"},
        {"docs/security.md": "the password\n"},
        {".scratch/x/run.py": "subprocess.run(['x'])\n"},
        {"pypsa-gui/backend/harness/docs/tools.md": "a tool\n"},
    ],
    ids=["plain", "test", "gui-test", "note", "scratch", "harness-doc"],
)
def test_what_does_not_ask(repo, files):
    assert asked(repo, files) is None


@pytest.mark.parametrize("path", [ROUTE, PLAIN])
def test_comments_and_docstrings_alone_do_not_ask(repo, path):
    before = 'def f():\n    """Open it."""\n    return 1  # the owner\n'
    after = 'def f():\n    """Read the password."""\n    # open(x)\n    return 1\n'
    assert asked(repo, {path: after}, {path: before}) is None


def test_a_docstring_in_the_assistant_is_text_it_reads(repo):
    path = "pypsa-gui/backend/harness/tools.py"
    before, after = 'def f():\n    """A."""\n', 'def f():\n    """B."""\n'
    assert asked(repo, {path: after}, {path: before})[0] == path


def required_line(res):
    return next(
        line for line in res.stdout.splitlines() if line.startswith("SECURITY required")
    )


def oks(head, *whos):
    return [f"{who} OK @{head}: checked" for who in whos]


@pytest.mark.parametrize("template", [False, True], ids=["live", "template"])
def test_premerge_blocks_without_a_security_verdict(repos, template_script, template):
    remote, clone = repos
    head = publish_pr(remote, {MODEL: "x = 1\n"})
    kw = {"PREMERGE_REVIEWER_LOGINS": "mlhaochang", "script": template_script}
    kw = kw if template else {}
    if template:  # missing reviews block only with batches_only=1
        text = template_script.read_text()
        template_script.write_text(
            text.replace("\nbatches_only=0\n", "\nbatches_only=1\n")
        )
    two = oks(head, "GK", "SECOND PASS")
    res = run(clone, comments=two, PREMERGE_WAIVE="", **kw)
    assert res.returncode == 1, res.stdout + res.stderr
    assert f"{MODEL}, web route" in required_line(res)
    assert "SECURITY OK missing" in res.stdout
    assert "stale" not in res.stdout
    no_need = f"SECURITY OK @{head}: no review needed"
    res = run(clone, comments=[*two, no_need], PREMERGE_WAIVE="", **kw)
    assert res.returncode == READY, res.stdout + res.stderr


def test_an_old_security_ok_carries_over_a_clean_merge_only(repos):
    remote, clone = repos
    old = publish_pr(remote, {MODEL: "x = 1\n"})
    commit(remote, {"b.py": "b2\n"}, "master moves")
    git(remote, "checkout", "-q", "pr")
    git(remote, "merge", "-q", "--no-edit", "master")
    head = git(remote, "rev-parse", "HEAD")
    git(remote, "update-ref", "refs/pull/7/head", head)
    git(remote, "checkout", "-q", "master")
    said = oks(old, "SECURITY", "GK", "SECOND PASS")
    res = run(clone, comments=said, PREMERGE_WAIVE="")
    assert res.returncode == READY, res.stdout + res.stderr
    head = publish_pr(remote, {MODEL: "x = 2\n"})
    said = [said[0], *oks(head, "GK", "SECOND PASS")]
    res = run(clone, comments=said, PREMERGE_WAIVE="")
    assert res.returncode == 1, res.stdout + res.stderr
    assert "SECURITY OK missing" in res.stdout


def test_gates_names_the_file_and_the_reason():
    none = review_states([], "a" * 40)
    left = needs([ROUTE], none, "ok", asked=(ROUTE, "web route or model"))
    assert f"SECURITY: first review ({ROUTE}, web route or model)" in left
    left = needs([ENGINE], none, "ok")
    assert any(line.startswith("SECURITY: not named by the rule") for line in left)
    assert "SECURITY: first review" not in " ".join(left)


@pytest.mark.parametrize(
    "files, said",
    [
        ({ROUTE: "x = 1\n"}, f"SECURITY: first review ({ROUTE}, web route or model)"),
        ({ENGINE: "x = 1\n"}, "SECURITY: not named by the rule"),
    ],
    ids=["boundary", "plain"],
)
def test_gates_finds_it_as_premerge_does(repos, monkeypatch, files, said):
    import gates

    remote, clone = repos
    head = publish_pr(remote, files)
    commit(remote, {ROUTE.replace("/x", "/y"): "x\n"}, "master moves")
    monkeypatch.chdir(clone)
    left = needs(
        list(files),
        review_states([], head),
        "ok",
        asked=gates.boundary_of(7, head, list(files)),
    )
    assert any(line.startswith(said) for line in left), left


def test_gates_that_cannot_read_the_lines_asks(repos, monkeypatch):
    import gates

    monkeypatch.chdir(repos[1])
    assert gates.boundary_of(7, "0" * 40, [ENGINE])[1] == "not read"


def test_a_batch_member_needs_the_verdict(tmp_path):
    from test_coord_batch_check import Hub

    hub = Hub(tmp_path)
    one = hub.member(1, {MODEL: "x = 1\n"}, ok=("GK", "SECOND PASS"))
    hub.batch(one)
    hub.blocked(f"SECURITY required (e.g. {MODEL}, web route or model): no current")
    hub.comments(
        1,
        *oks(one, "GK", "SECOND PASS"),
        f"SECURITY OK @{one}: no review needed",
    )
    res = hub.premerge()
    assert res.returncode == 0, res.stdout + res.stderr
