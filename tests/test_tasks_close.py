"""`tasks.py close` (ADR 0013 section 4, task #0084): the contract checks block `done`; `--additive`, `--skip`;
a contract task freezes on close; the state file is written; `update --status done` is gone."""
import json
import os
import sys

import pytest

from angon.contracts import check as ck
from angon.tasks import ops, store
from angon.tasks.store import TaskError
from conftest import TOOLING, run
from test_contracts_check import (SPEC, SPEC2, branch, commit, contract_task, new_task, project, sha,  # noqa: F401
                                  spanning_task)

SPEC_OPS = '{"paths": {"/items": {"get": {}}}}\n'
STATE = ".claude/angon/state/contracts.json"


def close(project, task, **kw):
    return ops.close_task(project / "tasks", project, task, **kw)


def meta(project, task):
    return store.read_meta(store.find_task(project / "tasks", task))


def tasks_cli(project, *args):
    """The upstream tasks.py CLI over this project (the library from the checkout)."""
    return run([sys.executable, str(TOOLING / "components/tasks/bin/tasks.py"), "--project-dir", str(project), *args],
               env={"PYTHONPATH": str(TOOLING)}, check=False)


def web_task(project):
    """Task 0001 on web (against base) with its branch checked out and one commit on it (a diff: codegen runs,
    ADR 0017)."""
    m = new_task(project, "web-only", ["web"])
    branch(project / "web", m["branch"])
    (project / "web/notes.txt").write_text("x\n")
    commit(project / "web")
    return m


# --- red: nothing written -------------------------------------------------------------------------------------

def test_broken_consumer_copy_refuses_naming_the_check_and_writes_nothing(project):
    web_task(project)
    (project / "web/api.json").write_text('{"broken": true}\n')
    commit(project / "web")
    before = (project / "tasks/0001_web_only/task.json").read_text()
    with pytest.raises(TaskError) as exc:
        close(project, "1")
    assert "items" in str(exc.value) and "web" in str(exc.value) and "copy" in str(exc.value)
    assert (project / "tasks/0001_web_only/task.json").read_text() == before
    assert not (project / STATE).exists()


def test_every_failing_check_is_named(project):
    web_task(project)
    (project / "web/api.json").write_text('{"broken": true}\n')
    (project / "web/types.txt").write_text("stale\n")
    commit(project / "web")
    with pytest.raises(TaskError) as exc:
        close(project, "1")
    assert "items web copy" in str(exc.value) and "items web codegen" in str(exc.value)


def test_wrong_head_refuses(project):
    m = web_task(project)
    run(["git", "-C", str(project / "web"), "checkout", "-q", "main"])  # the branch has a diff, HEAD is on main
    with pytest.raises(TaskError, match=f"check out {m['branch']}"):
        close(project, "1")
    assert meta(project, "1")["status"] == "in_progress"


def test_cli_red_exits_1(project):
    web_task(project)
    (project / "web/api.json").write_text('{"broken": true}\n')
    commit(project / "web")
    proc = tasks_cli(project, "close", "1")
    assert proc.returncode == 1 and "tasks: error:" in proc.stderr and "items web copy" in proc.stderr


# --- green ---------------------------------------------------------------------------------------------------

def test_green_sets_done_with_closed_after_close_and_writes_state(project):
    web_task(project)
    out = close(project, "1")
    assert out["status"] == "done" and out["closed"] and "after_close" in out
    assert [(r["check"], r["ok"]) for r in out["checks"]] == [("copy", True), ("codegen", True)]
    assert meta(project, "1")["status"] == "done"
    state = json.loads((project / STATE).read_text())
    assert state["contracts"] == {"items": {"consumers": {"web": "ok"}}}
    assert json.loads((project / "tasks/tasks_map.json").read_text())["0001_web_only"]["status"] == "done"


def test_already_done_is_refused(project):
    web_task(project)
    close(project, "1")
    with pytest.raises(TaskError, match="already done"):
        close(project, "1")


def test_contract_task_close_freezes(project):
    m = new_task(project, "items-v2", ["api"], contract=["items"])
    api = project / "api"
    branch(api, m["branch"])
    (api / "spec.src").write_text(SPEC2)
    (api / "openapi.json").write_text(SPEC2)
    commit(api)
    out = close(project, "1")
    assert out["status"] == "done" and out["contract"] == {"items": sha(SPEC2)}
    assert (project / "tasks/0001_items_v2/contract/items.json").read_text() == SPEC2
    assert (project / STATE).exists()


def test_spanning_task_closes(project):
    spanning_task(project)  # provider and every consumer in one task, no contract task (ADR 0016)
    close(project, "1")
    assert meta(project, "1")["status"] == "done"


def test_contract_task_red_does_not_freeze(project):
    m = new_task(project, "items-v2", ["api"], contract=["items"])
    api = project / "api"
    branch(api, m["branch"])
    (api / "spec.src").write_text(SPEC2)  # openapi.json not regenerated: generate leaves a diff
    commit(api)
    with pytest.raises(TaskError, match="items svc-api generate"):
        close(project, "1")
    assert meta(project, "1")["contract"] == {"items": None}
    assert not (project / "tasks/0001_items_v2/contract").exists()


def test_commands_run_only_in_repos_with_a_diff(project):
    m = new_task(project, "web-only", ["web"])
    run(["git", "-C", str(project / "web"), "branch", m["branch"]])  # no commit: no diff, HEAD may stay on main
    out = close(project, "1")
    assert [(r["check"], r["ok"]) for r in out["checks"]] == [("copy", True)]


def test_container_closes_without_checks(project):
    ops.new_task(project / "tasks", project, slug="m1", type="milestone", status="in_progress")
    out = close(project, "1")
    assert out["status"] == "done" and "checks" not in out


def test_without_contracts_close_is_the_old_done_path(tmp_path):
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude/angon.config.json").write_text(json.dumps({"repos": [{"name": "api", "path": "api"}]}))
    ops.new_task(tmp_path / "tasks", tmp_path, slug="ms", type="milestone", status="planned")
    ops.new_task(tmp_path / "tasks", tmp_path, slug="x", type="feature", repos=["api"], parent="1")  # no repo dir
    out = close(tmp_path, "2")
    assert out["status"] == "done" and out["closed"] and "checks" not in out
    assert out["after_close"]["parent_complete"]["id"] == "0001"
    assert not (tmp_path / STATE).exists()


# --- --additive ----------------------------------------------------------------------------------------------

def provider_change(project, new, base=None):
    """Task 0001 on api against base (optionally committing `base` on main first), source changed to `new`."""
    api = project / "api"
    if base:
        (api / "spec.src").write_text(base)
        (api / "openapi.json").write_text(base)
        commit(api)
    m = new_task(project, "items-fix", ["api"])
    branch(api, m["branch"])
    (api / "spec.src").write_text(new)
    (api / "openapi.json").write_text(new)
    commit(api)


def test_additive_change_needs_the_flag(project):
    provider_change(project, SPEC2)
    with pytest.raises(TaskError, match="additive change"):
        close(project, "1")


def test_additive_flag_accepts_and_records_a_decision(project):
    provider_change(project, SPEC2)
    out = close(project, "1", additive=["items"], reason="new endpoint, clients unaffected")
    assert out["status"] == "done"
    decisions = (project / "tasks/0001_items_fix/decisions.md").read_text()
    assert "Agent decision" in decisions and "items" in decisions and "additive" in decisions
    assert "new endpoint, clients unaffected" in decisions


def test_breaking_change_never_passes(project):
    provider_change(project, SPEC, base=SPEC_OPS)  # the get operation is removed
    with pytest.raises(TaskError, match="breaking"):
        close(project, "1", additive=["items"], reason="r")
    assert meta(project, "1")["status"] == "in_progress"
    assert not (project / "tasks/0001_items_fix/decisions.md").exists()


def test_additive_without_a_change_or_reason_is_refused(project):
    m = new_task(project, "items-fix", ["api"])
    branch(project / "api", m["branch"])
    with pytest.raises(TaskError, match="--reason"):
        close(project, "1", additive=["items"])
    with pytest.raises(TaskError, match="--additive items"):
        close(project, "1", additive=["items"], reason="r")


# --- --skip --------------------------------------------------------------------------------------------------

def test_skip_is_recorded_and_shown(project):
    m = new_task(project, "web-only", ["web"])
    web = project / "web"
    branch(web, m["branch"])
    (web / "types.txt").write_text("stale\n")  # codegen would leave a diff
    commit(web)
    out = close(project, "1", skip=["codegen"], reason="needs the dev server")
    assert out["status"] == "done"
    skipped = out["close_skipped"]
    assert [(s["check"], s["reason"]) for s in skipped] == [("codegen", "needs the dev server")] and skipped[0]["at"]
    shown = json.loads(tasks_cli(project, "show", "1").stdout)
    assert shown["close_skipped"] == skipped


def test_skip_needs_a_command_check_that_applies(project):
    web_task(project)
    with pytest.raises(TaskError, match="--skip copy"):
        close(project, "1", skip=["copy"], reason="r")
    with pytest.raises(TaskError, match="--skip generate"):
        close(project, "1", skip=["generate"], reason="r")  # web runs no generate
    with pytest.raises(TaskError, match="--reason"):
        close(project, "1", skip=["codegen"])


def test_skipped_command_does_not_run_and_needs_no_head(project):
    web_task(project)
    run(["git", "-C", str(project / "web"), "checkout", "-q", "main"])  # only codegen needs HEAD on the branch
    assert close(project, "1", skip=["codegen"], reason="r")["status"] == "done"


# --- update --status done is gone ----------------------------------------------------------------------------

def test_update_status_done_points_to_close(project):
    new_task(project, "x", [])
    with pytest.raises(TaskError, match="tasks.py close"):
        ops.update_task(project / "tasks", project, "1", status="done")
    proc = tasks_cli(project, "update", "1", "--status", "done")
    assert proc.returncode == 1 and "tasks.py close" in proc.stderr
    assert meta(project, "1")["status"] == "in_progress"


def test_cli_close_green(project):
    web_task(project)
    proc = tasks_cli(project, "close", "1", "--skip", "codegen", "--reason", "slow")
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    assert out["status"] == "done" and out["close_skipped"][0]["check"] == "codegen"
