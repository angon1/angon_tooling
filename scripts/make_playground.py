#!/usr/bin/env python3
"""Build one map-eval workspace from a pristine copy of a real angon project (the "playground") into an empty dir.

    python3 scripts/make_playground.py <target> --arm ARM --pristine DIR [--no-deps] [--graphify EXE]

The pristine copy is a project_dir whose repos are plain local clones (no remote) plus its tasks/ (see
evals/README.md, "Playground"). Steps: copy it (symlinks kept), point `angon_tooling` at this checkout, set the eval
`contracts` (evals/playground/contracts.json) and every repo's git level to `commit` in the config, render; then the
arm's map form: `angon-mapped` keeps the project's maps; `angon`, `angon-indexed` and `angon-graphify` delete them,
render again (never-mapped seeds); what render changed in the docs repo is committed in every arm; `angon-indexed` adds the code index and a short
narrative, `angon-graphify` a graphify graph (both untracked via the docs repo's .git/info/exclude) and their rules in
CLAUDE.local.md. Then the api repo gets an env file pointing at the eval database (`DB_VARS`) and, unless --no-deps,
the repos' dependencies are installed. Every repo must end clean. No model usage.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import make_graphify_overlay as mgo
import make_indexed_overlay as mio

TOOLING = Path(__file__).resolve().parent.parent
PLAYGROUND = TOOLING / "evals" / "playground"
ARMS = ("angon-mapped", "angon", "angon-indexed", "angon-graphify")
MAPS = ("docs/project-map.md", "docs/api-contracts.md", "docs/change-recipes.md")  # + docs/repos/*.md
UNTRACKED = ("/docs/index/", "/docs/graph/")  # docs repo: index and graph are build output, never committed
DB_REPO = "api"
DB_URL = "postgresql+psycopg://eval:eval@127.0.0.1:55432/cv_eval"
DB_VARS = {"DATABASE_URL": DB_URL, "TEST_DATABASE_URL": DB_URL + "_test"}
DEPS = {"api": ["uv", "sync", "--frozen"], "ingest": ["uv", "sync", "--frozen"], "gw": ["uv", "sync", "--frozen"],
        "web": ["npm", "ci", "--prefer-offline", "--no-audit", "--no-fund"]}
GIT_ID = ["-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid", "-c", "commit.gpgsign=false",
          "-c", "core.hooksPath=/dev/null"]
ENV_FILE = ".env"  # the api reads its settings from here (gitignored in the playground repos)


def _run(args, cwd, env=None):
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True,
                          env={**os.environ, **(env or {})}).stdout


def repos(project_dir):
    """{alias: repo path} from the project's config (alias falls back to the name)."""
    cfg = json.loads((Path(project_dir) / ".claude" / "angon.config.json").read_text())
    return {r.get("alias") or r["name"]: Path(project_dir) / r["path"] for r in cfg["repos"]}


def docs_repo(project_dir):
    """Root of the git repo that holds the project's docs/ (it is a link into the docs repo)."""
    return Path(_run(["git", "rev-parse", "--show-toplevel"], Path(project_dir) / "docs").strip())


def configure(project_dir):
    """Set the eval contracts and git level `commit` for every repo in the project's config."""
    path = Path(project_dir) / ".claude" / "angon.config.json"
    cfg = json.loads(path.read_text())
    cfg["contracts"] = json.loads((PLAYGROUND / "contracts.json").read_text())
    for repo in cfg["repos"]:
        repo["git"] = "commit"
    path.write_text(json.dumps(cfg, indent=2) + "\n")


def render(project_dir):
    _run([sys.executable, str(TOOLING / "scripts" / "angon.py"), "--project-dir", str(project_dir), "render"],
         project_dir)


def commit_all(repo, message):
    """Commit every change of `repo` (fixture identity, hooks off); nothing to commit is fine."""
    _run(["git", "add", "-A"], repo)
    if _run(["git", "status", "--porcelain"], repo):
        _run(["git", *GIT_ID, "commit", "-q", "-m", message], repo)


def remove_maps(project_dir):
    """Delete the project's maps (MAPS and docs/repos/*.md) and render again (never-mapped seeds)."""
    project_dir = Path(project_dir)
    for rel in MAPS:
        (project_dir / rel).unlink(missing_ok=True)
    for path in (project_dir / "docs" / "repos").glob("*.md"):
        path.unlink()
    render(project_dir)


def exclude_build_output(project_dir):
    """List UNTRACKED in the docs repo's .git/info/exclude."""
    exclude = docs_repo(project_dir) / ".git" / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    with exclude.open("a") as f:
        f.write("".join(f"{p}\n" for p in UNTRACKED))


def append_rules(project_dir, name):
    """Append evals/playground/<name> to the project's CLAUDE.local.md."""
    local = Path(project_dir) / "CLAUDE.local.md"
    text = local.read_text() if local.exists() else ""
    local.write_text(text + (PLAYGROUND / name).read_text())


def add_index(project_dir, pristine, name):
    """angon-indexed: code index + narrative (from the pristine project map) + rules."""
    project_dir = Path(project_dir)
    _run([sys.executable, str(project_dir / ".claude/angon/bin/code_index.py"), "--project-dir", str(project_dir),
          "build"], project_dir)
    (project_dir / "docs/index/narrative.md").write_text(
        mio.narrative(Path(pristine) / "docs" / "project-map.md", name))
    append_rules(project_dir, "indexed.md")


def add_graph(project_dir, graphify):
    """angon-graphify: graphify AST graph of every repo (tagged by alias), merged into docs/graph/merged.json."""
    project_dir = Path(project_dir)
    work = project_dir / ".eval-graph"
    env = mgo.graphify_env()

    def g(*args):
        subprocess.run([str(graphify), *args], check=True, capture_output=True, text=True, env=env, cwd=work)
    work.mkdir()
    graphs = []
    for alias, path in repos(project_dir).items():
        g("extract", str(path), "--code-only", "--out", str(work / alias))
        graphs.append(str(work / alias / "graphify-out" / "graph.json"))
    out = project_dir / "docs" / "graph" / "merged.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    g("merge-graphs", *graphs, "--out", str(out))
    shutil.rmtree(work)
    append_rules(project_dir, "graphify.md")


def write_db_env(repo):
    """The repo's env file: its example file with DB_VARS set (replaced, or appended when missing)."""
    repo = Path(repo)
    example = repo / (ENV_FILE + ".example")
    lines = example.read_text().splitlines() if example.exists() else []
    seen = set()
    for i, line in enumerate(lines):
        name = line.split("=", 1)[0].strip()
        if "=" in line and name in DB_VARS:
            lines[i] = f"{name}={DB_VARS[name]}"
            seen.add(name)
    lines += [f"{k}={v}" for k, v in DB_VARS.items() if k not in seen]
    (repo / ENV_FILE).write_text("\n".join(lines) + "\n")


def install_deps(project_dir):
    """DEPS in every repo that has one (uv sync / npm ci)."""
    for alias, path in repos(project_dir).items():
        if alias in DEPS:
            _run(DEPS[alias], path)


def dirty_repos(project_dir):
    """Aliases of the repos whose `git status --porcelain` is not empty."""
    return [a for a, p in repos(project_dir).items() if _run(["git", "status", "--porcelain"], p)]


def make_playground(target, arm, pristine, deps=True, graphify=None):
    """Build the arm's workspace in `target` (absent or empty) from `pristine`; returns {"project_dir", "repos"}.

    `graphify` is the graphify executable (required for angon-graphify). Raises ValueError for an unknown arm or a
    missing graphify, FileExistsError for a non-empty target, RuntimeError when a repo is dirty at the end.
    """
    if arm not in ARMS:
        raise ValueError(f"arm {arm!r} is not a playground arm (known: {', '.join(ARMS)})")
    if arm == "angon-graphify" and graphify is None:
        raise ValueError("arm angon-graphify needs the graphify executable")
    target, pristine = Path(target).resolve(), Path(pristine).resolve()
    if target.exists() and any(target.iterdir()):
        raise FileExistsError(f"{target} is not empty")
    if target.exists():
        target.rmdir()
    shutil.copytree(pristine, target, symlinks=True)
    link = target / "angon_tooling"
    if link.is_symlink() or link.exists():
        link.unlink()
    link.symlink_to(TOOLING)
    configure(target)
    render(target)
    name = json.loads((target / ".claude" / "angon.config.json").read_text())["project_name"]
    if arm != "angon-mapped":
        remove_maps(target)
    commit_all(docs_repo(target), f"eval: arm {arm}")  # render rewrites the status page; (b)-(d): maps removed
    if arm in ("angon-indexed", "angon-graphify"):
        exclude_build_output(target)
    if arm == "angon-indexed":
        add_index(target, pristine, name)
    if arm == "angon-graphify":
        add_graph(target, graphify)
    all_repos = repos(target)
    if DB_REPO in all_repos:
        write_db_env(all_repos[DB_REPO])
    if deps:
        install_deps(target)
    dirty = dirty_repos(target)
    if dirty:
        raise RuntimeError(f"repos not clean after the build: {', '.join(dirty)}")
    return {"project_dir": target, "repos": all_repos}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("target")
    ap.add_argument("--arm", required=True, choices=ARMS)
    ap.add_argument("--pristine", required=True, help="the pristine playground copy")
    ap.add_argument("--no-deps", action="store_true", help="skip uv sync / npm ci")
    ap.add_argument("--graphify", help="graphify executable (arm angon-graphify)")
    args = ap.parse_args(argv)
    try:
        out = make_playground(args.target, args.arm, args.pristine, deps=not args.no_deps, graphify=args.graphify)
    except (FileExistsError, ValueError, RuntimeError) as e:
        print(f"make_playground: {e}", file=sys.stderr)
        return 1
    print(f"playground {args.arm} ready in {out['project_dir']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
