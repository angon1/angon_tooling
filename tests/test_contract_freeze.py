"""Freezing a planned contract (ADR 0013 section 2): angon.contracts.check.freeze over a real git repo."""
import hashlib
import json

import pytest

from conftest import run
from angon.contracts import check as fz
from angon.tasks import ops, store
from angon.tasks.store import TaskError

COMMITTED = b'{"openapi": "3.1.0", "paths": {"/items": {}}}\n'


def commit(repo, msg):
    run(["git", "-C", str(repo), "add", "-A"])
    run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", msg])


@pytest.fixture
def contract_task(tmp_path):
    """project_dir with repo `api` (openapi.json on main, changed on the task branch plus an uncommitted edit)
    and contract task 0001 for `items`."""
    cfg = {"repos": [{"name": "svc-api", "alias": "api", "path": "api"}, {"name": "web", "path": "web"}],
           "contracts": {"items": {"type": "openapi", "provider": "api", "source": "openapi.json",
                                   "consumers": [{"repo": "web", "copy": "items.json"}]},
                         "prose": {"type": "file", "provider": "api", "source": "prose.md", "consumers": [{"repo": "web", "copy": "prose.md"}]}}}
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude/angon.config.json").write_text(json.dumps(cfg))
    api = tmp_path / "api"
    api.mkdir()
    run(["git", "init", "-q", "-b", "main", str(api)])
    (api / "openapi.json").write_text('{"openapi": "3.1.0", "paths": {}}\n')
    commit(api, "init")
    meta = ops.new_task(tmp_path / "tasks", tmp_path, slug="items-contract", type="feature", repos=["api"],
                        status="in_progress", contract=["items"])
    run(["git", "-C", str(api), "checkout", "-qb", meta["branch"]])
    (api / "openapi.json").write_bytes(COMMITTED)
    commit(api, "stub")
    (api / "openapi.json").write_text('{"uncommitted": true}\n')
    return tmp_path


def meta_of(project):
    return store.read_meta(store.find_task(project / "tasks", "1"))


def test_pure_helpers():
    assert fz.frozen_name("items", "openapi.json") == "items.json"
    assert fz.frozen_name("spec", "docs/api.v2.yaml") == "spec.yaml"
    assert fz.frozen_name("blob", "CONTRACT") == "blob"
    assert fz.sha256(b"x") == hashlib.sha256(b"x").hexdigest()


def test_freeze_writes_committed_copy_and_hash(contract_task):
    path, digest = fz.freeze(contract_task, meta_of(contract_task), "items")
    assert path == contract_task / "tasks/0001_items_contract/contract/items.json"
    assert path.read_bytes() == COMMITTED  # the branch's commit, not the working tree, not main
    assert digest == hashlib.sha256(COMMITTED).hexdigest()
    assert meta_of(contract_task)["contract"] == {"items": digest}


def test_second_freeze_is_refused(contract_task):
    fz.freeze(contract_task, meta_of(contract_task), "items")
    with pytest.raises(TaskError, match="already frozen"):
        fz.freeze(contract_task, meta_of(contract_task), "items")


@pytest.mark.parametrize("cid, error", [("prose", "no contract.prose"), ("nope", "no contract.nope")])
def test_freeze_refuses_contract_the_task_does_not_hold(contract_task, cid, error):
    with pytest.raises(TaskError, match=error):
        fz.freeze(contract_task, meta_of(contract_task), cid)


def test_freeze_refuses_source_missing_on_branch(contract_task):
    api = contract_task / "api"
    run(["git", "-C", str(api), "rm", "-q", "--cached", "openapi.json"])
    run(["git", "-C", str(api), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "drop"])
    with pytest.raises(TaskError, match="openapi.json"):
        fz.freeze(contract_task, meta_of(contract_task), "items")
    assert not (contract_task / "tasks/0001_items_contract/contract").exists()


def test_freeze_refuses_a_task_without_branch(contract_task):
    with pytest.raises(TaskError, match="no branch"):
        fz.freeze(contract_task, {**meta_of(contract_task), "branch": None}, "items")
    assert not (contract_task / "tasks/0001_items_contract/contract").exists()
