"""The close gate (ADR 0017): recorded check runs at the branch tree, close checks by changed path, companion paths.

`tasks.py test` runs a repo's configured commands verbatim (test_command, lint_command, repos[].close_checks) and
records each run with the tree of the working tree it ran on; `close` runs nothing and requires, for every task repo
with a diff, a green record whose tree equals the committed tree of the task branch (trunk: the base branch).
Diff = `git diff base...branch` of committed refs; a trunk repo has no reliable diff, so its `touched` paths count.
The commit gate (ADR 0019) asks the same of a commit: the git pre-commit hook calls `tasks.py commit-gate`."""
import os
import subprocess
from fnmatch import fnmatchcase
from pathlib import Path

from angon.contracts.check import dirty, git, task_branch
from angon.manifest import enabled_components
from angon.tasks import reports
from angon.tasks.store import (FINISHED, PLANNING_TYPES, TaskError, all_meta, base_branch, find_task, load_config,
                               trunk_repos)

# check names a close_check cannot take: the built-in checks and the contract command checks
RESERVED = ("test", "lint", "uncommitted", "test-paths", "spec", "report", "generate", "codegen")
UNSKIPPABLE = ("test", "lint", "uncommitted")  # a red suite or uncommitted work is not done (task #0114)
DEFAULT_TEST_PATHS = ["tests/*", "test/*", "*/tests/*", "*/test/*", "test_*", "*/test_*", "*_test.*", "*.test.*",
                      "*.spec.*", "*__tests__/*"]
SPEC_PATHS = {"openspec": "openspec/*", "speckit": "specs/*"}  # repos[].spec -> where its spec changes live


def repo_entry(cfg: dict, repo: str) -> dict:
    return next((r for r in cfg.get("repos", []) if r["name"] == repo), {"name": repo})


def repo_path(project_dir: Path, cfg: dict, repo: str) -> Path:
    return Path(project_dir) / repo_entry(cfg, repo).get("path", repo)


def _norm(path: str) -> str:
    return "/".join(Path(path).parts)


def root_path(project_dir: Path, cfg: dict, repo: str) -> Path:
    """The dir of the repo's git root (ADR 0026): the repo dir itself for a plain repo, the monorepo for a part."""
    entry = repo_entry(cfg, repo)
    return Path(project_dir) / (entry.get("git_root") or entry.get("path", repo))


def part_prefix(cfg: dict, repo: str) -> str:
    """The repo path relative to its git root: "" for a plain repo, `web` for the part `mono/web` (ADR 0026)."""
    entry = repo_entry(cfg, repo)
    path = _norm(entry.get("path", repo))
    root = _norm(entry.get("git_root") or path)
    return path[len(root):].lstrip("/")


def branch_dirs(cfg: dict, meta: dict) -> list:
    """The dirs (relative to project_dir) to create the task branch in: one per git root of the task's branch repos
    (parts of one root share one branch and one PR, ADR 0026); trunk repos and a task without a branch: none."""
    out = []
    for repo in meta.get("repos") or []:
        if repo in trunk_repos(cfg) or task_branch(cfg, meta, repo) == base_branch(cfg, repo):
            continue
        root = root_key(cfg, repo)
        if root not in out:
            out.append(root)
    return out


def root_key(cfg: dict, repo: str) -> str:
    """The repo's git root relative to project_dir, the key of `branch_dirs` and task.json `worktree` (ADR 0026)."""
    entry = repo_entry(cfg, repo)
    return _norm(entry.get("git_root") or entry.get("path", repo))


def worktree_roots(cfg: dict) -> dict:
    """{git root: N} of the roots whose repos set repos[].worktrees (ADR 0029)."""
    return {root_key(cfg, r["name"]): r["worktrees"] for r in cfg.get("repos", []) if r.get("worktrees")}


def worktree_dirs(cfg: dict, meta: dict) -> list:
    """The task's `branch_dirs` whose git root has repos[].worktrees: each gets a slot (`tasks.py worktree add`)."""
    roots = worktree_roots(cfg)
    return [d for d in branch_dirs(cfg, meta) if d in roots]


def work_root(project_dir: Path, cfg: dict, meta: dict, repo: str) -> Path:
    """The task's checkout of the repo's git root: its slot (task.json `worktree`, keyed by git root), else
    root_path (sequential repo, or no worktree recorded)."""
    slot = (meta.get("worktree") or {}).get(root_key(cfg, repo))
    return Path(project_dir) / slot if slot else root_path(project_dir, cfg, repo)


def work_path(project_dir: Path, cfg: dict, meta: dict, repo: str) -> Path:
    """The task's working tree of `repo` (ADR 0029): work_root plus the part prefix (ADR 0026); every working-tree
    reader (test runs, uncommitted, contract commands) goes through it."""
    root, prefix = work_root(project_dir, cfg, meta, repo), part_prefix(cfg, repo)
    return root / prefix if prefix else root


def subtree(path: Path, tree_ish: str, prefix: str) -> str:
    """The tree sha of `tree_ish`, or of its `prefix` subdir for a part ("" when the part has no files there)."""
    if not prefix:
        return _git_out(path, "rev-parse", f"{tree_ish}^{{tree}}")
    proc = git(path, "rev-parse", "-q", "--verify", f"{tree_ish}:{prefix}")
    return proc.stdout.decode().strip() if proc.returncode == 0 else ""


def alias(cfg: dict, repo: str) -> str:
    return repo_entry(cfg, repo).get("alias") or repo


def commands(entry: dict) -> dict:
    """{check name: command} of a repo: test, lint (when configured), then every close_check."""
    out = {name: entry.get(key) for name, key in (("test", "test_command"), ("lint", "lint_command"))
           if entry.get(key)}
    out.update((c["name"], c["command"]) for c in entry.get("close_checks") or [])
    return out


def is_test_path(path: str, globs) -> bool:
    return any(fnmatchcase(path, g) for g in globs)


def _git_out(path, *args) -> str:
    proc = git(path, *args)
    if proc.returncode != 0:
        raise TaskError(f"git {' '.join(args)} failed in {path}: {proc.stderr.decode().strip()}")
    return proc.stdout.decode().strip()


def require_git(path: Path, repo: str):
    if git(path, "rev-parse", "--git-dir").returncode != 0:
        raise TaskError(f"{repo}: {path} is not a git repo (repos[].path)")


def tree_of(path: Path, prefix: str = "") -> str:
    """The tree sha of the working tree: HEAD plus every uncommitted and untracked, non-ignored file (a temporary
    index, the real one is untouched); with `prefix`, the tree of that part only (ADR 0026)."""
    index = Path(_git_out(path, "rev-parse", "--git-path", f"angon-test.{os.getpid()}.index"))
    index = index if index.is_absolute() else Path(path) / index
    env = {**os.environ, "GIT_INDEX_FILE": str(index)}
    try:
        for args in (("read-tree", "HEAD"), ("add", "-A")):
            subprocess.run(["git", "-C", str(path), *args], env=env, capture_output=True, check=True)
        tree = subprocess.run(["git", "-C", str(path), "write-tree"], env=env, capture_output=True, check=True,
                              text=True).stdout.strip()
        return subtree(path, tree, prefix) if prefix else tree
    finally:
        index.unlink(missing_ok=True)


def changed_paths(project_dir: Path, cfg: dict, meta: dict) -> dict:
    """{repo: [repo-relative paths]} of the task repos with a diff: committed `base...branch` for a branch repo (no
    task branch, no branch ref or no repo dir: no diff; a dir that is not a git repo: TaskError; a monorepo part:
    only the paths under the part, ADR 0026), the `touched` entries under the repo path for a trunk repo."""
    out = {}
    for repo in meta.get("repos") or []:
        entry = repo_entry(cfg, repo)
        if repo in trunk_repos(cfg):
            prefix = entry.get("path", repo).rstrip("/") + "/"
            paths = [t[len(prefix):] for t in meta.get("touched") or [] if t.startswith(prefix)]
        else:
            path = repo_path(project_dir, cfg, repo)
            base, branch = base_branch(cfg, repo), task_branch(cfg, meta, repo)
            if branch == base or not path.exists():
                continue
            require_git(path, repo)
            root, prefix = root_path(project_dir, cfg, repo), part_prefix(cfg, repo)
            if git(root, "rev-parse", "--verify", "-q", f"refs/heads/{branch}").returncode:
                continue
            paths = _git_out(root, "diff", "--name-only", f"refs/heads/{base}...refs/heads/{branch}",
                             *(["--", prefix] if prefix else [])).splitlines()
            paths = [p[len(prefix) + 1:] for p in paths] if prefix else paths
        if paths:
            out[repo] = paths
    return out


def uncommitted_rows(project_dir: Path, cfg: dict, meta: dict) -> list:
    """A failing row `uncommitted` for every branch repo of the task that is on its task branch with a dirty working
    tree (tracked changes or untracked, non-ignored files; a monorepo part: only under the part, ADR 0026), read in
    the task's worktree slot when it has one (work_path, ADR 0029): uncommitted work is not delivered work
    (ADR 0017)."""
    rows = []
    for repo in meta.get("repos") or []:
        path, branch = work_path(project_dir, cfg, meta, repo), task_branch(cfg, meta, repo)
        if repo in trunk_repos(cfg) or branch == base_branch(cfg, repo) or not path.exists():
            continue
        require_git(path, repo)
        root, prefix = work_root(project_dir, cfg, meta, repo), part_prefix(cfg, repo)
        if git(root, "symbolic-ref", "-q", "--short", "HEAD").stdout.decode().strip() == branch and dirty(root, prefix):
            rows.append({"repo": repo, "check": "uncommitted", "ok": False,
                         "detail": f"uncommitted work on {branch}: commit or stash, then tasks.py test {meta['id']}"})
    return rows


def newest_run(meta: dict, repo: str, check: str) -> dict | None:
    return next((r for r in reversed(meta.get("test_runs") or []) if r["repo"] == repo and r["check"] == check), None)


def gate_rows(project_dir: Path, cfg: dict, meta: dict, changed: dict, skip=()) -> list:
    """Rows {repo, check, ok, detail} for every repo with a diff: each required check (test, lint, close_checks whose
    paths match) needs its newest record green at the committed tree; then the companion paths (test-paths, spec)
    when a code path changed (not a test path, not *.md, not docs/, not VERSION), and with the specialists component
    the specialist report (reports.close_row, ADR 0018). Checks in skip are ok with `skipped`."""
    rows = []
    for repo, paths in changed.items():
        entry, path = repo_entry(cfg, repo), repo_path(project_dir, cfg, repo)
        require_git(path, repo)
        ref = task_branch(cfg, meta, repo)
        tree = subtree(path, f"refs/heads/{ref}", part_prefix(cfg, repo))
        required = [n for n in ("test", "lint") if n in commands(entry)]
        required += [c["name"] for c in entry.get("close_checks") or []
                     if "paths" not in c or any(is_test_path(p, c["paths"]) for p in paths)]
        for name in required:
            run = newest_run(meta, repo, name)
            if run and run["ok"] and run["tree"] == tree:
                rows.append({"repo": repo, "check": name, "ok": True, "detail": f"green (run at {run['head_sha'][:7]})"})
                continue
            state = ("no run" if not run else f"red at {run['head_sha'][:7]}" if not run["ok"]
                     else f"stale (run at {run['head_sha'][:7]}, {ref} changed since)")
            rows.append({"repo": repo, "check": name, "ok": False, "detail": f"{state}: run `python3 .claude/angon/bin/"
                         f"tasks.py test {meta['id']} --repo {alias(cfg, repo)} --check {name}`"})
        test_globs = entry.get("test_paths", DEFAULT_TEST_PATHS)
        code = [p for p in paths if not is_test_path(p, test_globs) and not p.endswith(".md")
                and not p.startswith("docs/") and p != "VERSION"]
        if code and entry.get("test_command") and test_globs:
            ok = any(is_test_path(p, test_globs) for p in paths)
            more = ", ..." if len(code) > 1 else ""
            rows.append({"repo": repo, "check": "test-paths", "ok": ok, "detail": "tests changed" if ok else
                         f"code changed ({code[0]}{more}) but no test path (repos[].test_paths)"})
        spec = SPEC_PATHS.get(entry.get("spec"))
        if code and spec:
            ok = any(fnmatchcase(p, spec) for p in paths)
            rows.append({"repo": repo, "check": "spec", "ok": ok,
                         "detail": f"{spec[:-2]}/ changed" if ok else f"code changed but no {spec[:-2]}/ change"})
        if code and "specialists" in enabled_components(project_dir):
            task_dir = find_task(Path(project_dir) / "tasks", meta["id"])
            rows.append(reports.close_row(task_dir, alias(cfg, repo), repo, ref))
    for r in rows:
        if r["check"] in skip:
            r.update(ok=True, detail="skipped", skipped=True)
    return rows


# --- commit gate (ADR 0019): the git pre-commit hook --------------------------------------------------------------

IN_PROGRESS = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply")  # under the git dir


def main_root(repo_dir: Path) -> Path:
    """The main checkout of a linked worktree (the parent of `--git-common-dir`, ADR 0029), else `repo_dir`."""
    git_dir, common = _git_out(repo_dir, "rev-parse", "--git-dir", "--git-common-dir").splitlines()
    git_dir, common = (Path(repo_dir, p).resolve() for p in (git_dir, common))
    return common.parent if git_dir != common else Path(repo_dir)


def tasks_for_branch(project_dir: Path, cfg: dict, repo_dir: Path, branch: str) -> list:
    """[(meta, repo name)] of the open work task whose branch is `branch`, one per configured branch repo with its
    git root at `repo_dir` (a plain repo, or the parts of a monorepo, ADR 0026); [] for an unconfigured or trunk
    repo, the base branch, or no such task."""
    target = Path(repo_dir).resolve()
    repos = [r["name"] for r in cfg.get("repos", []) if root_path(project_dir, cfg, r["name"]).resolve() == target
             and r["name"] not in trunk_repos(cfg) and branch != base_branch(cfg, r["name"])]
    if not repos:
        return []
    tasks_root = Path(project_dir) / "tasks"
    metas = all_meta(tasks_root) if tasks_root.is_dir() else {}
    found = [(next((m for m in metas.values() if m.get("branch") == branch and repo in (m.get("repos") or [])
                    and m.get("status") not in FINISHED and m.get("type") not in PLANNING_TYPES), None), repo)
             for repo in repos]
    return [(m, repo) for m, repo in found if m]


def commit_gate(project_dir: Path, repo_dir: Path) -> str | None:
    """None when a commit in `repo_dir` may proceed, else the blocked message. The commit's tree (`git write-tree` of
    the index git hands the hook, also for `commit -a` / `commit <paths>`) needs, for the task of the current branch,
    the newest test and lint record (when configured) green at that tree; in a monorepo, each part the commit touches
    against its own records at its subtree (ADR 0026); a linked worktree counts as its main checkout's repo
    (main_root, ADR 0029). Passes: detached HEAD, a merge, rebase,
    cherry-pick or revert in progress, a branch with no open task, a repo with no test or lint command."""
    proc = git(repo_dir, "symbolic-ref", "-q", "--short", "HEAD")
    if proc.returncode != 0:
        return None
    if any(Path(repo_dir, _git_out(repo_dir, "rev-parse", "--git-path", n)).exists() for n in IN_PROGRESS):
        return None
    cfg = load_config(Path(project_dir))
    staged = _git_out(repo_dir, "write-tree")
    blocked = []
    for meta, repo in tasks_for_branch(project_dir, cfg, main_root(repo_dir), proc.stdout.decode().strip()):
        required = [n for n in ("test", "lint") if n in commands(repo_entry(cfg, repo))]
        prefix = part_prefix(cfg, repo)
        if not required or prefix and not _git_out(repo_dir, "diff", "--cached", "--name-only", "--", prefix):
            continue  # a part the commit does not touch
        tree = subtree(repo_dir, staged, prefix) if prefix else staged
        problems = []
        for name in required:
            run = newest_run(meta, repo, name)
            if run and run["ok"] and run["tree"] == tree:
                continue
            problems.append(f"{name}: " + ("no run" if not run else f"red at {run['head_sha'][:7]}" if not run["ok"]
                                           else f"stale (tested tree at {run['head_sha'][:7]} differs: edits since "
                                           "the run, unstaged or untracked files)"))
        if problems:
            blocked.append(f"angon pre-commit: blocked: task {meta['id']} has no green record for the tree being "
                           f"committed ({'; '.join(problems)}).\nRun `python3 .claude/angon/bin/tasks.py test "
                           f"{meta['id']} --repo {alias(cfg, repo)}`, then commit exactly the tested tree. Only the "
                           f"user may bypass this with --no-verify.")
    return "\n".join(blocked) or None
