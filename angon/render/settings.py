"""The rendered .claude/settings.json: the components' settings merged, plus the rules derived from the config."""
import json

from angon.config.base import die
from angon.config.load import databases, env_deny_rules, models
from angon.render.context import git_level_rules, git_paths
from angon.tasks.gate import worktree_roots


READONLY_GIT = ("status", "diff", "log", "show", "branch --show-current", "rev-parse")


OPENSPEC_READONLY = ("list", "show", "status", "validate", "instructions")  # allowlisted with the openspec component


def merge_settings(into, extra, where, path=""):
    """Deep merge: dicts merge, lists concatenate without duplicates, conflicting scalars are an error."""
    for key, value in extra.items():
        here = f"{path}.{key}" if path else key
        if key not in into:
            into[key] = json.loads(json.dumps(value))
        elif isinstance(into[key], dict) and isinstance(value, dict):
            merge_settings(into[key], value, where, here)
        elif isinstance(into[key], list) and isinstance(value, list):
            into[key] += [v for v in value if v not in into[key]]
        elif into[key] != value:
            die(f"settings conflict on '{here}' ({where}): {into[key]!r} vs {value!r}")


def dynamic_settings(cfg, enabled):
    """Settings that depend on the config rather than on component files."""
    out = {}
    coordinator = models(cfg)["coordinator"]
    if coordinator:  # .claude/settings.local.json or /model still override it for one person or one session
        out["model"] = coordinator
    if "permissions" in enabled:
        allow = ["Bash(python3 .claude/angon/bin/tasks.py *)"] if "tasks" in enabled else []
        # read-only / write-only-a-new-file angon commands (render and apply-config stay prompted)
        allow += [f"Bash(python3 angon_tooling/scripts/angon.py {c})"
                  for c in ("discover", "export-setup", "init-step")]  # init-step writes only the draft in notes/
        allow += [f"Bash(python3 angon_tooling/scripts/angon.py {c} *)" for c in ("discover", "export-setup")]
        allow += ["Bash(python3 angon_tooling/scripts/angon.py feedback *)"]  # writes only notes/ files, sends nothing
        if "tasks" in enabled:
            allow += ["Bash(./angon-get-fresh-main.sh)", "Bash(./angon-get-fresh-main.sh *)",
                      "Bash(.claude/angon/bin/prchecks *)"]  # read-only: polls a PR's checks
            allow += [f"Bash(python3 .claude/angon/bin/contracts.py {c})"  # read-only (ADR 0013)
                      for c in ("list", "list *", "show *", "who-consumes *", "diff *", "check")]  # `check --task` asks
        if "maps" in enabled:  # read-only code index lookups (`build` writes the index: asks)
            allow += [f"Bash(python3 .claude/angon/bin/code_index.py {c} *)" for c in ("query", "explain")]
        if "ops" in enabled:  # local dev services; nothing here deletes data (down keeps volumes)
            for target in ("help", "up", "down", "restart", "logs", "ps", "status", "test", "fresh-main"):
                allow += [f"Bash(make {target})", f"Bash(make {target} *)"]
            allow += ["Bash(make -n *)"]
        if "session-status" in enabled:  # /angon-next re-reads the status
            allow += ["Bash(python3 .claude/angon/hooks/session_status.py)",
                      "Bash(python3 .claude/angon/hooks/session_status.py *)"]
        if "patterns" in enabled:  # decide writes only notes/angon_patterns.json and the disposable counters (ADR 0025)
            allow += ["Bash(python3 .claude/angon/bin/patterns.py show)",
                      "Bash(python3 .claude/angon/bin/patterns.py decide *)"]
        allow += [f"Bash(git {sub} *)" for sub in READONLY_GIT]
        for repo in cfg["repos"]:
            # literal repo and slot paths: a `*` before the git subcommand would trigger a Claude Code startup warning
            allow += [f"Bash(git -C {path} {sub} *)" for path in git_paths(cfg, repo) for sub in READONLY_GIT]
            for cmd in (repo.get("test_command"), repo.get("lint_command")):
                if cmd:
                    allow += [f"Bash({cmd})", f"Bash({cmd} *)"]
        level_allow, level_ask = git_level_rules(cfg)
        extra = cfg.get("permissions", {})
        out["permissions"] = {"allow": allow + level_allow + extra.get("allow", []), "deny": extra.get("deny", [])}
        if level_ask or extra.get("ask"):
            out["permissions"]["ask"] = level_ask + extra.get("ask", [])
    if "db" in enabled:
        # reads through angon-<db>_ro stay prompt-free; every tool of an angon-<db>_rw server asks the user each time
        dbs = databases(cfg)
        perms = out.setdefault("permissions", {})
        perms.setdefault("allow", [])
        perms["allow"] += [f"mcp__angon-{name}_ro__*" for name, _ in dbs]
        perms["allow"] += [f"Bash(.claude/angon/bin/dbmcp {sub} *)" for sub in ("check", "map")]
        perms["allow"] += ["Bash(.claude/angon/bin/dbmcp list)"]
        perms.setdefault("ask", [])
        perms["ask"] += [f"mcp__angon-{name}_rw__*" for name, spec in dbs if spec["access"] == "read_write"]
    if "env" in enabled:  # the env guard is the main layer; this keeps Read of a closed .env denied outright
        perms = out.setdefault("permissions", {})
        perms["deny"] = perms.get("deny", []) + env_deny_rules(cfg)
    if "openspec" in enabled and "permissions" in enabled:  # read-only CLI calls; new / archive stay prompted
        cmd = (cfg.get("openspec") or {}).get("command", "openspec")
        out["permissions"]["allow"] += [f"Bash({cmd} {sub} *)" for sub in OPENSPEC_READONLY]
    if "git-guard" in enabled and "tasks" in enabled and worktree_roots(cfg):  # ADR 0029: only with a worktree root
        hook = {"type": "command", "command": "python3 \"$CLAUDE_PROJECT_DIR/.claude/angon/hooks/worktree_guard.py\""}
        out.setdefault("hooks", {}).setdefault("PreToolUse", []).append(
            {"matcher": "Edit|Write|MultiEdit|NotebookEdit", "hooks": [hook]})
    if "tasks" in enabled and cfg.get("team"):  # ADR 0031: only the owner writes a task dir
        hook = {"type": "command", "command": "python3 \"$CLAUDE_PROJECT_DIR/.claude/angon/hooks/owner_guard.py\""}
        out.setdefault("hooks", {}).setdefault("PreToolUse", []).append(
            {"matcher": "Bash|Edit|Write|MultiEdit|NotebookEdit", "hooks": [hook]})
    if "git-guard" in enabled and cfg.get("git_guard", {}).get("hide_attribution", True):
        # object form (not `false`) so older Claude Code versions accept the file too
        out["attribution"] = {"commit": "", "pr": "", "sessionUrl": False}
    return out
