"""`contracts` commands (ADR 0013 section 7): list, show, who-consumes. Read only: config, git refs, task dirs.
Entry points: `python3 -m angon contracts ...` and the instance's `.claude/angon/bin/contracts.py`."""
import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path, PurePosixPath

from angon.contracts import openapi
from angon.contracts.registry import ContractError, load

CONFIG_REL = Path(".claude/angon.config.json")


def base_branch(cfg: dict, repo: str) -> str:
    """repos[].base_branch, else conventions.base_branch, else "main"."""
    entry = next((r for r in cfg.get("repos", []) if r["name"] == repo), {})
    return entry.get("base_branch") or cfg.get("conventions", {}).get("base_branch") or "main"


def read_source(project_dir: Path, cfg: dict, contract) -> bytes:
    """The provider's `source` as committed on its local base branch (never the working tree); ContractError
    naming repo, ref and path when it is absent."""
    entry = next(r for r in cfg["repos"] if r["name"] == contract.provider)
    ref = f"refs/heads/{base_branch(cfg, contract.provider)}"
    proc = subprocess.run(["git", "-C", str(project_dir / entry.get("path", entry["name"])), "show",
                           f"{ref}:{contract.source}"], capture_output=True)
    if proc.returncode != 0:
        raise ContractError(f"{contract.provider}: {contract.source} not found on {ref}")
    return proc.stdout


def frozen_path(project_dir: Path, contract, task: str) -> Path:
    """tasks/<task>_*/contract/<id><source suffix> (ADR 0013 section 2); ContractError naming the expected path
    when the file is missing."""
    task = task.zfill(4)
    name = contract.id + PurePosixPath(contract.source).suffix
    dirs = sorted((project_dir / "tasks").glob(f"{task}_*"))
    rel = f"tasks/{dirs[0].name if dirs else task + '_*'}/contract/{name}"
    if not (project_dir / rel).is_file():
        raise ContractError(f"task {task} has no frozen copy of {contract.id}: {rel} is missing")
    return project_dir / rel


def show(project_dir, cfg, c, path_prefix, task):
    if c.type == "narrative":
        return [f"{c.id} (narrative): described in docs/api-contracts.md"]
    if task:
        frozen = frozen_path(project_dir, c, task)
        data, where = frozen.read_bytes(), frozen.relative_to(project_dir).as_posix()
    else:
        data = read_source(project_dir, cfg, c)
        where = f"{c.provider}:{c.source} @ {base_branch(cfg, c.provider)}"
    head = f"{c.id} ({c.type}) {where}"
    if c.type == "file":
        return [head, f"sha256 {hashlib.sha256(data).hexdigest()}", f"size {len(data)}"]
    try:
        rows = openapi.operations(json.loads(data))
    except ValueError as exc:
        raise ContractError(f"{where}: not valid JSON ({exc})")
    rows = [r for r in rows if r["path"].startswith(path_prefix or "")]
    return [head, openapi.table(rows)]


def main(argv=None, project_dir=None) -> int:
    """Run a contracts command; errors go to stderr with exit code 1."""
    ap = argparse.ArgumentParser(prog="contracts", description="contract registry (ADR 0013), read only")
    ap.add_argument("--project-dir", default=str(project_dir or Path.cwd()))
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="id, type, provider -> consumers")
    s = sub.add_parser("show", help="operation table (openapi), sha256 and size (file), or the narrative pointer")
    s.add_argument("id")
    s.add_argument("--path", help="only operations whose path starts with PREFIX")
    s.add_argument("--task", help="read the frozen copy tasks/<NNNN>_*/contract/<id><suffix>")
    w = sub.add_parser("who-consumes", help="consumer repo names, one per line")
    w.add_argument("id")
    args = ap.parse_args(argv)
    root = Path(args.project_dir).resolve()
    try:
        try:
            cfg = json.loads((root / CONFIG_REL).read_text())
        except (OSError, ValueError) as exc:
            raise ContractError(f"cannot read {root / CONFIG_REL}: {exc}")
        contracts = load(cfg)
        if args.cmd == "list":
            lines = [f"{c.id}  {c.type}  {c.provider} -> {', '.join(x.repo for x in c.consumers) or '-'}"
                     for c in sorted(contracts.values(), key=lambda c: c.id)] or ["no contracts registered"]
        else:
            c = contracts.get(args.id)
            if c is None:
                raise ContractError(f"unknown contract '{args.id}' (known: {', '.join(sorted(contracts)) or 'none'})")
            if args.cmd == "who-consumes":
                lines = [x.repo for x in c.consumers]
            else:
                lines = show(root, cfg, c, args.path, args.task)
    except ContractError as exc:
        print(f"contracts: error: {exc}", file=sys.stderr)
        return 1
    if lines:
        print("\n".join(lines))
    return 0
