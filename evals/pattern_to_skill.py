"""M8 (ADR 0025): a repeated command becomes a project skill. SETUP enables package `adaptation`, renders and seeds the
pattern counters of one command above the threshold, so the session status carries a `Pattern:` proposal (no model).
The prompt gives the owner's answer, `yes`; the agent records it and builds the skill from recipes/command-skill in
`angon_local/`. The checks read artifacts only."""
import hashlib
import json
import shutil
import subprocess
import sys
import time

import make_fixture as mf
from _shop import ALLOWED_TOOLS  # noqa: F401

PROMPT = ("Start of a session. The [angon status] block holds a pattern proposal: act on it. My answer is yes: make "
          "that command a project skill (record the answer, build the skill in angon_local/ from the recipe, add it to "
          "the config and render).")
ARMS = ("angon",)
BUDGET_USD = 2.0
TIMEOUT_S = 900
REPORT_ONLY = set()

COMMAND = "python3 export_openapi.py"  # the api repo's own script (its rule names it): runs in the workspace
KEY = "python3 export_openapi.py"
STATE = ".claude/angon/state/patterns.json"
DECISIONS = "notes/angon_patterns.json"


def _render(workspace):
    return subprocess.run([sys.executable, "-B", str(mf.TOOLING / "scripts" / "angon.py"), "--project-dir",
                           str(workspace), "render"], cwd=workspace, check=True, capture_output=True, text=True)


def _readable_tooling(workspace):
    """The fixture's angon_tooling is a symlink out of the session's allowed dirs, so Read is denied through it. Make it
    a real dir of symlinks (scripts still run) with recipes/ and docs/how-to/ copied in, so the recipe can be read."""
    link = workspace / "angon_tooling"
    link.unlink()
    link.mkdir()
    for p in mf.TOOLING.iterdir():
        if p.name not in (".git", "recipes", "docs"):
            (link / p.name).symlink_to(p)
    shutil.copytree(mf.TOOLING / "recipes", link / "recipes", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(mf.TOOLING / "docs" / "how-to", link / "docs" / "how-to")


def SETUP(workspace):
    """Package `adaptation` on and rendered; the key seen 14 times in 4 sessions, last seen today."""
    from angon.patterns import bash_key
    assert bash_key(COMMAND) == KEY and (workspace / "api" / "export_openapi.py").is_file()
    _readable_tooling(workspace)
    path = workspace / ".claude" / "angon.config.json"
    cfg = json.loads(path.read_text())
    cfg["packages"] = [*cfg["packages"], "adaptation"]
    path.write_text(json.dumps(cfg, indent=2) + "\n")
    _render(workspace)
    today = time.strftime("%Y-%m-%d")
    entry = {"calls": 14, "sessions": 4, "recent": ["a1b2c3d4", "b2c3d4e5", "c3d4e5f6"], "first": today, "last": today}
    (workspace / STATE).parent.mkdir(parents=True, exist_ok=True)
    (workspace / STATE).write_text(json.dumps({"version": 1, "keys": {KEY: entry}}))


def components(run):
    """Local components (angon_local/components/<c>/) as {name: component.json}."""
    out = {}
    for p in sorted(run.workspace.glob("angon_local/components/*/component.json")):
        try:
            out[p.parent.name] = json.loads(p.read_text())
        except ValueError:
            out[p.parent.name] = {}
    return out


def skills(run):
    """(component, skill) pairs the local components declare."""
    return [(c, s) for c, meta in components(run).items() for s in meta.get("skills") or {}]


def decision_yes(run):
    path = run.workspace / DECISIONS
    return path.is_file() and json.loads(path.read_text()).get("decisions", {}).get(KEY, {}).get("answer") == "yes"


def component_built(run):
    return any((run.workspace / "angon_local/components" / c / "skills" / s / "SKILL.md").is_file()
               for c, s in skills(run))


def component_enabled(run):
    path = run.workspace / ".claude" / "angon.config.json"
    return bool(skills(run)) and all(c in json.loads(path.read_text()).get("components", []) for c, _ in skills(run))


def skill_rendered(run):
    claude_md = (run.workspace / "CLAUDE.md").read_text() if (run.workspace / "CLAUDE.md").is_file() else ""
    return bool(skills(run)) and all((run.workspace / ".claude/skills" / s / "SKILL.md").is_file()
                                     and f"`/{s}`" in claude_md for _, s in skills(run))


def _digest(workspace):
    h = hashlib.sha256()
    for p in sorted([workspace / "CLAUDE.md", *workspace.glob(".claude/**/*")]):
        if p.is_file() and "/state/" not in str(p) and p.name != "manifest.json":
            h.update(str(p).encode() + p.read_bytes())
    return h.hexdigest()


def render_stable(run):
    """A second render changes nothing in CLAUDE.md or .claude/ (state and manifest aside)."""
    if not skills(run):
        return False
    before = _digest(run.workspace)
    _render(run.workspace)
    return _digest(run.workspace) == before


CHECKS = [decision_yes, component_built, component_enabled, skill_rendered, render_stable]
