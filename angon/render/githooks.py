"""The git hooks render installs into the repos (pre-push, commit-msg, pre-commit) and the commit subject pattern they check."""
import os
import re
import shlex
import subprocess
from pathlib import Path

from angon.components import CODE_DIRS
from angon.config.base import COMMIT_TYPE_RE, DEFAULT_COMMIT_FORMAT
from angon.render.overlay import component_file
from angon.tasks.store import base_branch, task_types


GIT_HOOKS = ("pre-push", "commit-msg", "pre-commit")  # git-guard's githooks/<name>: installed into .git/hooks of every repo with task branches
GIT_HOOK_ORIG = ".angon-orig"  # a project's own hook, kept and chained by ours


def git_hook_marker(name):
    return f"# angon-{name}:"


# commit_format placeholder -> its POSIX ERE; {task_id} keeps the loose id shape the hook always checked
SUBJECT_PLACEHOLDERS = {"ticket": "[0-9]+", "task_id": "[0-9]+(-[0-9]+)?", "type": COMMIT_TYPE_RE}


def commit_pattern(fmt):
    """The subject regex (POSIX ERE) of a commit_format: its text up to `{short description}`, literals escaped,
    placeholders from SUBJECT_PLACEHOLDERS; "" for a format with another placeholder or no prefix (the commit-msg
    hook then checks nothing)."""
    parts = re.split(r"\{([^}]*)\}", fmt.split("{short description}")[0])
    if parts == [""] or any(name not in SUBJECT_PLACEHOLDERS for name in parts[1::2]):
        return ""
    return "^" + "".join(SUBJECT_PLACEHOLDERS[p] if i % 2 else re.sub(r"([.\[\]()*+?{}|^$\\])", r"\\\1", p)
                         for i, p in enumerate(parts))


def wanted_git_hooks(cfg, enabled):
    """The git hooks a branch repo gets: pre-push and commit-msg, plus the pre-commit commit gate (ADR 0019) with the
    tasks component unless `git_guard.commit_gate` is false."""
    gate = "tasks" in enabled and cfg.get("git_guard", {}).get("commit_gate", True)
    return tuple(n for n in GIT_HOOKS if n != "pre-commit" or gate)


def task_branch_pattern(cfg):
    """The POSIX ERE of a task branch, `{type}/{NNNN}-...` with the configured task types (store.derive_branch)."""
    return f"^({'|'.join(task_types(cfg))})/[0-9]+-"


def git_hook_text(name, cfg, project_dir, base):
    """The hook file for this config: components/git-guard/githooks/<name> with @BASE_REF@ (refs/heads/<base>, the
    base branch of the repo it goes into), and the shell-quoted @SUBJECT_RE@, @COMMIT_FORMAT@, @TASK_BRANCH_RE@ and
    @TASKS_PY@ (the instance's tasks.py, absolute) filled in."""
    fmt = cfg.get("conventions", {}).get("commit_format", DEFAULT_COMMIT_FORMAT)
    return (component_file("git-guard", f"githooks/{name}").read_text()
            .replace("@BASE_REF@", f"refs/heads/{base}")
            .replace("@SUBJECT_RE@", shlex.quote(commit_pattern(fmt)))
            .replace("@COMMIT_FORMAT@", shlex.quote(fmt))
            .replace("@TASK_BRANCH_RE@", shlex.quote(task_branch_pattern(cfg)))
            .replace("@TASKS_PY@", shlex.quote(str(Path(project_dir).resolve() / CODE_DIRS["bin"] / "tasks.py"))))


def hooks_dir(repo_dir):
    """(the repo's own hooks dir, core.hooksPath value or ""), or (None, "") if repo_dir is not a repo's top level."""
    proc = subprocess.run(["git", "-C", str(repo_dir), "rev-parse", "--show-toplevel", "--git-common-dir"],
                          capture_output=True, text=True)
    lines = proc.stdout.splitlines()
    if proc.returncode != 0 or len(lines) != 2 or Path(lines[0]).resolve() != Path(repo_dir).resolve():
        return None, ""
    hooks_path = subprocess.run(["git", "-C", str(repo_dir), "config", "--get", "core.hooksPath"],
                                capture_output=True, text=True).stdout.strip()
    return (Path(repo_dir) / lines[1]).resolve() / "hooks", hooks_path


def install_git_hook(hooks, name, text, dry_run):
    """Write our hook, chaining a foreign one. Returns ("changed" | "chained" | None, warning or None)."""
    target, orig = hooks / name, hooks / (name + GIT_HOOK_ORIG)
    action = "changed"
    if target.exists():
        current = target.read_text(errors="replace")
        if git_hook_marker(name) not in current:
            if orig.exists():
                return None, f"{orig.name} already exists next to a foreign {name} hook: not installed; resolve by hand"
            action = "chained"
        elif current == text and os.access(target, os.X_OK):
            return None, None
    if not dry_run:
        hooks.mkdir(parents=True, exist_ok=True)
        if action == "chained":
            target.rename(orig)
        target.write_text(text)
        target.chmod(0o755)
    return action, None


def uninstall_git_hook(hooks, name, dry_run):
    """Remove our hook (by its marker) and restore a chained original. Returns "removed" | "restored" | None."""
    target, orig = hooks / name, hooks / (name + GIT_HOOK_ORIG)
    if not target.exists() or git_hook_marker(name) not in target.read_text(errors="replace"):
        return None
    restored = orig.exists()
    if not dry_run:
        target.unlink()
        if restored:
            orig.rename(target)
    return "restored" if restored else "removed"


def root_base(cfg, path):
    """The base branch of a git root from branch_repo_paths: that of its repos (config load keeps it one per root)."""
    repo = next(r for r in cfg["repos"] if (r.get("git_root") or r.get("path", r["name"])) == path)
    return base_branch(cfg, repo["name"])


def branch_repo_paths(cfg, enabled):
    """The repo paths that get the git hooks: the git root of every repo with task branches (monorepo parts share
    their root's hooks, once, ADR 0026), when git-guard is enabled."""
    if "git-guard" not in enabled:
        return []
    return list(dict.fromkeys(r.get("git_root") or r.get("path", r["name"]) for r in cfg["repos"]
                              if r.get("workflow") != "trunk"))


def missing_git_hooks(cfg, enabled, project_dir):
    """[(repo path, hook name or None)] of the wanted git hooks that are not active: absent, not ours (no marker) or
    not executable; None when core.hooksPath is set (git ignores the repo's hooks dir). A dir that is not a repo's
    top level is skipped (session status reports it)."""
    out = []
    names = wanted_git_hooks(cfg, enabled)
    for path in branch_repo_paths(cfg, enabled):
        hooks, hooks_path = hooks_dir(Path(project_dir) / path)
        if hooks is None:
            continue
        if hooks_path:
            out.append((path, None))
            continue
        for name in names:
            target = hooks / name
            if not (target.is_file() and git_hook_marker(name) in target.read_text(errors="replace")
                    and os.access(target, os.X_OK)):
                out.append((path, name))
    return out


def git_hooks(cfg, enabled, project_dir, previous, dry_run):
    """Install the git hooks in every configured repo that takes task branches (git-guard enabled), and remove them
    where they are no longer wanted: a trunk repo, a repo that left the config (`previous`, from the manifest), or
    git-guard disabled; in a branch repo the pre-commit hook also when wanted_git_hooks drops it. A missing or
    not-cloned repo dir is skipped quietly.
    Returns (repo paths that hold our hooks, action lines, warnings)."""
    wanted = branch_repo_paths(cfg, enabled)
    unwanted = (set(previous) | {r.get("path", r["name"]) for r in cfg["repos"]}) - set(wanted)
    names = wanted_git_hooks(cfg, enabled)
    installed, actions, warnings = [], [], []
    for path in wanted:
        hooks, hooks_path = hooks_dir(project_dir / path)
        if hooks is None:
            continue
        if hooks_path:
            warnings.append(f"{path}: core.hooksPath is set ({hooks_path}), so the angon git hooks "
                            f"({', '.join(names)}) are not installed: base-branch pushes there are guarded by the "
                            f"Bash guard only and commit subjects are not checked. Add the checks to your hook "
                            f"manager yourself.")
            if any(git_hook_marker(n) in ((hooks / n).read_text(errors="replace") if (hooks / n).exists() else "")
                   for n in GIT_HOOKS):
                installed.append(path)  # inert while core.hooksPath is set; still ours to remove later
            continue
        rel = os.path.relpath(hooks, project_dir)
        for name in GIT_HOOKS:
            if name not in names:
                done = uninstall_git_hook(hooks, name, dry_run)
                if done:
                    note = "; original restored" if done == "restored" else ""
                    actions.append(f"- {rel}/{name} (git {name} hook{note})")
                continue
            text = git_hook_text(name, cfg, project_dir, root_base(cfg, path))
            action, warning = install_git_hook(hooks, name, text, dry_run)
            if warning:
                warnings.append(f"{path}: {os.path.relpath(hooks, project_dir / path)}/{warning}")
                continue
            installed.append(path)
            if action:
                note = f"; chained: {name}{GIT_HOOK_ORIG}" if action == "chained" else ""
                actions.append(f"+ {rel}/{name} (git {name} hook{note})")
    for path in sorted(unwanted):
        hooks, _ = hooks_dir(project_dir / path)
        if hooks is None:
            continue
        for name in GIT_HOOKS:
            done = uninstall_git_hook(hooks, name, dry_run)
            if done:
                note = "; original restored" if done == "restored" else ""
                actions.append(f"- {os.path.relpath(hooks, project_dir)}/{name} (git {name} hook{note})")
    return sorted(set(installed)), actions, warnings


def inside_project(rel):
    """True for a manifest entry that stays inside project_dir. Lexical on purpose: entries under a layout symlink
    (docs -> hub repo) are ours even though they resolve elsewhere."""
    p = Path(rel)
    return bool(p.parts) and not p.is_absolute() and ".." not in p.parts
