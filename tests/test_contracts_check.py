"""Contract checks (ADR 0013 sections 4, 5): angon.contracts.check over real git repos built in tmp_path."""
import hashlib
import json
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO

import pytest

from angon.contracts import check as ck
from angon.contracts import cli
from angon.contracts.registry import ContractError
from angon.tasks import ops, store, worktree
from conftest import git_repo, run

SPEC = '{"paths": {"/items": {}}}\n'
SPEC2 = '{"paths": {"/items": {}, "/v2": {}}}\n'
GEN = "from pathlib import Path\nPath('{out}').write_text(Path('{src}').read_text())\n"


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def commit(repo, msg="change"):
    run(["git", "-C", str(repo), "add", "-A"])
    run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", msg])


def branch(repo, name):
    """Create branch `name` at HEAD (or reset it there) and check it out."""
    run(["git", "-C", str(repo), "checkout", "-qB", name])


@pytest.fixture
def project(tmp_path):
    """api provides `items` (openapi.json generated from spec.src by gen.py), web keeps api.json and generates
    types.txt from it. Everything in sync on main."""
    cfg = {"repos": [{"name": "svc-api", "alias": "api", "path": "api"}, {"name": "web", "path": "web"}],
           "conventions": {"base_branch": "main"},
           "contracts": {"items": {"type": "openapi", "provider": "api", "source": "openapi.json",
                                   "generate": "python3 gen.py",
                                   "consumers": [{"repo": "web", "copy": "api.json", "codegen": "python3 gen.py"}]}}}
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude/angon.config.json").write_text(json.dumps(cfg))
    git_repo(tmp_path / "api", {"spec.src": SPEC, "openapi.json": SPEC,
                                "gen.py": GEN.format(src="spec.src", out="openapi.json")})
    git_repo(tmp_path / "web", {"api.json": SPEC, "types.txt": SPEC,
                                "gen.py": GEN.format(src="api.json", out="types.txt")})
    return tmp_path


def cfg_of(project):
    return store.load_config(project)


def binding(project):
    return ck.binding_check(project, cfg_of(project))


def new_task(project, slug, repos, **kw):
    return ops.new_task(project / "tasks", project, slug=slug, type="feature", repos=repos, **kw)


def contract_task(project, spec=SPEC2):
    """Contract task 0001 on api: spec changed and regenerated on its branch, then frozen."""
    meta = new_task(project, "items-v2", ["api"], contract=["items"])
    api = project / "api"
    branch(api, meta["branch"])
    (api / "spec.src").write_text(spec)
    (api / "openapi.json").write_text(spec)
    commit(api)
    ck.freeze(project, store.read_meta(store.find_task(project / "tasks", "1")), "items")
    run(["git", "-C", str(api), "checkout", "-q", "main"])
    return meta


# --- binding check -------------------------------------------------------------------------------------------

def test_binding_in_sync_is_ok(project):
    assert binding(project) == {"items": {"web": "ok"}}


def test_binding_reads_committed_files_only(project):
    (project / "web/api.json").write_text(SPEC2)  # working tree only
    assert binding(project) == {"items": {"web": "ok"}}


def test_binding_broken_copy_is_drift(project):
    (project / "web/api.json").write_text('{"broken": true}\n')
    commit(project / "web")
    assert binding(project) == {"items": {"web": "drift"}}


def test_binding_copy_absent_on_base_is_missing(project):
    run(["git", "-C", str(project / "web"), "rm", "-q", "api.json"])
    commit(project / "web")
    assert binding(project) == {"items": {"web": "missing"}}


def test_binding_source_absent_on_base_is_missing(project):
    run(["git", "-C", str(project / "api"), "rm", "-q", "openapi.json"])
    commit(project / "api")
    assert binding(project) == {"items": {"web": "missing"}}


def test_binding_reads_the_base_branch_not_head(project):
    web = project / "web"
    branch(web, "feature/x")
    (web / "api.json").write_text(SPEC2)
    commit(web)
    assert binding(project) == {"items": {"web": "ok"}}


def dependent(project, status=None):
    """Task 0002 building on contract task 0001's frozen `items` (status: written straight into task.json)."""
    meta = new_task(project, "items-impl", ["web"], contract_ref={"items": "0001"})
    if status:
        store.write_meta(store.find_task(project / "tasks", "2"), {**meta, "status": status})


def test_binding_copy_equal_to_frozen_copy_is_pending(project):
    contract_task(project)
    dependent(project)
    (project / "web/api.json").write_text(SPEC2)  # consumer merged the planned contract, provider not yet
    commit(project / "web")
    assert binding(project) == {"items": {"web": "pending 0001"}}


def test_binding_source_equal_to_frozen_copy_is_pending(project):
    contract_task(project)
    dependent(project)
    api = project / "api"
    (api / "openapi.json").write_text(SPEC2)  # provider merged, consumer not yet
    commit(api)
    assert binding(project) == {"items": {"web": "pending 0001"}}


@pytest.mark.parametrize("status", [None, "done", "abandoned"])
def test_binding_pending_ends_when_no_dependent_is_open(project, status):
    contract_task(project)
    if status:
        dependent(project, status)
    api = project / "api"
    (api / "openapi.json").write_text(SPEC2)  # provider merged; nothing planned will refresh the consumer
    commit(api)
    assert binding(project) == {"items": {"web": "drift"}}


def test_frozen_hashes_of_contract_tasks(project):
    contract_task(project)
    assert ck.frozen_hashes(store.all_meta(project / "tasks"), "items") == {}  # no open dependent
    dependent(project)
    metas = store.all_meta(project / "tasks")
    assert ck.frozen_hashes(metas, "items") == {sha(SPEC2): "0001"}
    assert ck.frozen_hashes(metas, "other") == {}
    assert ck.frozen_hashes({}, "items") == {}


# --- state file ----------------------------------------------------------------------------------------------

def rev(repo):
    return run(["git", "-C", str(repo), "rev-parse", "refs/heads/main"]).stdout.strip()


def test_write_state_is_atomic_with_base_shas(project):
    path = ck.write_state(project, cfg_of(project), {"items": {"web": "drift"}}, now=123.0)
    assert path == project / ".claude/angon/state/contracts.json"
    assert json.loads(path.read_text()) == {
        "written_at": 123.0,
        "base_shas": {"svc-api": rev(project / "api"), "web": rev(project / "web")},
        "contracts": {"items": {"consumers": {"web": "drift"}}},
    }
    assert [p.name for p in path.parent.iterdir()] == ["contracts.json"]  # no temp file left


def test_base_sha_of_a_missing_repo_is_null(project):
    run(["rm", "-rf", str(project / "web")])
    state = json.loads(ck.write_state(project, cfg_of(project), {}).read_text())
    assert state["base_shas"]["web"] is None


def test_refresh_state_runs_the_binding_check_and_writes_the_file(project):
    (project / "web/api.json").write_text('{"broken": true}\n')
    commit(project / "web")
    assert ck.refresh_state(project, cfg_of(project)) == {"items": {"web": "drift"}}
    assert ck.read_state(project, cfg_of(project)) == {"items": {"web": "drift"}}


def test_read_state_absent_or_unreadable_is_none(project):
    assert ck.read_state(project, cfg_of(project)) is None
    path = project / ck.STATE_REL
    path.parent.mkdir(parents=True)
    path.write_text("{not json")
    assert ck.read_state(project, cfg_of(project)) is None


def test_read_state_is_stale_when_a_base_sha_moved(project):
    ck.write_state(project, cfg_of(project), {"items": {"web": "drift"}})
    (project / "web/new.txt").write_text("x")
    commit(project / "web")  # web's main moved since the state was written
    assert ck.read_state(project, cfg_of(project)) is None


def test_read_state_ignores_a_moved_task_branch(project):
    ck.write_state(project, cfg_of(project), {"items": {"web": "drift"}})
    branch(project / "web", "feature/x")
    (project / "web/new.txt").write_text("x")
    commit(project / "web")
    assert ck.read_state(project, cfg_of(project)) == {"items": {"web": "drift"}}


def test_problems_lists_every_status_but_ok(project):
    results = {"b": {"web": "drift", "api2": "ok"}, "a": {"web": "pending 0001", "x": "missing"}}
    assert ck.problems(results) == [("a", "web", "pending 0001"), ("a", "x", "missing"), ("b", "web", "drift")]
    assert ck.problems({}) == []


# --- CLI: contracts check --------------------------------------------------------------------------------------

def cli_run(project, *argv):
    out, err = StringIO(), StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(list(argv), project_dir=project)
    return code, out.getvalue(), err.getvalue()


def test_cli_check_in_sync_exits_0_and_writes_state(project):
    assert cli_run(project, "check") == (0, "items  web  ok\n", "")
    state = json.loads((project / ".claude/angon/state/contracts.json").read_text())
    assert state["contracts"] == {"items": {"consumers": {"web": "ok"}}}


def test_cli_check_drift_exits_1_naming_contract_and_consumer(project):
    (project / "web/api.json").write_text('{"broken": true}\n')
    commit(project / "web")
    assert cli_run(project, "check") == (1, "items  web  drift\n", "")
    state = json.loads((project / ".claude/angon/state/contracts.json").read_text())
    assert state["contracts"]["items"]["consumers"]["web"] == "drift"


def test_cli_check_pending_exits_0(project):
    contract_task(project)
    dependent(project)
    (project / "web/api.json").write_text(SPEC2)
    commit(project / "web")
    assert cli_run(project, "check")[:2] == (0, "items  web  pending 0001\n")


# --- task check (close table without closing) ---------------------------------------------------------------

def rows(project, task):
    meta = store.read_meta(store.find_task(project / "tasks", task))
    return [(r["contract"], r["repo"], r["check"], r["ok"]) for r in ck.task_check(project, cfg_of(project), meta)]


def test_contract_task_generate_no_diff(project):
    meta = new_task(project, "items-v2", ["api"], contract=["items"])
    api = project / "api"
    branch(api, meta["branch"])
    (api / "spec.src").write_text(SPEC2)
    (api / "openapi.json").write_text(SPEC2)
    commit(api)
    assert rows(project, "1") == [("items", "svc-api", "generate", True)]


def test_contract_task_generate_leaving_a_diff_fails(project):
    meta = new_task(project, "items-v2", ["api"], contract=["items"])
    api = project / "api"
    branch(api, meta["branch"])
    (api / "spec.src").write_text(SPEC2)  # openapi.json not regenerated
    commit(api)
    found = ck.task_check(project, cfg_of(project), store.read_meta(store.find_task(project / "tasks", "1")))
    assert [(r["check"], r["ok"]) for r in found] == [("generate", False)]
    assert "diff" in found[0]["detail"]


def test_generate_on_a_dirty_tree_is_refused(project):
    meta = new_task(project, "items-v2", ["api"], contract=["items"])
    api = project / "api"
    branch(api, meta["branch"])
    (api / "spec.src").write_text(SPEC2)  # committed with a stale openapi.json
    commit(api)
    (api / "openapi.json").write_text(SPEC2)  # regenerated, not committed: what generate writes
    found = ck.task_check(project, cfg_of(project), store.read_meta(store.find_task(project / "tasks", "1")))
    assert [(r["check"], r["ok"]) for r in found] == [("generate", False)]
    assert "commit or stash" in found[0]["detail"]


def test_task_check_refuses_when_head_is_not_the_task_branch(project):
    meta = new_task(project, "items-v2", ["api"], contract=["items"])
    run(["git", "-C", str(project / "api"), "branch", meta["branch"]])  # exists, but HEAD stays on main
    with pytest.raises(ContractError, match=f"check out {meta['branch']}"):
        rows(project, "1")


def test_provider_with_ref_task_matches_frozen_copy(project):
    contract_task(project)
    meta = new_task(project, "items-impl", ["api"], contract_ref={"items": "0001"})
    api = project / "api"
    run(["git", "-C", str(api), "checkout", "-q", "feature/0001-items-v2"])
    branch(api, meta["branch"])  # stacked on the contract task's branch
    assert rows(project, "2") == [("items", "svc-api", "generate", True), ("items", "svc-api", "source", True)]


def test_provider_with_ref_task_changed_source_fails(project):
    contract_task(project)
    meta = new_task(project, "items-impl", ["api"], contract_ref={"items": "0001"})
    api = project / "api"
    branch(api, meta["branch"])  # from main: source is still SPEC, the frozen copy is SPEC2
    found = ck.task_check(project, cfg_of(project), store.read_meta(store.find_task(project / "tasks", "2")))
    source = next(r for r in found if r["check"] == "source")
    # SPEC2 only adds a path without operations: additive, and still failing until `close --additive` (#0084)
    assert not source["ok"] and "additive change vs" in source["detail"] and "0001" in source["detail"]


@pytest.mark.parametrize("ref", [None, "base"])
def test_provider_against_base(project, ref):
    meta = new_task(project, "items-fix", ["api"], contract_ref={"items": ref} if ref else None)
    api = project / "api"
    branch(api, meta["branch"])
    assert rows(project, "1") == [("items", "svc-api", "generate", True), ("items", "svc-api", "source", True)]
    (api / "spec.src").write_text(SPEC2)
    (api / "openapi.json").write_text(SPEC2)
    commit(api)
    assert rows(project, "1") == [("items", "svc-api", "generate", True), ("items", "svc-api", "source", False)]


def test_consumer_with_ref_task(project):
    contract_task(project)
    meta = new_task(project, "items-web", ["web"], contract_ref={"items": "0001"})
    web = project / "web"
    branch(web, meta["branch"])
    assert rows(project, "2") == [("items", "web", "copy", False), ("items", "web", "codegen", True)]
    (web / "api.json").write_text(SPEC2)
    (web / "types.txt").write_text(SPEC2)
    commit(web)
    assert rows(project, "2") == [("items", "web", "copy", True), ("items", "web", "codegen", True)]


def test_consumer_against_base_with_stale_codegen(project):
    meta = new_task(project, "web-only", ["web"])
    web = project / "web"
    branch(web, meta["branch"])
    (web / "types.txt").write_text("stale\n")
    commit(web)
    assert rows(project, "1") == [("items", "web", "copy", True), ("items", "web", "codegen", False)]


def spanning_task(project, refresh_copy=True, **kw):
    """Task 0001 on api and web (no contract_ref) changing items to SPEC2 on both branches; the web copy (and its
    generated types) only with refresh_copy."""
    meta = new_task(project, "items-span", ["api", "web"], **kw)
    api, web = project / "api", project / "web"
    branch(api, meta["branch"])
    (api / "spec.src").write_text(SPEC2)
    (api / "openapi.json").write_text(SPEC2)
    commit(api)
    branch(web, meta["branch"])
    if refresh_copy:
        (web / "api.json").write_text(SPEC2)
        (web / "types.txt").write_text(SPEC2)
        commit(web)
    return meta


def test_spanning_task_with_fresh_copy_passes(project):
    meta = spanning_task(project)
    found = ck.task_check(project, cfg_of(project), store.read_meta(store.find_task(project / "tasks", "1")))
    assert [(r["repo"], r["check"], r["ok"]) for r in found] == [
        ("svc-api", "generate", True), ("svc-api", "source", True), ("web", "copy", True), ("web", "codegen", True)]
    assert "every consumer is in the task" in found[1]["detail"] and found[1]["change"] == "additive"
    assert found[2]["detail"] == f"equals svc-api {meta['branch']}"


def test_spanning_task_with_stale_copy_fails(project):
    meta = spanning_task(project, refresh_copy=False)
    found = ck.task_check(project, cfg_of(project), store.read_meta(store.find_task(project / "tasks", "1")))
    copy = next(r for r in found if r["check"] == "copy")
    assert not copy["ok"] and copy["detail"] == f"api.json differs from svc-api {meta['branch']}"


def test_spanning_task_with_a_consumer_outside_still_fails_source(project):
    cfg = cfg_of(project)
    cfg["repos"].append({"name": "admin", "path": "admin"})
    cfg["contracts"]["items"]["consumers"].append({"repo": "admin", "copy": "api.json"})
    (project / ".claude/angon.config.json").write_text(json.dumps(cfg))
    git_repo(project / "admin", {"api.json": SPEC})
    spanning_task(project)
    found = ck.task_check(project, cfg_of(project), store.read_meta(store.find_task(project / "tasks", "1")))
    source = next(r for r in found if r["check"] == "source")
    assert not source["ok"] and source["detail"] == "additive change vs svc-api main"


def test_contract_task_listing_a_consumer_compares_copy_with_its_branch(project):
    meta = spanning_task(project, contract=["items"])
    assert rows(project, "1") == [("items", "svc-api", "generate", True), ("items", "web", "copy", True),
                                  ("items", "web", "codegen", True)]
    run(["git", "-C", str(project / "web"), "reset", "-q", "--hard", "main"])  # copy back to the old contract
    found = ck.task_check(project, cfg_of(project), store.read_meta(store.find_task(project / "tasks", "1")))
    assert next(r for r in found if r["check"] == "copy")["detail"] == f"api.json differs from svc-api {meta['branch']}"


def test_task_check_reads_the_branch_not_the_working_tree(project):
    meta = new_task(project, "web-only", ["web"])
    web = project / "web"
    branch(web, meta["branch"])
    (web / "api.json").write_text(SPEC2)  # uncommitted
    (web / "types.txt").write_text(SPEC2)
    found = ck.task_check(project, cfg_of(project), store.read_meta(store.find_task(project / "tasks", "1")))
    assert [(r["check"], r["ok"]) for r in found] == [("copy", True), ("codegen", False)]
    assert "commit or stash" in found[1]["detail"]  # a command never runs on a dirty tree


def test_trunk_consumer_uses_the_base_branch(project):
    cfg = cfg_of(project)
    cfg["repos"][1]["workflow"] = "trunk"
    (project / ".claude/angon.config.json").write_text(json.dumps(cfg))
    new_task(project, "web-trunk", ["web"])
    assert rows(project, "1") == [("items", "web", "copy", True), ("items", "web", "codegen", True)]


def test_task_check_runs_commands_only_for_changed_repos(project):
    m = new_task(project, "items-span", ["api", "web"])
    branch(project / "web", m["branch"])  # api stays on main: no generate row needs it
    meta = store.read_meta(store.find_task(project / "tasks", "1"))
    found = ck.task_check(project, cfg_of(project), meta, changed={"web"})
    assert [(r["repo"], r["check"]) for r in found] == [("svc-api", "source"), ("web", "copy"), ("web", "codegen")]


def test_task_without_contract_repos_has_no_rows(project):
    cfg = cfg_of(project)
    cfg["repos"].append({"name": "worker", "path": "worker"})
    (project / ".claude/angon.config.json").write_text(json.dumps(cfg))
    new_task(project, "worker", ["worker"])
    assert rows(project, "1") == []


def test_cli_check_task_prints_rows_and_fails_on_a_red_row(project):
    meta = new_task(project, "web-only", ["web"])
    web = project / "web"
    branch(web, meta["branch"])
    assert cli_run(project, "check", "--task", "1") == (0, "ok    items  web  copy: equals svc-api main\n", "")
    (web / "notes.txt").write_text("x\n")
    commit(web)  # a diff: codegen runs (ADR 0017)
    assert cli_run(project, "check", "--task", "1") == (
        0, "ok    items  web  copy: equals svc-api main\nok    items  web  codegen: no diff\n", "")
    (web / "api.json").write_text(SPEC2)
    commit(web)
    code, out, _ = cli_run(project, "check", "--task", "1")
    assert code == 1 and out.splitlines()[0].startswith("FAIL  items  web  copy: ")


def test_cli_check_task_refusal_and_unknown_task(project):
    meta = new_task(project, "web-only", ["web"])
    web = project / "web"
    branch(web, meta["branch"])
    (web / "notes.txt").write_text("x\n")
    commit(web)
    run(["git", "-C", str(web), "checkout", "-q", "main"])
    code, out, err = cli_run(project, "check", "--task", "1")
    assert (code, out) == (1, "") and f"web: check out {meta['branch']}" in err
    code, _, err = cli_run(project, "check", "--task", "9")
    assert code == 1 and "task 0009 not found" in err


def test_cli_check_task_does_not_write_state(project):
    new_task(project, "web-trunk", [])
    cli_run(project, "check", "--task", "1")
    assert not (project / ".claude/angon/state/contracts.json").exists()


# --- freeze (moved here from freeze.py by task #0080) ---------------------------------------------------------

def test_freeze_writes_branch_copy_and_hash(project):
    contract_task(project)
    meta = store.read_meta(store.find_task(project / "tasks", "1"))
    assert meta["contract"] == {"items": sha(SPEC2)}
    assert (project / "tasks/0001_items_v2/contract/items.json").read_text() == SPEC2


def test_commands_run_through_envrun_when_the_instance_ships_it(project):
    from conftest import TOOLING
    web = project / "web"
    (web / ".env").write_text("FOO=from-env\n")
    command = 'test "$FOO" = from-env'
    assert ck.run_command(project, "web", web, command).returncode == 1  # no envrun: process env only
    bin_dir = project / ".claude/angon/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "envrun").write_bytes((TOOLING / "components/env/bin/envrun").read_bytes())
    (project / ".claude/angon/lib").symlink_to(TOOLING)  # the thin envrun imports angon from ../lib
    assert ck.run_command(project, "web", web, command).returncode == 0


def test_frozen_path_of_short_and_child_ids(tmp_path):
    """`--task 7` and a ticket child id `3241-1` (ADR 0024) name the right task dir."""
    from types import SimpleNamespace
    c = SimpleNamespace(id="items", source="openapi.json")
    for tid, dirname in (("7", "0007_x"), ("3241-1", "3241-1_api_x")):
        (tmp_path / "tasks" / dirname / "contract").mkdir(parents=True)
        (tmp_path / "tasks" / dirname / "contract/items.json").write_text("{}")
        assert ck.frozen_path(tmp_path, c, tid) == tmp_path / "tasks" / dirname / "contract/items.json"
    (tmp_path / "tasks/3241_parent").mkdir()
    with pytest.raises(ContractError, match="tasks/3241_parent/contract"):
        ck.frozen_path(tmp_path, c, "3241")


# --- worktree slots (ADR 0029, task #0211): HEAD and no-diff read the task's worktree --------------------------------

@pytest.fixture
def wt_task(project):
    """api with `worktrees: 2`; contract task 0001 on api in progress in slot worktrees/api-1, main checkout on main."""
    cfg = json.loads((project / ".claude/angon.config.json").read_text())
    cfg["repos"][0]["worktrees"] = 2
    (project / ".claude/angon.config.json").write_text(json.dumps(cfg))
    new_task(project, "items-v2", ["api"], contract=["items"], status="in_progress")
    worktree.add(project / "tasks", project, "1")
    slot = project / "worktrees/api-1"
    (slot / "spec.src").write_text(SPEC2)
    (slot / "openapi.json").write_text(SPEC2)
    commit(slot)
    return slot


def test_generate_runs_in_the_task_worktree(project, wt_task):
    assert rows(project, "1") == [("items", "svc-api", "generate", True)]


def test_generate_on_a_dirty_worktree_is_refused(project, wt_task):
    (wt_task / "spec.src").write_text("dirty\n")
    found = ck.task_check(project, cfg_of(project), store.read_meta(store.find_task(project / "tasks", "1")))
    assert [(r["check"], r["ok"]) for r in found] == [("generate", False)]
    assert "commit or stash" in found[0]["detail"]
