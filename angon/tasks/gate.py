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

from angon.contracts.check import base_branch, dirty, git, task_branch
from angon.manifest import enabled_components
from angon.tasks import reports
from angon.tasks.store import FINISHED, PLANNING_TYPES, TaskError, all_meta, find_task, load_config, trunk_repos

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


def tree_of(path: Path) -> str:
    """The tree sha of the working tree: HEAD plus every uncommitted and untracked, non-ignored file (a temporary
    index, the real one is untouched)."""
    index = Path(_git_out(path, "rev-parse", "--git-path", f"angon-test.{os.getpid()}.index"))
    index = index if index.is_absolute() else Path(path) / index
    env = {**os.environ, "GIT_INDEX_FILE": str(index)}
    try:
        for args in (("read-tree", "HEAD"), ("add", "-A")):
            subprocess.run(["git", "-C", str(path), *args], env=env, capture_output=True, check=True)
        return subprocess.run(["git", "-C", str(path), "write-tree"], env=env, capture_output=True, check=True,
                              text=True).stdout.strip()
    finally:
        index.unlink(missing_ok=True)


def changed_paths(project_dir: Path, cfg: dict, meta: dict) -> dict:
    """{repo: [repo-relative paths]} of the task repos with a diff: committed `base...branch` for a branch repo (no
    task branch, no branch ref or no repo dir: no diff; a dir that is not a git repo: TaskError), the `touched`
    entries under the repo path for a trunk repo."""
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
            if git(path, "rev-parse", "--verify", "-q", f"refs/heads/{branch}").returncode:
                continue
            paths = _git_out(path, "diff", "--name-only", f"refs/heads/{base}...refs/heads/{branch}").splitlines()
        if paths:
            out[repo] = paths
    return out


def uncommitted_rows(project_dir: Path, cfg: dict, meta: dict) -> list:
    """A failing row `uncommitted` for every branch repo of the task that is on its task branch with a dirty working
    tree (tracked changes or untracked, non-ignored files): uncommitted work is not delivered work (ADR 0017)."""
    rows = []
    for repo in meta.get("repos") or []:
        path, branch = repo_path(project_dir, cfg, repo), task_branch(cfg, meta, repo)
        if repo in trunk_repos(cfg) or branch == base_branch(cfg, repo) or not path.exists():
            continue
        require_git(path, repo)
        if git(path, "symbolic-ref", "-q", "--short", "HEAD").stdout.decode().strip() == branch and dirty(path):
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
        tree = _git_out(path, "rev-parse", f"refs/heads/{ref}^{{tree}}")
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


def task_for_branch(project_dir: Path, cfg: dict, repo_dir: Path, branch: str):
    """(meta, repo name) of the open work task whose branch is `branch` in the configured branch repo at `repo_dir`;
    None for an unconfigured or trunk repo, the base branch, or no such task."""
    target = Path(repo_dir).resolve()
    repo = next((r["name"] for r in cfg.get("repos", [])
                 if (Path(project_dir) / r.get("path", r["name"])).resolve() == target), None)
    if repo is None or repo in trunk_repos(cfg) or branch == base_branch(cfg, repo):
        return None
    tasks_root = Path(project_dir) / "tasks"
    metas = all_meta(tasks_root) if tasks_root.is_dir() else {}
    return next(((m, repo) for m in metas.values() if m.get("branch") == branch and repo in (m.get("repos") or [])
                 and m.get("status") not in FINISHED and m.get("type") not in PLANNING_TYPES), None)


def commit_gate(project_dir: Path, repo_dir: Path) -> str | None:
    """None when a commit in `repo_dir` may proceed, else the blocked message. The commit's tree (`git write-tree` of
    the index git hands the hook, also for `commit -a` / `commit <paths>`) needs, for the task of the current branch,
    the newest test and lint record (when configured) green at that tree. Passes: detached HEAD, a merge, rebase,
    cherry-pick or revert in progress, a branch with no open task, a repo with no test or lint command."""
    proc = git(repo_dir, "symbolic-ref", "-q", "--short", "HEAD")
    if proc.returncode != 0:
        return None
    if any(Path(repo_dir, _git_out(repo_dir, "rev-parse", "--git-path", n)).exists() for n in IN_PROGRESS):
        return None
    cfg = load_config(Path(project_dir))
    found = task_for_branch(project_dir, cfg, repo_dir, proc.stdout.decode().strip())
    if found is None:
        return None
    meta, repo = found
    required = [n for n in ("test", "lint") if n in commands(repo_entry(cfg, repo))]
    if not required:
        return None
    tree = _git_out(repo_dir, "write-tree")
    problems = []
    for name in required:
        run = newest_run(meta, repo, name)
        if run and run["ok"] and run["tree"] == tree:
            continue
        problems.append(f"{name}: " + ("no run" if not run else f"red at {run['head_sha'][:7]}" if not run["ok"] else
                                       f"stale (tested tree at {run['head_sha'][:7]} differs: edits since the run, "
                                       "unstaged or untracked files)"))
    if not problems:
        return None
    return (f"angon pre-commit: blocked: task {meta['id']} has no green record for the tree being committed "
            f"({'; '.join(problems)}).\nRun `python3 .claude/angon/bin/tasks.py test {meta['id']} --repo "
            f"{alias(cfg, repo)}`, then commit exactly the tested tree. Only the user may bypass this with --no-verify.")
