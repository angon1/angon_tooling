"""Contract checks (ADR 0013 sections 2, 4, 5): git reads, the binding check, the task check (the close table
without closing), freezing a contract task's source, and the state file .claude/angon/state/contracts.json.
Hashes are SHA-256 of committed files (`git show <ref>:<path>`), never the working tree; base refs are local
(no fetch)."""
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path, PurePosixPath

from angon.contracts import openapi, registry
from angon.contracts.registry import ContractError
from angon.tasks.store import FINISHED, TaskError, all_meta, find_task, load_config, task_id_of, trunk_repos, write_meta

STATE_REL = Path(".claude/angon/state/contracts.json")
ENVRUN_REL = Path(".claude/angon/bin/envrun")
FAILING = ("drift", "missing")  # binding statuses that make `contracts check` exit 1


def base_branch(cfg: dict, repo: str) -> str:
    """repos[].base_branch, else conventions.base_branch, else "main"."""
    entry = next((r for r in cfg.get("repos", []) if r["name"] == repo), {})
    return entry.get("base_branch") or cfg.get("conventions", {}).get("base_branch") or "main"


def repo_dir(project_dir: Path, cfg: dict, repo: str) -> Path:
    entry = next(r for r in cfg["repos"] if r["name"] == repo)
    return Path(project_dir) / entry.get("path", entry["name"])


def git(repo_path, *args):
    return subprocess.run(["git", "-C", str(repo_path), *args], capture_output=True)


def git_show(repo_path, ref: str, path: str) -> bytes | None:
    """The bytes of `path` (relative to `repo_path`, which may be a monorepo part) as committed on `ref`; None when
    the ref, the path or the repo is absent."""
    proc = git(repo_path, "show", f"{ref}:./{path}")
    return proc.stdout if proc.returncode == 0 else None


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def frozen_name(contract_id: str, source: str) -> str:
    """'items', 'openapi.json' -> 'items.json' (the source's suffix; none when it has none)."""
    return contract_id + PurePosixPath(source).suffix


def frozen_path(project_dir: Path, contract, task: str) -> Path:
    """tasks/<task>_*/contract/<id><source suffix> (ADR 0013 section 2); ContractError naming the expected path
    when the file is missing."""
    task = task_id_of(task)
    dirs = sorted((Path(project_dir) / "tasks").glob(f"{task}_*"))
    rel = f"tasks/{dirs[0].name if dirs else task + '_*'}/contract/{frozen_name(contract.id, contract.source)}"
    if not (Path(project_dir) / rel).is_file():
        raise ContractError(f"task {task} has no frozen copy of {contract.id}: {rel} is missing")
    return Path(project_dir) / rel


def frozen_hashes(metas: dict, contract_id: str) -> dict:
    """{sha256: task id} of every contract task whose `contract.<id>` holds a hash and that an unfinished task still
    builds on (`contract_ref.<id>` == it); a change nothing planned will finish is drift (metas: {task id: meta})."""
    open_refs = {(m.get("contract_ref") or {}).get(contract_id) for m in metas.values()
                 if m.get("status") not in FINISHED}
    return {h: tid for tid, m in sorted(metas.items())
            if tid in open_refs and (h := (m.get("contract") or {}).get(contract_id))}


def task_metas(project_dir: Path) -> dict:
    tasks = Path(project_dir) / "tasks"
    return all_meta(tasks) if tasks.is_dir() else {}


def file_contracts(cfg: dict) -> list:
    """The contracts of the registry, sorted by id (ContractError when it is invalid)."""
    return [c for _, c in sorted(registry.load(cfg).items())]


# --- binding check (ADR 0013 section 5) -------------------------------------------------------------------------

def binding_status(copy: bytes | None, source: bytes | None, frozen: dict) -> str:
    """ok | missing (either side absent on its base) | pending <task> (the differing side equals a frozen copy of
    that contract task: a planned change half merged) | drift."""
    if copy is None or source is None:
        return "missing"
    if copy == source:
        return "ok"
    for side in (copy, source):
        if sha256(side) in frozen:
            return f"pending {frozen[sha256(side)]}"
    return "drift"


def binding_check(project_dir: Path, cfg: dict, metas: dict | None = None) -> dict:
    """{contract id: {consumer repo: status}}: each consumer's copy on its base branch against the provider's
    source on its base branch. Hash reads only, no commands. metas: {task id: meta} (default: read tasks/)."""
    metas = task_metas(project_dir) if metas is None else metas
    out = {}
    for c in file_contracts(cfg):
        source = git_show(repo_dir(project_dir, cfg, c.provider), f"refs/heads/{base_branch(cfg, c.provider)}",
                          c.source)
        frozen = frozen_hashes(metas, c.id)
        out[c.id] = {con.repo: binding_status(
            git_show(repo_dir(project_dir, cfg, con.repo), f"refs/heads/{base_branch(cfg, con.repo)}", con.copy),
            source, frozen) for con in c.consumers}
    return out


def base_shas(project_dir: Path, cfg: dict) -> dict:
    """{repo: sha of its local base branch, or None} for every repo of a contract."""
    repos = sorted({r for c in file_contracts(cfg) for r in (c.provider, *(x.repo for x in c.consumers))})
    out = {}
    for repo in repos:
        proc = git(repo_dir(project_dir, cfg, repo), "rev-parse", "--verify", "-q",
                   f"refs/heads/{base_branch(cfg, repo)}")
        out[repo] = proc.stdout.decode().strip() if proc.returncode == 0 else None
    return out


def write_state(project_dir: Path, cfg: dict, results: dict, now: float | None = None) -> Path:
    """The one writer of .claude/angon/state/contracts.json (ADR 0012 convention: temp file + rename,
    `written_at`): {written_at, base_shas: {repo: sha}, contracts: {id: {consumers: {repo: status}}}}.
    results: the output of binding_check. Returns the path."""
    path = Path(project_dir) / STATE_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    state = {"written_at": time.time() if now is None else now, "base_shas": base_shas(project_dir, cfg),
             "contracts": {cid: {"consumers": cons} for cid, cons in sorted(results.items())}}
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(state, indent=2) + "\n")
    os.replace(tmp, path)
    return path


def refresh_state(project_dir: Path, cfg: dict) -> dict:
    """Run the binding check and write the state file (the session-status hook at session start); returns the
    binding_check results."""
    results = binding_check(project_dir, cfg)
    write_state(project_dir, cfg, results)
    return results


def read_state(project_dir: Path, cfg: dict) -> dict | None:
    """The recorded results {contract id: {consumer repo: status}} of the state file; None when it is absent,
    unreadable, or stale (a recorded base sha differs from the repo's current base sha). Never runs the check."""
    try:
        state = json.loads((Path(project_dir) / STATE_REL).read_text())
        if state["base_shas"] != base_shas(project_dir, cfg):
            return None
        return {cid: entry["consumers"] for cid, entry in state["contracts"].items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def problems(results: dict) -> list:
    """[(contract id, consumer repo, status)] of every status but ok, sorted."""
    return sorted((cid, repo, st) for cid, cons in results.items() for repo, st in cons.items() if st != "ok")


# --- task check (ADR 0013 section 4, the close table without closing) -------------------------------------------

def task_branch(cfg: dict, meta: dict, repo: str) -> str:
    """The branch a task's work in `repo` is on: the base branch for a trunk repo or a task without a branch."""
    if repo in trunk_repos(cfg) or not meta.get("branch"):
        return base_branch(cfg, repo)
    return meta["branch"]


def source_change(contract, old: bytes, new: bytes) -> str | None:
    """None when the provider's source is unchanged, else "additive" or "breaking": `openapi.classify` for an
    openapi contract (a byte change with an equal document, e.g. formatting, is additive), "breaking" for any
    change of a `file` contract."""
    if old == new:
        return None
    if contract.type != "openapi":
        return "breaking"
    kind, _ = openapi.classify(openapi.parse(old, f"{contract.id} (old)"), openapi.parse(new, f"{contract.id} (new)"))
    return kind or "additive"


def dirty(path: Path, prefix: str = "") -> bool:
    """Uncommitted or untracked, non-ignored files in the repo at `path`, or only under `prefix` (a monorepo part)."""
    return bool(git(path, "status", "--porcelain", *(["--", prefix] if prefix else [])).stdout.strip())


def run_command(project_dir: Path, repo: str, path: Path, command: str):
    """Run a project command in the repo through the instance's envrun (the repo's .env and .env.local over the
    process env) when the env component ships it, else with the process env only."""
    envrun = Path(project_dir) / ENVRUN_REL
    argv = ["sh", "-c", command]
    if envrun.is_file():
        argv = [sys.executable, str(envrun), repo, "--", *argv]
    return subprocess.run(argv, cwd=path, capture_output=True, text=True)


def no_diff(project_dir: Path, repo: str, path: Path, command: str) -> tuple:
    """(ok, detail): run `command` in a clean repo (`git status --porcelain` empty, else refused without running)
    and check it stays clean. The caller has checked that HEAD is the task branch."""
    if dirty(path):
        return False, f"working tree not clean: commit or stash first, then `{command}` runs"
    proc = run_command(project_dir, repo, path, command)
    if proc.returncode != 0:
        tail = (proc.stderr.strip().splitlines() or [""])[-1]
        return False, f"`{command}` exited {proc.returncode}{': ' + tail if tail else ''}"
    if dirty(path):
        return False, f"`{command}` leaves a diff: commit its output"
    return True, "no diff"


def expected_source(project_dir: Path, cfg: dict, contract, ref: str | None, metas: dict,
                    branch: str | None = None) -> tuple:
    """(bytes or None, label, problem or None) of what the task must match: the frozen copy of contract task
    `ref`, or the provider's source on `branch` (default: its base branch; "base" or no ref)."""
    if ref and ref != "base":
        if not (metas.get(ref, {}).get("contract") or {}).get(contract.id):
            return None, f"frozen copy of {ref}", f"contract task {ref} has not frozen {contract.id} yet"
        try:
            return frozen_path(project_dir, contract, ref).read_bytes(), f"frozen copy of {ref}", None
        except ContractError as exc:
            return None, f"frozen copy of {ref}", str(exc)
    base = branch or base_branch(cfg, contract.provider)
    data = git_show(repo_dir(project_dir, cfg, contract.provider), f"refs/heads/{base}", contract.source)
    label = f"{contract.provider} {base}"
    return data, label, None if data is not None else f"{contract.source} missing on {label}"


def task_check(project_dir: Path, cfg: dict, meta: dict, metas: dict | None = None, skip=(), changed=None) -> list:
    """The checks `close` runs for this task (ADR 0013 section 4), as rows {contract, repo, check, ok, detail};
    check is generate | source | copy | codegen; a compared source row also has `change` (source_change). Commands
    run only after every repo that runs one has HEAD on the task's branch, else ContractError "check out <branch>"
    and nothing runs. skip: command checks (generate, codegen) not to run: their rows are ok with `skipped`, and
    they need no HEAD. A task holding the provider of C and no contract_ref.C (ADR 0016): its copy rows expect the
    provider's source on the task branch, and its source row accepts a change when every consumer of C is in the
    task. changed: the repos with a diff (ADR 0017): generate/codegen rows only for those (None: every repo). HEAD and
    the commands are read in the task's working tree (gate.work_path, ADR 0029); the other rows read committed refs."""
    metas = task_metas(project_dir) if metas is None else metas
    repos = set(meta.get("repos") or [])
    held, refs = meta.get("contract") or {}, meta.get("contract_ref") or {}
    plan = []  # (contract, repo, check, payload)
    for c in file_contracts(cfg):
        runs_in = lambda repo: changed is None or repo in changed
        if c.provider in repos:
            if c.generate and runs_in(c.provider):
                plan.append((c, c.provider, "generate", c.generate))
            if c.id not in held:
                plan.append((c, c.provider, "source", None))
        for con in c.consumers:
            if con.repo in repos:
                plan.append((c, con.repo, "copy", con.copy))
                if con.codegen and runs_in(con.repo):
                    plan.append((c, con.repo, "codegen", con.codegen))
    from angon.tasks.gate import work_path  # gate imports this module
    runs = {repo for _, repo, check, _ in plan if check in ("generate", "codegen") and check not in skip}
    for repo in sorted(runs):
        want = task_branch(cfg, meta, repo)
        head = git(work_path(project_dir, cfg, meta, repo), "symbolic-ref", "--quiet", "--short", "HEAD")
        head = head.stdout.decode().strip() if head.returncode == 0 else "detached"
        if head != want:
            raise ContractError(f"{repo}: check out {want} (HEAD is {head})")
    out = []
    for c, repo, check, payload in plan:
        row = {"contract": c.id, "repo": repo, "check": check}
        path = repo_dir(project_dir, cfg, repo)
        if check in skip:
            row.update(ok=True, detail="skipped", skipped=True)
        elif check in ("generate", "codegen"):
            row["ok"], row["detail"] = no_diff(project_dir, repo, work_path(project_dir, cfg, meta, repo), payload)
        else:
            branch = task_branch(cfg, meta, repo)
            rel = c.source if check == "source" else payload
            actual = git_show(path, f"refs/heads/{branch}", rel)
            spanning = c.provider in repos and c.id not in refs
            own = task_branch(cfg, meta, c.provider) if spanning and check == "copy" else None
            want, label, problem = expected_source(project_dir, cfg, c, refs.get(c.id), metas, own)
            if problem:
                row.update(ok=False, detail=problem)
            elif actual is None:
                row.update(ok=False, detail=f"{rel} missing on {branch}")
            elif check == "source":
                change = source_change(c, want, actual)
                whole = spanning and all(con.repo in repos for con in c.consumers)
                detail = f"equals {label}" if change is None else f"{change} change vs {label}"
                row.update(ok=change is None or whole, change=change,
                           detail=detail + ("; every consumer is in the task" if change and whole else ""))
            else:
                ok = sha256(actual) == sha256(want)
                row.update(ok=ok, detail=f"equals {label}" if ok else f"{rel} differs from {label}")
        out.append(row)
    return out


# --- freeze (ADR 0013 section 2) ----------------------------------------------------------------------------------

def freeze(project_dir, task_meta, contract_id):
    """Write the frozen copy of contract_id for this contract task and store its hash in task.json; returns
    (path of the copy, sha256 hex). Refuses (TaskError) a task without `contract.<id>`, an already frozen one
    (immutable), a task without a branch on a non-trunk provider, or a source missing on the branch. Called by `tasks.py close` (task #0084); the caller holds task_lock."""
    held = task_meta.get("contract") or {}
    if contract_id not in held:
        raise TaskError(f"task {task_meta['id']} has no contract.{contract_id}: it is not its contract task")
    if held[contract_id]:
        raise TaskError(f"contract.{contract_id} of task {task_meta['id']} is already frozen (immutable): "
                        "a further change is a new contract task")
    cfg = load_config(project_dir)
    contract = registry.load(cfg)[contract_id]
    if contract.provider not in trunk_repos(cfg) and not task_meta.get("branch"):
        raise TaskError(f"task {task_meta['id']} has no branch for {contract.provider}: nothing to freeze from "
                        "(set the task's repos so it gets its branch)")
    path = repo_dir(project_dir, cfg, contract.provider)
    ref = task_branch(cfg, task_meta, contract.provider)
    data = git_show(path, f"refs/heads/{ref}", contract.source)
    if data is None:
        raise TaskError(f"cannot read {contract.source} on {ref} in {path}")
    task_dir = find_task(Path(project_dir) / "tasks", task_meta["id"])
    out = task_dir / "contract" / frozen_name(contract_id, contract.source)
    out.parent.mkdir(exist_ok=True)
    out.write_bytes(data)
    digest = sha256(data)
    write_meta(task_dir, {**task_meta, "contract": {**held, contract_id: digest}})
    return out, digest
