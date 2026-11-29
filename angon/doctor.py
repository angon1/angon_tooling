"""`angon.py doctor` (task #0151): read-only diagnosis of a project_dir's instance, one fix line per problem.

It composes the existing checks: the Claude Code version range of the session status, apply-config's validation of
the installed config, init-step's missing-keys check (keys a newer version asks for), the git hooks render
installs, render's outdated-override check and the session status's stale-instance check. Server-side branch protection (L3) is not checked here.
"""
import contextlib
import io
import json
from pathlib import Path

from angon.config.base import CONFIG_REL, DRAFT_REL, LOCAL_DIR, MANIFEST_REL
from angon.config.init_step import missing_keys
from angon.render.commands import validate_config
from angon.render.githooks import missing_git_hooks
from angon.render.overlay import load_packages, outdated_overrides
from angon.status import TESTED_CLAUDE_CODE, stale_reasons, untested_claude_code

RENDER = "python3 angon_tooling/scripts/angon.py render"
INIT = ("run `/angon-init` (or `python3 angon_tooling/scripts/angon.py init-step`), answer the missing keys in "
        f"{DRAFT_REL}, then apply-config, render and restart the Claude Code session")


def quiet(fn, *args):
    """(fn's result, None), or (None, the error message) when fn dies (angon's `die`: SystemExit + stderr)."""
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            return fn(*args), None
    except SystemExit:
        return None, err.getvalue().strip().removeprefix("angon: error: ")


def findings(project_dir):
    """[(problem, fix)] for the instance in project_dir; [] when it is healthy."""
    project_dir = Path(project_dir).resolve()
    out = []
    version = untested_claude_code()
    if version:
        low, high = TESTED_CLAUDE_CODE
        out.append((f"Claude Code {version} is outside the tested range {low}–{high}: hooks may misbehave",
                    f"use a Claude Code {high}.x release, or an angon_tooling release tested with {version}"))
    validated, error = quiet(validate_config, project_dir, project_dir / CONFIG_REL)
    if error:
        out.append((f"{CONFIG_REL} is invalid: {error}",
                    f"fix a copy in {DRAFT_REL}, then `python3 angon_tooling/scripts/angon.py apply-config "
                    f"{DRAFT_REL}` and render"))
    manifest_path = project_dir / MANIFEST_REL
    manifest = json.loads(manifest_path.read_text()) if manifest_path.is_file() else {}
    missing = []
    if validated:
        cfg, _, enabled = validated
        missing = missing_keys(json.loads((project_dir / CONFIG_REL).read_text()), load_packages())
        if missing:
            keys = [m["key"] + (f" ({m['repo']})" if "repo" in m else "") for m in missing]
            out.append((f"the config lacks keys this angon version asks for: {', '.join(keys)}", INIT))
        for path, name in missing_git_hooks(cfg, enabled, project_dir):
            if name is None:
                out.append((f"{path}: core.hooksPath is set, so the angon git hooks are inactive there",
                            f"unset it (`git -C {path} config --unset core.hooksPath`) and render, or add the "
                            f"checks to your hook manager"))
            else:
                out.append((f"{path}: the git {name} hook is not installed", f"run `{RENDER}`"))
        for rel in outdated_overrides(manifest.get("local_overrides") or {}):
            out.append((f"{LOCAL_DIR}/{rel} overrides an upstream file that changed since the last render",
                        f"compare it with angon_tooling/{rel} and merge (or delete the override), then render"))
    if not manifest:
        out.append(("the instance was never rendered", f"run `{RENDER}`"))
    for reason in stale_reasons(str(project_dir), manifest):
        fix = ("answer the missing config keys first (see above), then render and restart the Claude Code session"
               if missing else f"run `{RENDER}`, then restart the Claude Code session")
        out.append((f"the instance is stale: {reason}", fix))
    return out


def cmd_doctor(args):
    """Print the findings; exit code 0 when there are none, 1 otherwise."""
    found = findings(args.project_dir)
    if not found:
        print("angon doctor: no problems found")
        return 0
    print(f"angon doctor: {len(found)} problem(s)")
    for problem, fix in found:
        print(f"- {problem}\n  fix: {fix}")
    return 1
