"""Freezing a planned contract (ADR 0013 section 2): the provider's `source` as committed on the contract task's
branch is copied to tasks/NNNN_slug/contract/<id><source suffix> and its SHA-256 goes into the task's
`contract.<id>`. Called by `tasks.py close` (task #0084); the caller holds task_lock. ADR 0013 places this in
check.py (task #0080); it lives here until then."""
import hashlib
import subprocess
from pathlib import PurePosixPath

from angon.contracts import registry
from angon.tasks.store import TaskError, find_task, load_config, write_meta


def frozen_name(contract_id, source):
    """'items', 'openapi.json' -> 'items.json' (the source's suffix; none when it has none)."""
    return contract_id + PurePosixPath(source).suffix


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def git_show(repo_dir, ref, path):
    """The bytes of `path` as committed on `ref` (never the working tree); TaskError when absent."""
    proc = subprocess.run(["git", "-C", str(repo_dir), "show", f"{ref}:{path}"], capture_output=True)
    if proc.returncode != 0:
        raise TaskError(f"cannot read {path} on {ref} in {repo_dir}: {proc.stderr.decode().strip()}")
    return proc.stdout


def freeze(project_dir, task_meta, contract_id):
    """Write the frozen copy of contract_id for this contract task and store its hash in task.json; returns
    (path of the copy, sha256 hex). Refuses (TaskError) a task without `contract.<id>`, an already frozen one
    (immutable), a narrative contract, or a source missing on the branch."""
    held = task_meta.get("contract") or {}
    if contract_id not in held:
        raise TaskError(f"task {task_meta['id']} has no contract.{contract_id}: it is not its contract task")
    if held[contract_id]:
        raise TaskError(f"contract.{contract_id} of task {task_meta['id']} is already frozen (immutable): "
                        "a further change is a new contract task")
    cfg = load_config(project_dir)
    contract = registry.load(cfg)[contract_id]
    repo = next(r for r in cfg["repos"] if r["name"] == contract.provider)
    ref = task_meta.get("branch") or repo.get("base_branch") or cfg.get("conventions", {}).get("base_branch", "main")
    data = git_show(project_dir / repo.get("path", repo["name"]), ref, contract.source)
    task_dir = find_task(project_dir / "tasks", task_meta["id"])
    out = task_dir / "contract" / frozen_name(contract_id, contract.source)
    out.parent.mkdir(exist_ok=True)
    out.write_bytes(data)
    digest = sha256(data)
    write_meta(task_dir, {**task_meta, "contract": {**held, contract_id: digest}})
    return out, digest
