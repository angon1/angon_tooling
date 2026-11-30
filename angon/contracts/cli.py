"""`contracts` commands (ADR 0013 section 7): list, show, who-consumes, diff, check [--task]. All but `check --task`
are read only (config, git refs, task dirs; `check` writes only the state file); `check --task` runs the project's
`generate`/`codegen` commands. Entry points: `python3 -m angon contracts ...` and the instance's `.claude/angon/bin/contracts.py`."""
import argparse
import hashlib
import json
import sys
from pathlib import Path

from angon.contracts import check, openapi
from angon.contracts.check import frozen_path, git, git_show, repo_dir
from angon.contracts.registry import ContractError, load
from angon.tasks import gate
from angon.tasks.store import TaskError, base_branch, find_task, git_root, read_meta

CONFIG_REL = Path(".claude/angon.config.json")


def read_source(project_dir: Path, cfg: dict, contract) -> bytes:
    """The provider's `source` as committed on its local base branch (never the working tree); ContractError
    naming repo, ref and path when it is absent."""
    ref = f"refs/heads/{base_branch(cfg, contract.provider)}"
    data = git_show(repo_dir(project_dir, cfg, contract.provider), ref, contract.source)
    if data is None:
        raise ContractError(f"{contract.provider}: {contract.source} not found on {ref}")
    return data


def show(project_dir, cfg, c, path_prefix, task):
    if task:
        frozen = frozen_path(project_dir, c, task)
        data, where = frozen.read_bytes(), frozen.relative_to(project_dir).as_posix()
    else:
        data = read_source(project_dir, cfg, c)
        where = f"{c.provider}:{c.source} @ {base_branch(cfg, c.provider)}"
    head = f"{c.id} ({c.type}) {where}"
    if c.type == "file":
        return [head, f"sha256 {hashlib.sha256(data).hexdigest()}", f"size {len(data)}"]
    rows = [r for r in openapi.operations(openapi.parse(data, where)) if r["path"].startswith(path_prefix or "")]
    return [head, openapi.table(rows)]


def diff(project_dir, cfg, c, task):
    """The source on the provider's base branch vs the task's frozen copy or, without task, vs the source committed
    on the provider's current branch (HEAD): a header, the classification (no change | additive | breaking) and one
    line per change. Informational: the caller exits 0 whatever the classification."""
    old = read_source(project_dir, cfg, c)
    if task:
        frozen = frozen_path(project_dir, c, task)
        new, where = frozen.read_bytes(), frozen.relative_to(project_dir).as_posix()
    else:
        path = repo_dir(project_dir, cfg, c.provider)
        where = git(path, "rev-parse", "--abbrev-ref", "HEAD").stdout.decode().strip()
        new = git_show(path, "HEAD", c.source)
        if new is None:
            raise ContractError(f"{c.provider}: {c.source} not found on {where}")
    head = f"{c.id} ({c.type}) {c.provider}:{c.source} {base_branch(cfg, c.provider)} -> {where}"
    if c.type == "file":
        rows = [] if old == new else [("breaking", f"{c.source} changed (sha256 {hashlib.sha256(old).hexdigest()[:12]}"
                                                   f" -> {hashlib.sha256(new).hexdigest()[:12]})")]
        kind = rows[0][0] if rows else None
    else:
        kind, rows = openapi.classify(openapi.parse(old, f"{c.provider}:{c.source}"), openapi.parse(new, where))
    return [head, kind or "no change"] + [f"  {k}  {text}" for k, text in rows]


def run_check(root: Path, cfg: dict, task: str | None) -> int:
    """Print the binding check (and write the state file) or, with task, the task check rows; exit 1 on drift or
    missing, or on a failing task row."""
    if task:
        meta = read_meta(find_task(root / "tasks", task))
        found = check.task_check(root, cfg, meta, changed=set(gate.changed_paths(root, cfg, meta)))
        for r in found:
            print(f"{'ok  ' if r['ok'] else 'FAIL'}  {r['contract']}  {r['repo']}  {r['check']}: {r['detail']}")
        if not found:
            print(f"no contract checks apply to task {meta['id']}")
        return 0 if all(r["ok"] for r in found) else 1
    results = check.binding_check(root, cfg)
    check.write_state(root, cfg, results)
    lines = [f"{cid}  {repo}  {status}" for cid, cons in results.items() for repo, status in cons.items()]
    print("\n".join(lines) if lines else "no contracts to check")
    return 1 if any(s in check.FAILING for cons in results.values() for s in cons.values()) else 0


def main(argv=None, project_dir=None) -> int:
    """Run a contracts command; errors go to stderr with exit code 1."""
    ap = argparse.ArgumentParser(prog="contracts", description="contract registry (ADR 0013), read only")
    ap.add_argument("--project-dir", default=str(project_dir or Path.cwd()))
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="id, type, provider -> consumers")
    s = sub.add_parser("show", help="operation table (openapi), or sha256 and size (file)")
    s.add_argument("id")
    s.add_argument("--path", help="only operations whose path starts with PREFIX")
    s.add_argument("--task", help="read the frozen copy tasks/<NNNN>_*/contract/<id><suffix>")
    w = sub.add_parser("who-consumes", help="consumer repo names, one per line")
    w.add_argument("id")
    d = sub.add_parser("diff", help="classify the change (additive, breaking) of the provider source on its base "
                       "branch vs its current branch, or vs a task's frozen copy; always exit 0")
    d.add_argument("id")
    d.add_argument("--task", help="compare with the frozen copy tasks/<NNNN>_*/contract/<id><suffix>")
    k = sub.add_parser("check", help="binding check: each consumer copy vs the provider source on the base "
                       "branches (ok, drift, missing, pending <task>); writes .claude/angon/state/contracts.json")
    k.add_argument("--task", help="the contract close checks of task NNNN without closing (runs generate/codegen "
                   "in the repos with a diff)")
    args = ap.parse_args(argv)
    root = Path(args.project_dir).resolve()
    try:
        try:
            cfg = json.loads((root / CONFIG_REL).read_text())
        except (OSError, ValueError) as exc:
            raise ContractError(f"cannot read {root / CONFIG_REL}: {exc}")
        for r in cfg.get("repos", []):  # as config load does: a part's slot is keyed by its git root (ADR 0026/0029)
            r["git_root"] = git_root(root, r.get("path", r["name"]))
        contracts = load(cfg)
        if args.cmd == "check":
            return run_check(root, cfg, args.task)
        if args.cmd == "list":
            lines = [f"{c.id}  {c.type}  {c.provider} -> {', '.join(x.repo for x in c.consumers) or '-'}"
                     for c in sorted(contracts.values(), key=lambda c: c.id)] or ["no contracts registered"]
        else:
            c = contracts.get(args.id)
            if c is None:
                raise ContractError(f"unknown contract '{args.id}' (known: {', '.join(sorted(contracts)) or 'none'})")
            if args.cmd == "who-consumes":
                lines = [x.repo for x in c.consumers]
            elif args.cmd == "diff":
                lines = diff(root, cfg, c, args.task)
            else:
                lines = show(root, cfg, c, args.path, args.task)
    except (ContractError, TaskError) as exc:
        print(f"contracts: error: {exc}", file=sys.stderr)
        return 1
    if lines:
        print("\n".join(lines))
    return 0
