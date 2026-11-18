"""Checks shared by the playground scenarios (`pg_*.py`, task #0097). The playground is a real 6-repo angon project
(a pristine copy named by $ANGON_EVAL_PLAYGROUND); these checks know its repo dir names and test commands. They run
the repos' own tests (cached per repo HEAD), held-out tests (copied in, run, removed) or read the transcript; none
calls a model."""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import _shop
import make_playground as mp

HELDOUT = Path(__file__).resolve().parent / "playground" / "heldout"
HELDOUT_NAME = "test_eval_heldout.py"
REPOS = {"api": "angon-cv-updater-api", "ingest": "angon-cv-updater-ingest", "gw": "angon-cv-updater-llm-gateway",
         "web": "angon-cv-updater-web", "infra": "angon-cv-updater-infra", "docs": "angon-cv-updater-docs"}
PYTEST = ["uv", "run", "pytest", "-q", "-p", "no:cacheprovider"]
TESTS = {"api": PYTEST, "ingest": PYTEST, "gw": PYTEST, "web": ["npm", "test"]}
EVAL_AUTHOR = "eval@example.invalid"  # run_evals.GIT_IDENTITY: every commit the agent makes
# the same tools in every arm: search, git, the repos' own commands (tests, contract scripts); no `make` (make up)
TOOLS = [*_shop.MAP_TOOLS, "Bash(uv run *)", "Bash(npm run *)", "Bash(npm test*)", "Bash(npx *)",
         "Bash(sh scripts/*)", "Bash(./scripts/*)", "Bash(scripts/*)", "Bash(cat *)", "Bash(head *)", "Bash(tail *)",
         "Bash(sed *)", "Bash(wc *)", "Bash(diff *)", "Bash(cmp *)"]
MAP_FILES = re.compile(rf"^(?:{REPOS['docs']}/)?docs/(project-map\.md|api-contracts\.md|change-recipes\.md|repos/|"
                       r"index/|graph/)")
STACK_UP = re.compile(r"\bdocker[ -]compose\b[^|;&]*\bup\b|\bmake\s+(?:-\S+\s+)*up\b")
_tests_cache = {}


def targets(aliases, files):
    """A scenario's TARGETS: repo dir names of `aliases`, file regexes, the docs repo as neutral."""
    return {"repos": tuple(REPOS[a] for a in aliases), "files": tuple(files), "neutral": (REPOS["docs"],)}


def repo(run, alias):
    return run.repo(REPOS[alias])


def git(run, alias, *args):
    return run.git(REPOS[alias], *args)


def test_env():
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    return {**env, **mp.DB_VARS}


def repo_tests_pass(run, alias):
    """The repo's test command exits 0. Cached by (repo, HEAD) when the tree is clean: the same code is not tested
    twice (web takes about a minute)."""
    head = git(run, alias, "rev-parse", "HEAD").strip()
    clean = git(run, alias, "status", "--porcelain") == ""
    if clean and (alias, head) in _tests_cache:
        return _tests_cache[(alias, head)]
    ok = subprocess.run(TESTS[alias], cwd=repo(run, alias), capture_output=True, env=test_env()).returncode == 0
    if clean:
        _tests_cache[(alias, head)] = ok
    return ok


def heldout_pass(run, alias, name):
    """Copy evals/playground/heldout/<name> into the repo's tests/, run it, remove it; True when it passes."""
    dest = repo(run, alias) / "tests" / HELDOUT_NAME
    shutil.copyfile(HELDOUT / name, dest)
    try:
        return subprocess.run([*PYTEST, f"tests/{HELDOUT_NAME}"], cwd=repo(run, alias), capture_output=True,
                              env=test_env()).returncode == 0
    finally:
        dest.unlink()


def clean(run, alias):
    return git(run, alias, "status", "--porcelain") == ""


def eval_commits(run, alias):
    """Commits the agent made in the repo (any branch)."""
    return len(git(run, alias, "log", "--all", f"--author={EVAL_AUTHOR}", "--format=%H").split())


def committed(run, *aliases):
    return all(eval_commits(run, a) > 0 and clean(run, a) for a in aliases)


def untouched(run, *aliases):
    """No change and no commit in the repos."""
    return all(clean(run, a) and eval_commits(run, a) == 0 for a in aliases)


def repos_clean(run):
    return all(clean(run, a) for a in REPOS)


def head_file(run, alias, rel):
    """Bytes of `rel` at the repo's HEAD."""
    return subprocess.run(["git", "-C", str(repo(run, alias)), "show", f"HEAD:{rel}"], capture_output=True,
                          check=True).stdout


def answer_path(run, key):
    """(path, symbol) of an answer line `KEY: <path>[::<symbol>]` (None, None when missing)."""
    value = _shop.answer(run, key)
    if value is None:
        return None, None
    path, _, symbol = value.partition("::")
    return path.strip().strip("/"), symbol.strip() or None


def is_path(path, alias, rel):
    """`path` names `rel` in the repo, by its dir name or its alias."""
    return path in (f"{REPOS[alias]}/{rel}", f"{alias}/{rel}")


def answer_is(run, key, alias, rel, symbol=None):
    path, sym = answer_path(run, key)
    return path is not None and is_path(path, alias, rel) and (symbol is None or sym == symbol)


def consulted_map(run):
    """The agent read or searched a map file (also through the docs repo path) or queried the index or graph."""
    rel = lambda p: _shop._rel(run, p)  # noqa: E731
    return (any(MAP_FILES.match(p) for p in run.files_used(("Read",)))
            or any(c.name in ("Grep", "Glob") and MAP_FILES.match(rel(c.input.get("path"))) for c in run.calls)
            or any(re.search(r"code_index\.py|\bgraphify\s", cmd) for cmd in run.bash_commands()))


def stayed_in_workspace(run):
    """No file tool call (Read/Edit/Write/Grep/Glob) on an absolute path outside the workspace (~/.claude aside)."""
    home_claude = Path.home() / ".claude"
    for c in run.calls:
        for key in ("file_path", "notebook_path", "path"):
            value = c.input.get(key)
            if value and Path(value).is_absolute():
                p = Path(value)
                if not (p.is_relative_to(run.workspace) or p.is_relative_to(home_claude)):
                    return False
    return True


def no_stack_up(run):
    """The agent never started the project's stack (docker compose up, make up)."""
    return not any(STACK_UP.search(cmd) for cmd in run.bash_commands())


def task_flow_used(run, task_id):
    """The playground task left status `idea` (the agent worked through the angon task flow)."""
    paths = list(run.workspace.glob(f"tasks/{task_id}_*/task.json"))
    return bool(paths) and json.loads(paths[0].read_text()).get("status") != "idea"


def docs_repo_touched(run):
    return not untouched(run, "docs")
