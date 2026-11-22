#!/usr/bin/env python3
"""angon_tooling CLI — renders the Claude Code instance for a project_dir.

Subcommands:
  bootstrap   install only the init-phase skills (angon-init/start/adopt) into <project_dir>/.claude
  discover    print JSON describing repos, description files and the suggested init mode (used by angon-init)
  apply-config <draft.json>  validate a config draft (e.g. notes/angon.config.draft.json) and install it as
              .claude/angon.config.json — agents write the draft, so no .claude/ write prompt is needed
  render      (re)generate the instance from <project_dir>/.claude/angon.config.json
  export-setup  write setup_<project>.sh: a shareable script that recreates this project_dir elsewhere
              (clones angon_tooling + all repos, installs the config and angon_local/, install.sh)
  --version   print the tooling version (the VERSION file)

Stdlib only. The instance is fully owned by this script: every generated file is recorded in
.claude/angon/manifest.json, and files that are no longer produced (e.g. a disabled module) are removed.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(os.path.abspath(__file__)).parents[1]))  # `angon` is the library, not this file
from angon.components import ComponentError, load_merged
from angon.config.base import (COMMIT_PATTERNS, COMPONENTS_DIR, CONFIG_REL, DEFAULT_COMMIT_FORMAT, ENV_EXAMPLES,
    GENERATED_NOTE, LAYOUT, LOCAL_DIR, MANIFEST_REL, TOOLING_ROOT, WORK_DIRS, default_project_dir, die,
    tooling_state, tooling_version)
from angon.config.load import (DB_COMPONENT_ENVS, ENV_NAME_RE, GIT_LEVELS, databases, env_access_list,
    env_deny_rules, git_level, layout, load_config, models, repo_alias, system_env)


PROFILES_DIR = TOOLING_ROOT / "profiles"
LOCAL_ROOT = None          # set by use_local_overlay(); None = no overlay

LIB_SRC = "angon"  # the library package in the tooling root: copied whole, not a component entry, no angon_local overlay
LIB_DEST = Path(".claude/angon/lib")
RENDERED_ENTRIES = ("skills", "agents", "rules")
RENDERED_SUFFIXES = {".md"}
READONLY_GIT = ("status", "diff", "log", "show", "branch --show-current", "rev-parse")
REPO_PLACEHOLDER = "__repo__"  # in a component file path: rendered once per repo, named by the repo alias
STACK_MARKERS = {
    "pyproject.toml": "python", "requirements.txt": "python", "setup.py": "python",
    "package.json": "node", "tsconfig.json": "typescript", "vite.config.ts": "vite", "vite.config.js": "vite",
    "Dockerfile": "docker", "docker-compose.yml": "docker-compose", "compose.yaml": "docker-compose",
    "go.mod": "go", "Cargo.toml": "rust", "pom.xml": "java", "build.gradle": "java",
    "alembic.ini": "alembic", ".github/workflows": "github-actions",
    "uv.lock": "uv", "poetry.lock": "poetry", "Pipfile": "pipenv",
}
NON_REPO_DIRS = {"tasks", "notes", "docs", ".claude", "infra", "envs", LOCAL_DIR}
# needed before the first render, so bootstrap installs them (all live in components/core/skills/)
INIT_SKILLS = ("angon-init", "angon-start", "angon-adopt")
DESCRIPTION_HINTS = ("description", "blueprint", "brief", "spec", "readme")
OPENSPEC_READONLY = ("list", "show", "status", "validate", "instructions")  # allowlisted with the openspec module
DB_MARKERS = ("alembic.ini", "migrations", "alembic", "prisma/schema.prisma", "db/migrate", "flyway.conf")


def db_mcp_servers_yaml(dbs):
    """mcpServers entries for the db specialist: angon-<db>_ro always, angon-<db>_rw for a local read_write database."""
    lines = []
    for name, spec in dbs:
        modes = [("ro", "")] + ([("rw", " --rw")] if spec["access"] == "read_write" else [])
        for suffix, flag in modes:
            cmd = f'exec "${{CLAUDE_PROJECT_DIR:-.}}/.claude/angon/bin/dbmcp" serve {name}{flag}'
            # JSON flow style is valid YAML and needs no YAML escaping rules
            lines += [f"  - angon-{name}_{suffix}:", "      type: stdio", "      command: sh",
                      f"      args: {json.dumps(['-c', cmd])}"]
    return "\n".join(lines)


def use_local_overlay(project_dir):
    """Activate project_dir/angon_local/ (same layout as angon_tooling: components/<name>/..., profiles/*.md).
    A local file replaces the upstream file at the same path; new files and whole new components are added."""
    global LOCAL_ROOT
    root = Path(project_dir) / LOCAL_DIR
    LOCAL_ROOT = root if root.is_dir() else None
    if LOCAL_ROOT and (root / "modules").is_dir():
        die(f"{LOCAL_DIR}/modules/ is the old layout (angon_tooling 0.6.0 and earlier): move it to {LOCAL_DIR}/components/ "
            f"and rename each module.json to component.json (CHANGELOG \"Migration from 0.6.0\"), then re-render")
    for old in sorted(root.glob("components/*/module.json")) if LOCAL_ROOT else []:
        die(f"{old.relative_to(project_dir)}: rename it to component.json (CHANGELOG \"Migration from 0.6.0\")")


def component_dirs(name):
    """[upstream dir, local dir] that exist for a component, lowest priority first."""
    dirs = [COMPONENTS_DIR / name]
    if LOCAL_ROOT:
        dirs.append(LOCAL_ROOT / "components" / name)
    return [d for d in dirs if d.is_dir()]


def component_file(name, rel):
    """The effective file for a component path (local wins), or None."""
    for d in reversed(component_dirs(name)):
        if (d / rel).is_file():
            return d / rel
    return None


def component_meta(name):
    """The effective component.json of a component, parsed."""
    return json.loads(component_file(name, "component.json").read_text())


def component_tree(name, entry):
    """{relative path under <entry>/: effective file} merged over upstream and local."""
    files = {}
    for d in component_dirs(name):
        root = d / entry
        if root.is_dir():
            for src in root.rglob("*"):
                if src.is_file() and "__pycache__" not in src.parts:
                    files[src.relative_to(root)] = src
    return dict(sorted(files.items()))


def available_components():
    names = {p.name for p in COMPONENTS_DIR.iterdir() if (p / "component.json").exists()}
    if LOCAL_ROOT and (LOCAL_ROOT / "components").is_dir():
        names |= {p.name for p in (LOCAL_ROOT / "components").iterdir() if (p / "component.json").exists()}
    return sorted(names)


def overlay_digest():
    """sha256 over the overlay's files (paths + contents), or None without an overlay."""
    if not LOCAL_ROOT:
        return None
    h = hashlib.sha256()
    files = [p for p in LOCAL_ROOT.rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    for f in sorted(files, key=lambda f: str(f.relative_to(LOCAL_ROOT))):  # same order as session_status.py
        h.update(str(f.relative_to(LOCAL_ROOT)).encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()


def local_overrides():
    """{overlay path: sha256 of the upstream file it replaces} — the base each override was made from."""
    if not LOCAL_ROOT:
        return {}
    out = {}
    for f in sorted(p for p in LOCAL_ROOT.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
        upstream = TOOLING_ROOT / f.relative_to(LOCAL_ROOT)
        if upstream.is_file():
            out[str(f.relative_to(LOCAL_ROOT))] = hashlib.sha256(upstream.read_bytes()).hexdigest()
    return out


def rename_warnings(project_dir, removed, outputs, renames):
    """One line per project-owned top-level file that still names a generated file this render removed.
    Printed only by the render that removes it; project-owned files are never patched."""
    if not removed:
        return []
    owned = [p for p in sorted(project_dir.iterdir()) if p.is_file() and not p.name.startswith(".")
             and Path(p.name) not in outputs and p.stat().st_size < 1_000_000]
    out = []
    for rel in removed:
        name = rel.name if len(rel.parts) == 1 else str(rel)
        now = f", now {renames[str(rel)]}" if str(rel) in renames else ""
        for f in owned:
            try:
                if name in f.read_text():
                    out.append(f"{f.name} still references {name} (no longer generated{now}): update it yourself, "
                               f"render never touches project-owned files")
            except UnicodeDecodeError:
                pass
    return out


def check_components():
    """ADR 0011: validate every component found (upstream + angon_local merged, not only the enabled ones)."""
    try:
        load_merged({name: component_dirs(name) for name in available_components()})
    except ComponentError as e:
        die(f"invalid component.json or component files:\n{e}")


def load_components(names):
    available = {n: component_dirs(n)[-1] for n in available_components()}
    order, seen = [], set()

    def add(name, chain=()):
        if name in seen:
            return
        if name not in available:
            die(f"unknown component '{name}' in modules (available: {', '.join(sorted(available))})")
        meta = component_meta(name)
        for dep in meta.get("requires", []):
            if dep in chain:
                die(f"component dependency cycle: {' -> '.join(chain + (name, dep))}")
            add(dep, chain + (name,))
        seen.add(name)
        order.append((name, available[name], meta))

    for n in ["core"] + [m for m in names if m != "core"]:
        add(n)
    return order


def md_table(headers, rows):
    out = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def build_context(cfg, enabled):
    repos = cfg["repos"]
    conv = cfg.get("conventions", {})
    ctx = {
        "project_name": cfg["project_name"],
        "project_description": cfg.get("project_description", "").strip() or "_(not described yet)_",
        "language": cfg.get("language", "English"),
        "base_branch": conv.get("base_branch", "main"),
        "task_types": " | ".join(conv.get("task_types", ["feature", "bugfix", "hotfix", "analysis"])),
        "commit_format": conv.get("commit_format", DEFAULT_COMMIT_FORMAT),
        "modules": ", ".join(enabled),
        "rendered_at": dt.date.today().isoformat(),
        "handoff_warn_at": " and ".join(f"{int(t) // 1000}k" for t in sorted(
            cfg.get("handoff", {}).get("warn_at_tokens", [200000, 400000]))),
    }
    rows = []
    for name in enabled:
        meta = component_meta(name)
        rows += [(f"`/{skill}`", when) for skill, when in meta.get("skills", {}).items()]
    ctx["skills_routing"] = md_table(["skill", "use it when"], rows) if rows else "_No skills enabled._"
    if "db" in enabled:
        dbs = databases(cfg)
        ctx["db_names"] = ", ".join(name for name, _ in dbs)
        ctx["db_mcp_servers"] = db_mcp_servers_yaml(dbs)
        ctx["db_list"] = "\n".join(
            f"- `{name}` — {spec['access']}, "
            + (f"local: runs on this machine (a compose database is its container, reached from the host on its "
               f"published port — not a Postgres installed in the system); values from `{spec['env_file']}`"
               if spec["local"] else "remote: values from the system env (exported by the user)")
            + f" ({', '.join(db_env_names(spec))}); map `{spec['map']}`"
            + (f", migrations in `{spec['owner_repo']}`" if spec.get("owner_repo") else "")
            + (f"; MCP `angon-{name}_ro`" + (f" + `angon-{name}_rw` (writes ask the user)" if spec["access"] == "read_write" else ""))
            for name, spec in dbs)
    sys_env = system_env(cfg)
    ctx["system_env_list"] = "\n".join(f"- `{k}` → `{n}`" for k, n in sys_env.items()) or "- _(none configured)_"
    ctx["env_access_list"] = env_access_list(cfg)
    ctx["layout_section"] = layout_section(cfg)
    lay = layout(cfg)
    ctx["docs_hub"] = (f"`docs/project/` in **{lay['home']['name']}** (tracked; `docs/` links there)"
                       if lay["home"] and "docs" in lay["tracked"] else
                       "no hub repo is configured (`layout.home`), so they stay in `docs/project/` (private). "
                       "Propose a docs repo as soon as other people follow the project")
    if repos:
        ctx["repos_table"] = md_table(
            ["repo", "alias", "path", "stack", "test command", "lint command", "branches", "git"],
            [(r["name"], repo_alias(r), f"`{r.get('path', r['name'])}/`", ", ".join(r.get("stack", [])) or "?",
              test_label(r, "`{}`", "_unknown — ask_"), f"`{r['lint_command']}`" if r.get("lint_command") else "—",
              "trunk (no task branch)" if r.get("workflow") == "trunk" else "task branches", git_level(r))
             for r in repos])
        ctx["repos_layout"] = "\n".join(
            f"- `{r.get('path', r['name'])}/` — {r.get('description', '').strip() or ', '.join(r.get('stack', [])) or 'repo'}"
            for r in repos)
        ctx["specialists_list"] = "\n".join(
            f"- **angon-{repo_alias(r)}-specialist** — owns `{r.get('path', r['name'])}/`"
            f" ({r.get('description', '').strip() or ', '.join(r.get('stack', [])) or 'repo'})"
            + (f" · specs: {SPEC_NAMES[r['spec']]}" if r.get("spec") in SPEC_NAMES else "") for r in repos)
    else:
        ctx["repos_table"] = "_No repos yet._"
        ctx["repos_layout"] = "- _(no repos yet)_"
        ctx["specialists_list"] = "- _(no repos yet)_"
    ctx["openspec_command"] = (cfg.get("openspec") or {}).get("command", "openspec")
    ctx["openspec_repos"] = ", ".join(f"`{r.get('path', r['name'])}/` ({repo_alias(r)})" for r in repos
                                      if r.get("spec") == "openspec") or "_none yet (repos[].spec)_"
    ctx["specialist_model"] = models(cfg)["specialists"]
    ctx["helper_model"] = models(cfg)["helpers"]
    return ctx

def git_level_rules(cfg):
    """(allow, ask) permission rules that make each repo's git level hold.

    `git -C <path>` forms follow the repo's own level. The cwd forms (`git commit`, `git add`, `git push`) cannot
    name a repo and run in any directory, so they are only asked (when the strictest level asks), never allowed
    (ADR 0008). `gh pr create` has no -C form: it follows the strictest level, allow included. `git add` is only
    allowed, never asked: at level ask the commit prompt is the one that counts.
    """
    allow, ask = [], []
    if not cfg["repos"]:
        return allow, ask

    def rules(cmd):
        return [f"Bash({cmd})", f"Bash({cmd} *)"]

    def add(level, prefix, may_allow=True):
        commit, push = level != "ask", level == "push"
        granted = allow if may_allow else []
        (granted if commit else ask).extend(rules(f"{prefix} commit"))
        if commit:
            granted.extend(rules(f"{prefix} add"))
        (granted if push else ask).extend(rules(f"{prefix} push"))

    for repo in cfg["repos"]:
        add(git_level(repo), f"git -C {repo.get('path', repo['name'])}")
    strictest = min((git_level(r) for r in cfg["repos"]), key=GIT_LEVELS.index)
    add(strictest, "git", may_allow=False)
    (allow if strictest == "push" else ask).extend(rules("gh pr create"))
    return allow, ask


def test_label(repo, fmt, unknown):
    """`test_command: null` = the repo has no tests (e.g. docs); a missing key = not known yet."""
    if repo.get("test_command"):
        return fmt.format(repo["test_command"])
    return "none (no tests in this repo)" if "test_command" in repo else unknown


def db_env_names(spec):
    return [spec["url_env"]] if spec.get("url_env") else [spec[k] for k in DB_COMPONENT_ENVS if spec.get(k)]


WORK_DIR_ROLES = {
    "tasks": "one dir per task + generated tasks_map.json",
    "notes": "free-form notes, drafts, scratch that belongs to no task",
    "docs": "project map, project docs",
}


def layout_section(cfg):
    lay = layout(cfg)
    home = lay["home"]
    lines = ["CLAUDE.md, .claude/     generated tooling (coordinator instance) — do not hand-edit",
             "angon_tooling/          tooling source (upstream) — project changes go to angon_local/",
             "<repos>/                project repos (below) — never write tooling files into them"]
    for d in WORK_DIRS:
        if home:
            target = f"{home.get('path', home['name'])}/{lay['dirs'][d]}"
            where = (f"tracked in {home['name']}: its git rules apply" if d in lay["tracked"]
                     else f"inside {home['name']}, gitignored: private")
            lines.append(f"{d + '/':<24}→ {target}/ — {WORK_DIR_ROLES[d]} ({where})")
        else:
            lines.append(f"{d + '/':<24}{WORK_DIR_ROLES[d]} (private, unversioned)")
    out = "```\n" + "\n".join(lines) + "\n```\n"
    out += f"Status page (generated by `tasks.py build-map`, never edit it): `{lay['status_page']}`."
    if home:
        tracked = ", ".join(f"`{d}/`" for d in lay["tracked"]) or "nothing"
        out += (f"\n`tasks/`, `notes/`, `docs/` are symlinks into **{home['name']}** (render creates them); "
                f"tracked there: {tracked}. Tracked files are shared with the team: no secrets, env values or "
                f"verbatim user quotes in them.")
    return out


def split_frontmatter(text):
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end != -1:
            meta = {}
            for line in text[4:end].splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    meta[k.strip()] = v.strip()
            return meta, text[end + 5:]
    return {}, text


def load_profiles():
    """profiles/<name>.md: frontmatter (description, stack_tokens) + '## Rules' and '## Knowledge' sections."""
    profiles = {}
    paths = {p.stem: p for p in PROFILES_DIR.glob("*.md")}
    if LOCAL_ROOT and (LOCAL_ROOT / "profiles").is_dir():
        paths.update({p.stem: p for p in (LOCAL_ROOT / "profiles").glob("*.md")})  # local profiles win
    for _, path in sorted(paths.items()):
        if path.name == "README.md":
            continue
        meta, body = split_frontmatter(path.read_text())
        sections, current = {}, None
        for line in body.splitlines():
            if line.startswith("## "):
                current = line[3:].strip().lower()
                sections[current] = []
            elif current:
                sections[current].append(line)
        profiles[path.stem] = {
            "description": meta.get("description", ""),
            "stack_tokens": [t.strip() for t in meta.get("stack_tokens", "").split(",") if t.strip()],
            "rules": "\n".join(sections.get("rules", [])).strip(),
            "knowledge": "\n".join(sections.get("knowledge", [])).strip(),
        }
    return profiles


def suggest_profiles(stack, profiles):
    return [name for name, p in profiles.items() if set(p["stack_tokens"]) & set(stack)]


SPEC_NAMES = {"openspec": "OpenSpec", "speckit": "Spec Kit"}


def spec_section(spec, flow):
    """The specialist's section for a spec-driven repo ("" for none). flow = the openspec module is enabled."""
    if spec == "openspec":
        change = ("Your brief names the change (`openspec/changes/<id>/`): implement its `tasks.md` in order and "
                  "tick each item as you finish it. A spec delta the change lacks is a finding: report it." if flow
                  else "No change dir is created for you: report the spec delta instead (per requirement: ADDED / "
                  "MODIFIED / REMOVED, with its scenarios), and the team updates the specs.")
        return ("## Specs (OpenSpec)\n"
                "This repo is spec-driven. `openspec/specs/<capability>/spec.md` is the current behavior (requirements "
                "+ scenarios), `openspec/changes/<id>/` holds proposed changes, `openspec/changes/archive/` is history.\n"
                "- Before changing behavior, read the specs of the capabilities you touch. A contradiction between "
                "spec and code is a finding: report it, don't pick a side silently.\n"
                f"- Never edit `openspec/specs/` directly: behavior changes go through a change. {change}\n"
                "- Add to your report: **Spec impact:** none, or the capabilities and requirements that change.\n")
    if spec == "speckit":
        return ("## Specs (Spec Kit)\n"
                "This repo uses Spec Kit: `.specify/memory/constitution.md` holds its principles, `specs/NNN-<feature>/` "
                "the spec, plan and tasks of each feature.\n"
                "- Read the constitution before any change. It outranks the profile rules below.\n"
                "- If your brief names a feature dir, follow its `spec.md` / `plan.md` / `tasks.md` and tick tasks as "
                "done. Run no Spec Kit command and create no feature dir unless the brief says so.\n"
                "- Add to your report: **Spec impact:** none, or the spec/plan statements the change affects.\n")
    return ""


def commit_gated(cfg, ctx, repo):
    """True when render installs the pre-commit commit gate (ADR 0019) in this repo."""
    enabled = ctx["modules"].split(", ")
    return "git-guard" in enabled and repo.get("workflow") != "trunk" and "pre-commit" in wanted_git_hooks(cfg, enabled)


def repo_context(ctx, cfg, repo, profiles):
    names = repo.get("profiles", [])
    unknown = [n for n in names if n not in profiles]
    if unknown:
        die(f"repo '{repo['name']}': unknown profile(s) {unknown} (available: {', '.join(profiles)})")

    def joined(part):
        blocks = [f"### {n}\n{profiles[n][part]}" for n in names if profiles[n][part]]
        return "\n\n".join(blocks) or "_No stack profiles configured for this repo._"

    rctx = dict(ctx)
    rctx.update({
        "repo_name": repo["name"],
        "repo_alias": repo_alias(repo),
        "repo_path": repo.get("path", repo["name"]),
        "repo_description": repo.get("description", "").strip() or "(no description)",
        "repo_stack": ", ".join(repo.get("stack", [])) or "unknown",
        "repo_test_command": test_label(repo, "{}", "unknown — ask the coordinator"),
        "repo_lint_command": repo.get("lint_command") or "none configured (use the lint/format checks of the rules below)",
        "repo_git": git_level(repo),
        "repo_workflow": ("trunk: work directly on the base branch, no task branch" if repo.get("workflow") == "trunk"
                          else "a task branch per task"),
        "repo_profiles": ", ".join(names) or "none",
        "repo_profiles_rules": joined("rules"),
        "repo_profiles_knowledge": joined("knowledge"),
        "repo_extra_rules": "\n".join(f"- {r}" for r in repo.get("rules", [])) or "_None._",
        "specialist_model": repo.get("model") or ctx["specialist_model"],
        "repo_test_record": (f" Run them with `python3 .claude/angon/bin/tasks.py test <task id> --repo {repo['name']}` "
                             f"(task id from the brief) before each commit: "
                             f"{'the commit and ' if commit_gated(cfg, ctx, repo) else ''}"
                             f"close need a green record of the committed tree. Run it with `run_in_background` "
                             f"when the suite may take longer than the 120 s Bash limit."
                             if "tasks" in ctx["modules"].split(", ") and (repo.get("test_command")
                                                                         or repo.get("lint_command")) else ""),
        "repo_spec": spec_section(repo.get("spec"), "openspec" in ctx["modules"].split(", ")),
        "repo_feature_line": ("\n  - `## Feature impact` — none, or the requirements and scenarios of `docs/features/` "
                              "that you added or changed (in this task, from the brief's feature delta)"
                              if "docs" in ctx["modules"].split(", ") and repo.get("spec") in (None, "none") else ""),
        "repo_spec_line": {"openspec": "- Specs: OpenSpec. Current behavior is in `openspec/specs/`; behavior changes "
                                       "go through `openspec/changes/<id>/`, never by editing the specs directly.",
                           "speckit": "- Specs: Spec Kit. Read `.specify/memory/constitution.md` before changes; "
                                      "features live in `specs/NNN-<feature>/`."}.get(repo.get("spec"), ""),
    })
    return rctx


def render_text(text, ctx, where):
    def sub(m):
        key = m.group(1)
        if key not in ctx:
            die(f"unknown template variable '{{{{{key}}}}}' in {where}")
        return ctx[key]
    return re.sub(r"\{\{\s*([a-z_]+)\s*\}\}", sub, text)


def add_generated_note(text, module):
    note = GENERATED_NOTE.format(module=module)
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end != -1:
            cut = end + len("\n---\n")
            return text[:cut] + "\n" + note + "\n" + text[cut:]
    return note + "\n\n" + text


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
        allow = ["Bash(python3 .claude/angon/bin/tasks.py *)"]
        # read-only / write-only-a-new-file angon commands (render and apply-config stay prompted)
        allow += [f"Bash(python3 angon_tooling/scripts/angon.py {c})" for c in ("discover", "export-setup")]
        allow += [f"Bash(python3 angon_tooling/scripts/angon.py {c} *)" for c in ("discover", "export-setup")]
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
        allow += [f"Bash(git {sub} *)" for sub in READONLY_GIT]
        for repo in cfg["repos"]:
            # literal repo path: a `*` before the git subcommand would trigger a Claude Code startup warning
            path = repo.get("path", repo["name"])
            allow += [f"Bash(git -C {path} {sub} *)" for sub in READONLY_GIT]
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
    if "git-guard" in enabled and cfg.get("git_guard", {}).get("hide_attribution", True):
        # object form (not `false`) so older Claude Code versions accept the file too
        out["attribution"] = {"commit": "", "pr": "", "sessionUrl": False}
    return out


def plan_outputs(cfg, project_dir):
    """Return ({relative_path: (content_bytes, mode)}, {seed_path: bytes}, enabled_modules).

    outputs are owned by angon (manifest-tracked, overwritten on every render).
    seeds are created only when missing and then belong to the project (e.g. LLM-maintained maps).
    """
    check_components()
    components = load_components(cfg["modules"])
    enabled = [name for name, _, _ in components]
    ctx = build_context(cfg, enabled)
    profiles = load_profiles()
    aliases = [repo_alias(r) for r in cfg["repos"]]
    if len(set(aliases)) != len(aliases):
        die(f"repo aliases must be unique: {aliases}")
    repo_ctxs = [repo_context(ctx, cfg, r, profiles) for r in cfg["repos"]]
    outputs, seeds = {}, {}

    def expand(rel):
        """Yield (relative_path, context) — once, or once per repo if the path holds __repo__."""
        if REPO_PLACEHOLDER in str(rel):
            for rctx in repo_ctxs:
                yield Path(str(rel).replace(REPO_PLACEHOLDER, rctx["repo_alias"])), rctx
        else:
            yield rel, ctx

    def put(rel, data, mode=0o644):
        rel = Path(rel)
        if rel in outputs:
            die(f"two components produce the same file: {rel}")
        outputs[rel] = (data, mode)

    claude_md_parts = []
    settings = {}
    for name, cdir, meta in components:
        fragment = component_file(name, "claude.md")
        if fragment:
            claude_md_parts.append(render_text(fragment.read_text(), ctx, fragment))
        for entry, dest in LAYOUT.items():
            for rel_src, src in component_tree(name, entry).items():
                mode = 0o755 if src.stat().st_mode & 0o111 else 0o644
                for rel, fctx in expand(dest / rel_src):
                    if src.suffix in RENDERED_SUFFIXES and entry in RENDERED_ENTRIES:
                        text = add_generated_note(render_text(src.read_text(), fctx, src), name)
                        put(rel, text.encode(), mode)
                    else:
                        put(rel, src.read_bytes(), mode)
        for rel_src, src in component_tree(name, "seed").items():
            for rel, fctx in expand(rel_src):
                data = render_text(src.read_text(), fctx, src) if src.suffix in RENDERED_SUFFIXES else src.read_text()
                seeds[rel] = data.encode()
        settings_file = component_file(name, "settings.json")
        if settings_file:
            merge_settings(settings, json.loads(settings_file.read_text()), f"component {name}")

    for src in sorted((TOOLING_ROOT / LIB_SRC).rglob("*.py")):
        if "__pycache__" not in src.parts:
            put(LIB_DEST / LIB_SRC / src.relative_to(TOOLING_ROOT / LIB_SRC), src.read_bytes(),
                0o755 if src.stat().st_mode & 0o111 else 0o644)

    header = GENERATED_NOTE.format(module=", ".join(enabled))
    put("CLAUDE.md", (header + "\n\n" + "\n\n".join(p.strip() for p in claude_md_parts) + "\n").encode())

    if "db" in enabled:
        put("docs/db/README.md", db_index(databases(cfg)).encode())
    merge_settings(settings, dynamic_settings(cfg, enabled), "config")
    put(".claude/settings.json", (json.dumps(settings, indent=2) + "\n").encode())
    clash = set(outputs) & set(seeds)
    if clash:
        die(f"files both generated and seeded: {sorted(map(str, clash))}")
    return outputs, seeds, enabled


def db_index(dbs):
    rows = []
    for name, spec in dbs:
        source = f"`{spec['env_file']}`" if spec["local"] else "system env"
        rows.append((f"`{name}`", spec["engine"], f"{source}: " + ", ".join(db_env_names(spec)),
                     spec["access"], "yes" if spec["local"] else "no", spec.get("owner_repo") or "-",
                     f"`{spec['map']}`"))
    return (GENERATED_NOTE.format(module="db") + "\n\n# Databases\n\n"
            "Connection data lives only in the env (names below): a local database in its repo's gitignored "
            "`.env`, a remote one in the user's system env. Never in config, code or chat.\n"
            "A local database runs on this machine — for a compose database, its container reached from the "
            "host on its published port (not a Postgres installed in the system).\n"
            "Live access: the **angon-db-specialist** agent (MCP `angon-<db>_ro`, plus `angon-<db>_rw` for local read_write — "
            "every write asks the user). Schema maps: `/angon-update-db-map <db>`.\n\n"
            + md_table(["db", "engine", "env (names only)", "access", "local", "owner repo", "schema map"], rows) + "\n")


def layout_links(cfg, project_dir, dry_run):
    """Make project_dir/<dir> a symlink into layout.home for tasks/notes/docs (or a plain dir without a home).
    Never moves content: a non-empty real dir in the way is an error. Returns (actions, warnings)."""
    lay = layout(cfg)
    actions, warnings = [], []
    if not lay["home"]:
        if not dry_run:
            for d in ("tasks", "notes"):
                (project_dir / d).mkdir(exist_ok=True)
        return actions, warnings
    repo_path = lay["home"].get("path", lay["home"]["name"])
    if not (project_dir / repo_path).is_dir():
        die(f"layout.home: the repo {repo_path}/ is missing — clone it first")
    for d in WORK_DIRS:
        rel_target = Path(repo_path) / lay["dirs"][d]
        link = project_dir / d
        if link.is_symlink():
            if (project_dir / os.readlink(link)).resolve() == (project_dir / rel_target).resolve():
                continue
            die(f"{d} is a symlink to {os.readlink(link)}, but layout says {rel_target}; remove the link (it holds "
                f"no data) and re-render")
        if link.exists():
            if link.is_dir() and not any(link.iterdir()):
                if not dry_run:
                    link.rmdir()
            else:
                die(f"{d}/ is a real dir with content, but layout puts it in {rel_target}/. Move its content there "
                    f"yourself (nothing is moved automatically), remove {d}/, then re-render")
        actions.append(f"{d} -> {rel_target}")
        if not dry_run:
            (project_dir / rel_target).mkdir(parents=True, exist_ok=True)
            link.symlink_to(rel_target)
    for d in WORK_DIRS:
        ignored = subprocess.run(["git", "-C", str(project_dir / repo_path), "check-ignore", "-q", lay["dirs"][d]],
                                 capture_output=True).returncode == 0
        if d in lay["tracked"] and ignored:
            warnings.append(f"{d}/ is configured as tracked, but {repo_path}/.gitignore ignores {lay['dirs'][d]}")
        if d not in lay["tracked"] and not ignored:
            warnings.append(f"{d}/ is private, but {repo_path} does not ignore {lay['dirs'][d]}/: add it to "
                            f"{repo_path}/.gitignore")
    return actions, warnings


GIT_HOOKS = ("pre-push", "commit-msg", "pre-commit")  # git-guard's githooks/<name>: installed into .git/hooks of every repo with task branches
GIT_HOOK_ORIG = ".angon-orig"  # a project's own hook, kept and chained by ours


def git_hook_marker(name):
    return f"# angon-{name}:"


def commit_pattern(fmt):
    """The subject regex (POSIX ERE) of a commit_format from COMMIT_PATTERNS, or "" for a format with no pattern
    (the commit-msg hook then checks nothing)."""
    return next((rx for rx, pattern_fmt in COMMIT_PATTERNS.values() if pattern_fmt == fmt), "")


def wanted_git_hooks(cfg, enabled):
    """The git hooks a branch repo gets: pre-push and commit-msg, plus the pre-commit commit gate (ADR 0019) with the
    tasks module unless `git_guard.commit_gate` is false."""
    gate = "tasks" in enabled and cfg.get("git_guard", {}).get("commit_gate", True)
    return tuple(n for n in GIT_HOOKS if n != "pre-commit" or gate)


def git_hook_text(name, cfg, project_dir):
    """The hook file for this config: components/git-guard/githooks/<name> with @BASE_REF@, and the shell-quoted
    @SUBJECT_RE@, @COMMIT_FORMAT@ and @TASKS_PY@ (the instance's tasks.py, absolute) filled in."""
    conv = cfg.get("conventions", {})
    fmt = conv.get("commit_format", DEFAULT_COMMIT_FORMAT)
    return (component_file("git-guard", f"githooks/{name}").read_text()
            .replace("@BASE_REF@", f"refs/heads/{conv.get('base_branch', 'main')}")
            .replace("@SUBJECT_RE@", shlex.quote(commit_pattern(fmt)))
            .replace("@COMMIT_FORMAT@", shlex.quote(fmt))
            .replace("@TASKS_PY@", shlex.quote(str(Path(project_dir).resolve() / LAYOUT["bin"] / "tasks.py"))))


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


def git_hooks(cfg, enabled, project_dir, previous, dry_run):
    """Install the git hooks in every configured repo that takes task branches (git-guard enabled), and remove them
    where they are no longer wanted: a trunk repo, a repo that left the config (`previous`, from the manifest), or
    git-guard disabled; in a branch repo the pre-commit hook also when wanted_git_hooks drops it. A missing or
    not-cloned repo dir is skipped quietly.
    Returns (repo paths that hold our hooks, action lines, warnings)."""
    wanted, unwanted = [], set(previous)
    for repo in cfg["repos"]:
        path = repo.get("path", repo["name"])
        if "git-guard" in enabled and repo.get("workflow") != "trunk":
            wanted.append(path)
        else:
            unwanted.add(path)
    unwanted -= set(wanted)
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
            action, warning = install_git_hook(hooks, name, git_hook_text(name, cfg, project_dir), dry_run)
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


MAP_LEFTOVERS = ("docs/repos", "docs/api-contracts.md", "docs/change-recipes.md")  # dropped by ADR 0014


def cmd_render(args):
    project_dir = Path(args.project_dir).resolve()
    use_local_overlay(project_dir)
    cfg = load_config(project_dir)
    outputs, seeds, enabled = plan_outputs(cfg, project_dir)
    links, link_warnings = layout_links(cfg, project_dir, args.dry_run)

    manifest_path = project_dir / MANIFEST_REL
    old, old_hooks, outside = set(), [], []
    if manifest_path.exists():
        old_manifest = json.loads(manifest_path.read_text())
        entries = old_manifest.get("files", []) + old_manifest.get("git_hooks", [])
        outside = [p for p in entries if not inside_project(p)]
        old = {Path(p) for p in old_manifest.get("files", []) if inside_project(p)}
        old_hooks = [p for p in old_manifest.get("git_hooks", []) if inside_project(p)]

    conflicts = [rel for rel in outputs if (project_dir / rel).exists() and rel not in old]
    if conflicts and not args.adopt:
        die("these files exist but were not generated by angon_tooling:\n  " +
            "\n  ".join(str(c) for c in conflicts) +
            "\nre-run with --adopt to back them up to notes/angon_backup/ and take them over")
    if conflicts:
        stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        for rel in conflicts:
            backup = project_dir / "notes/angon_backup" / stamp / rel
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(project_dir / rel, backup)
            print(f"backed up {rel} -> {backup.relative_to(project_dir)}")

    changed = []
    for rel, (data, mode) in sorted(outputs.items()):
        target = project_dir / rel
        if not target.exists() or target.read_bytes() != data:
            changed.append(rel)
            if not args.dry_run:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
        if not args.dry_run:
            target.chmod(mode)

    removed = sorted(old - set(outputs))
    for rel in removed:
        target = project_dir / rel
        if target.exists() and not args.dry_run:
            target.unlink()
            parent = target.parent
            while parent != project_dir and parent.exists() and not any(parent.iterdir()):
                parent.rmdir()
                parent = parent.parent

    hook_repos, hook_actions, hook_warnings = git_hooks(cfg, enabled, project_dir, old_hooks, args.dry_run)

    seeded = [rel for rel in sorted(seeds) if not (project_dir / rel).exists()]
    renames = {}
    for name in enabled:
        renames.update(component_meta(name).get("renamed", {}))
    warnings = rename_warnings(project_dir, [Path(r) for r in removed], outputs, renames)
    warnings += [f"manifest entry {p} is outside project_dir: ignored" for p in outside]
    if (cfg.get("specialists") or {}).get("model"):
        warnings.append("specialists.model is the old key: move it to models.specialists (models also sets the "
                        "coordinator and helper models)")
    overrides = local_overrides()
    old_overrides = (json.loads(manifest_path.read_text()).get("local_overrides") or {}
                     if manifest_path.exists() else {})
    warnings += [f"{LOCAL_DIR}/{rel} overrides an upstream file that changed since the override was made: compare "
                 f"and merge (or delete the override if upstream now covers it)"
                 for rel, sha in overrides.items() if rel in old_overrides and old_overrides[rel] != sha]
    warnings += [f"{LOCAL_DIR}/{rel}: upstream removed this file, so it now renders as a project file: delete it "
                 f"unless you keep it on purpose" for rel in old_overrides
                 if LOCAL_ROOT and (LOCAL_ROOT / rel).is_file() and not (TOOLING_ROOT / rel).is_file()]
    if not args.dry_run:
        for rel in seeded:
            (project_dir / rel).parent.mkdir(parents=True, exist_ok=True)
            (project_dir / rel).write_bytes(seeds[rel])
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        commit, dirty = tooling_state()
        manifest_path.write_text(json.dumps({
            "rendered_at": dt.datetime.now().isoformat(timespec="seconds"),
            "tooling_root": str(TOOLING_ROOT),
            "modules": enabled,
            "tooling_version": tooling_version(),
            "tooling_commit": commit,
            "tooling_dirty": dirty,
            "config_sha256": hashlib.sha256((project_dir / CONFIG_REL).read_bytes()).hexdigest(),
            "local_overlay_sha256": overlay_digest(),
            "local_overrides": overrides,  # overlay path -> upstream sha it replaces (drift warning, once)
            "files": sorted(str(p) for p in outputs),
            # top-level names the instance owns in project_dir (generated or seeded); `tasks.py cleanup` keeps them
            "root_entries": sorted({Path(p).parts[0] for p in list(outputs) + list(seeds)}),
            "git_hooks": hook_repos,  # repo paths holding our git hooks (removed when the repo leaves the config)
        }, indent=2) + "\n")
        tasks_bin = project_dir / ".claude/angon/bin/tasks.py"
        if tasks_bin.exists():
            subprocess.run([sys.executable, str(tasks_bin), "--project-dir", str(project_dir), "build-map"],
                           check=True, stdout=subprocess.DEVNULL)

    prefix = "[dry-run] " if args.dry_run else ""
    print(f"{prefix}modules: {', '.join(enabled)}")
    print(f"{prefix}{len(changed)} written/updated, {len(removed)} removed, {len(outputs) - len(changed)} unchanged")
    for rel in changed:
        print(f"  + {rel}")
    for rel in removed:
        print(f"  - {rel}")
    for rel in seeded:
        print(f"  * {rel} (seeded — project-owned from now on)")
    for link in links:
        print(f"  @ {link} (layout symlink)")
    for action in hook_actions:
        print(f"  {action}")
    for w in link_warnings + hook_warnings + warnings:
        print(f"warning: {w}")
    if (project_dir / "envs").is_dir():
        print("warning: envs/ is left over from the old env model: move its values into each repo's gitignored "
              ".env yourself, then delete envs/")
    leftovers = [rel for rel in MAP_LEFTOVERS if (project_dir / rel).exists()]
    if leftovers:
        print(f"warning: {', '.join(leftovers)}: no longer used (ADR 0014): move what is still true (rules, proxies, "
              "mismatches) into docs/project-map.md, then delete them (hub repo: commit it there)")


def cmd_apply_config(args):
    project_dir = Path(args.project_dir).resolve()
    use_local_overlay(project_dir)
    draft = Path(args.draft)
    draft = draft if draft.is_absolute() else Path.cwd() / draft
    cfg = load_config(project_dir, draft)
    outputs, _, enabled = plan_outputs(cfg, project_dir)  # full validation: modules, repos, databases, templates
    target = project_dir / CONFIG_REL
    target.parent.mkdir(parents=True, exist_ok=True)
    old = target.read_text() if target.exists() else None
    new = json.dumps(cfg, indent=2, ensure_ascii=False) + "\n"
    target.write_text(new)
    state = "unchanged" if old == new else ("updated" if old else "created")
    print(f"{CONFIG_REL} {state} from {os.path.relpath(draft, project_dir)} "
          f"(valid: {len(enabled)} modules, {len(cfg['repos'])} repos, {len(outputs)} files to render)")
    print("next: python3 angon_tooling/scripts/angon.py render")


def cmd_bootstrap(args):
    project_dir = Path(args.project_dir).resolve()
    dests = [project_dir / ".claude/skills" / name for name in INIT_SKILLS]
    existing = [d for d in dests if d.exists()]
    if existing and not args.force:
        die(f"{existing[0]} already exists (use --force to overwrite)")
    for name, dest in zip(INIT_SKILLS, dests):
        shutil.copytree(COMPONENTS_DIR / "core/skills" / name, dest, dirs_exist_ok=True)
    # record the files so the first render owns them instead of reporting a conflict
    manifest_path = project_dir / MANIFEST_REL
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {"bootstrap": True}
    if manifest.get("bootstrap"):
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        files = sorted(str(p.relative_to(project_dir)) for d in dests for p in d.rglob("*") if p.is_file())
        manifest.update(modules=[], files=files)
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    rel_tooling = os.path.relpath(TOOLING_ROOT, project_dir)
    for dest in dests:
        print(f"installed {dest.relative_to(project_dir)}")
    print(f"now start `claude` in {project_dir} and run: /angon-init   (tooling at ./{rel_tooling})")


PROJECT_MANIFESTS = ("pyproject.toml", "requirements.txt", "setup.py", "package.json", "go.mod", "Cargo.toml",
                     "pom.xml", "build.gradle")
SUBPROJECT_SKIP = {"node_modules", "venv", "dist", "build", "vendor", "__pycache__", "site-packages"}


def subprojects(repo):
    """Immediate subdirs with their own project manifest (a monorepo's backend/, frontend/, ...)."""
    return [d for d in sorted(repo.iterdir()) if d.is_dir() and not d.name.startswith(".")
            and d.name not in SUBPROJECT_SKIP and any((d / m).is_file() for m in PROJECT_MANIFESTS)]


def detect_stack(repo):
    """Stack of the repo root plus its subprojects (one level down), root tokens first."""
    found = stack_markers(repo)
    for sub in subprojects(repo):
        found += [t for t in stack_markers(sub) if t not in found]
    return found


def stack_markers(repo):
    found = []
    for marker, stack in STACK_MARKERS.items():
        if (repo / marker).exists() and stack not in found:
            found.append(stack)
    pkg = repo / "package.json"
    if pkg.exists():
        try:
            deps = json.loads(pkg.read_text())
            names = {**deps.get("dependencies", {}), **deps.get("devDependencies", {})}
            found += [s for s in ("react", "vue", "svelte", "next") if s in names and s not in found]
        except json.JSONDecodeError:
            pass
    for f in ("pyproject.toml", "requirements.txt"):
        p = repo / f
        if p.exists():
            text = p.read_text(errors="ignore").lower()
            found += [s for s in ("fastapi", "django", "flask", "sqlalchemy", "pytest", "alembic") if s in text and s not in found]
            if "[tool.poetry]" in text and "poetry" not in found:
                found.append("poetry")
    return found


def description_candidates(project_dir):
    """Markdown/text files in notes/ that look like a project description or blueprint."""
    notes = project_dir / "notes"
    if not notes.is_dir():
        return []
    return sorted(str(p.relative_to(project_dir)) for p in notes.iterdir()
                  if p.is_file() and p.suffix.lower() in (".md", ".txt", "")
                  and any(h in p.name.lower() for h in DESCRIPTION_HINTS))


def suggest_mode(config_exists, repos, descriptions):
    """The angon-init dispatcher rule: init (config or description) / adopt (code, no config) / start (nothing)."""
    if config_exists:
        return "init"
    if any(not r["empty"] for r in repos):
        return "adopt"
    return "init" if descriptions else "start"


def git_out(repo, *args):
    proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    return proc.stdout.strip() if proc.returncode == 0 else ""


def infer_commit_convention(subjects):
    counts = {name: sum(1 for s in subjects if re.match(rx, s)) for name, (rx, _) in COMMIT_PATTERNS.items()}
    best = max(counts, key=counts.get) if subjects else None
    dominant = best if best and counts[best] >= 0.6 * len(subjects) else None
    return {
        "sampled": len(subjects),
        "matches": {k: v for k, v in counts.items() if v},
        "dominant": dominant,
        "proposed_commit_format": COMMIT_PATTERNS[dominant][1] if dominant else None,
        "examples": subjects[:5],
    }


def infer_branches(repo):
    refs = git_out(repo, "branch", "-a", "--format=%(refname:short)").splitlines()
    names = sorted({n.removeprefix("origin/") for n in refs if n and n not in ("origin", "HEAD", "origin/HEAD")})
    prefixes = {}
    for n in names:
        if "/" in n:
            prefixes[n.split("/")[0]] = prefixes.get(n.split("/")[0], 0) + 1
    base = git_out(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD").removeprefix("origin/")
    if not base:
        base = next((b for b in ("main", "master", "develop", "trunk") if b in names), "") or \
            git_out(repo, "branch", "--show-current")
    return {"base_branch": base or None, "prefixes": dict(sorted(prefixes.items(), key=lambda kv: -kv[1])),
            "examples": [n for n in names if "/" in n][:8], "count": len(names)}


def infer_commands(repo):
    """Where test/lint/run commands are declared — the scanning agent reads these, not the whole repo."""
    found = {}
    workflows = repo / ".github/workflows"
    if workflows.is_dir():
        found["ci_workflows"] = sorted(str(p.relative_to(repo)) for p in workflows.glob("*.y*ml"))
    for name in (".gitlab-ci.yml", "azure-pipelines.yml", "Jenkinsfile", ".pre-commit-config.yaml", "tox.ini",
                 "noxfile.py", "justfile", "Taskfile.yml"):
        if (repo / name).exists():
            found.setdefault("other_files", []).append(name)
    makefile = repo / "Makefile"
    if makefile.exists():
        found["make_targets"] = re.findall(r"^([A-Za-z0-9_.-]+):(?!=)", makefile.read_text(errors="ignore"), re.M)[:30]
    pkg = repo / "package.json"
    if pkg.exists():
        try:
            found["npm_scripts"] = json.loads(pkg.read_text()).get("scripts", {})
        except ValueError:
            pass
    pyproject = repo / "pyproject.toml"
    if pyproject.exists():
        found["pyproject_tools"] = sorted(set(re.findall(r"^\[tool\.([a-z0-9_-]+)", pyproject.read_text(errors="ignore"), re.M)))
    return found


def infer_all_commands(repo):
    """infer_commands for the root, plus `subprojects`: the same per monorepo subproject."""
    found = infer_commands(repo)
    subs = {sub.name: infer_commands(sub) for sub in subprojects(repo)}
    subs = {name: cmds for name, cmds in subs.items() if cmds}
    if subs:
        found["subprojects"] = subs
    return found


def env_convention(repo):
    """How a repo keeps its config (names of files only, never their contents): the angon default is a
    gitignored .env + .env.example; anything else found here is kept as that repo's own convention."""
    names = {p.name for p in repo.iterdir() if p.name.startswith(".env") or p.name in (".envrc", "secrets.yaml")}
    example = next((n for n in ENV_EXAMPLES if n in names), None)
    ignored = subprocess.run(["git", "-C", str(repo), "check-ignore", "-q", ".env"], capture_output=True).returncode == 0
    other = sorted(n for n in names if n not in ENV_EXAMPLES and n != ".env")
    compose_env_files = []
    for c in ("compose.yaml", "compose.yml", "docker-compose.yml", "docker-compose.yaml"):
        if (repo / c).is_file():
            compose_env_files += re.findall(r"^\s*env_file:\s*(\S.*)$", (repo / c).read_text(errors="ignore"), re.M)
    return {"example": example, "dotenv_ignored": ignored, "other_files": other,
            "compose_env_file": compose_env_files,
            "matches_default": bool(example) and ignored and not [n for n in other if n == ".envrc"]}


def spec_scan(repo):
    """The repo's spec-driven setup, read only: OpenSpec (openspec/) or Spec Kit (.specify/), or None."""
    def dirs(path, skip=()):
        return sorted(p.name for p in path.iterdir() if p.is_dir() and p.name not in skip) if path.is_dir() else []
    op = repo / "openspec"
    if op.is_dir():
        return {"framework": "openspec", "specs": dirs(op / "specs"),
                "active_changes": dirs(op / "changes", ("archive",)), "store": (repo / ".openspec-store").is_dir()}
    if (repo / ".specify").is_dir():
        return {"framework": "speckit", "features": dirs(repo / "specs"),
                "constitution": (repo / ".specify/memory/constitution.md").is_file()}
    return None


def deep_scan(repo):
    tracked = git_out(repo, "ls-files").splitlines()
    size = sum((repo / f).stat().st_size for f in tracked if (repo / f).is_file())
    claude = [p for p in ("CLAUDE.md", "CLAUDE.local.md", ".claude", "AGENTS.md", ".cursorrules") if (repo / p).exists()]
    compose = [p for p in ("compose.yaml", "compose.yml", "docker-compose.yml", "docker-compose.yaml") if (repo / p).exists()]
    db_services = []
    for c in compose:
        text = (repo / c).read_text(errors="ignore")
        db_services += [db for db in ("postgres", "mysql", "mariadb", "mongo", "redis") if f"image: {db}" in text
                        or f"image: \"{db}" in text or f"image: docker.io/library/{db}" in text]
    return {
        "commits": infer_commit_convention(git_out(repo, "log", "-50", "--format=%s").splitlines()),
        "branches": infer_branches(repo),
        "commands": infer_all_commands(repo),
        "docs": sorted(p.name for p in repo.iterdir() if p.suffix.lower() in (".md", ".rst") and p.is_file())
                + (["docs/"] if (repo / "docs").is_dir() else []),
        "claude_files": claude,  # reported only, never modified
        "env": env_convention(repo),
        "db": {"markers": [str(Path(d) / m) for d in ["."] + [s.name for s in subprojects(repo)] for m in DB_MARKERS
                           if (repo / d / m).exists()], "compose_services": sorted(set(db_services))},
        "size": {"tracked_files": len(tracked), "tracked_kb": size // 1024},
    }


def ci_commands(repo):
    """Shell lines of the `run:` steps in .github/workflows/*.y*ml, file order; a `run: |` block gives each line."""
    out = []
    for wf in sorted((repo / ".github/workflows").glob("*.y*ml")) if (repo / ".github/workflows").is_dir() else []:
        block = None  # indent of the `run:` key of the open block
        for line in wf.read_text(errors="ignore").splitlines():
            indent = len(line) - len(line.lstrip())
            if block is not None:
                if not line.strip() or indent > block:
                    out += [line.strip()] if line.strip() else []
                    continue
                block = None
            m = re.match(r"^(\s*)(?:-\s+)?run:\s*(.*)$", line)
            if m:
                value = m.group(2).strip()
                if value in ("|", ">", "|-", ">-"):
                    block = len(m.group(1))
                elif value:
                    out.append(value.strip("'\""))
    return out


def generate_command(repo, path):
    """The first CI command that names the file's stem (`openapi` for openapi.json), not a git command, with a
    `--check` flag dropped: the provider's generate (ADR 0013 section 4 runs it and diffs)."""
    stem = Path(path).name.removesuffix(".json")
    for cmd in ci_commands(repo):
        if stem in cmd and not cmd.startswith("git "):
            return re.sub(r"\s+--check\b", "", cmd)
    return None


def codegen_command(repo, path):
    """`npm run <script>` for the first root package.json script whose command names the copy's path."""
    try:
        scripts = json.loads((repo / "package.json").read_text()).get("scripts", {})
    except (OSError, ValueError):
        return None
    return next((f"npm run {name}" for name, cmd in scripts.items() if path in str(cmd)), None)


def first_added(repo, path):
    """Unix time of the oldest commit that added `path`, or None."""
    times = git_out(repo, "log", "--diff-filter=A", "--format=%ct", "--", path).split()
    return int(times[-1]) if times else None


def slug_id(text):
    """A registry id (`[a-z][a-z0-9-]{0,40}`) from a repo name or file stem."""
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return (s if s[:1].isalpha() else f"c-{s}")[:41].rstrip("-")


def contract_proposal(repos):
    """Propose a `contracts` registry from files with the same committed bytes in several repos (repos: {name:
    path}). JSON with a top-level `openapi` key → `openapi`, other .json → `file`; provider = the only repo
    with a generate command (openapi), else the repo that added its path first. Returns (contracts, skipped)."""
    blobs = {}  # blob sha -> [(repo, path)]
    for name, path in repos.items():
        for line in git_out(path, "ls-tree", "-r", "HEAD").splitlines():
            meta, rel = line.split("\t", 1)
            mode, kind, sha = meta.split()
            if kind == "blob" and mode != "120000" and sha != EMPTY_BLOB:
                blobs.setdefault(sha, []).append((name, rel))
    contracts, skipped = {}, []
    for sha, where in blobs.items():
        holders = sorted(where)
        names = [r for r, _ in holders]
        if len(set(names)) < 2:
            continue
        paths = [f"{r}/{p}" for r, p in holders]
        twice = sorted({r for r in names if names.count(r) > 1})
        if len({p for _, p in holders}) == 1:
            skipped.append({"paths": paths, "reason": "same path in every repo"})
        elif not all(p.endswith(".json") for _, p in holders):
            skipped.append({"paths": paths, "reason": "not a .json file"})
        elif twice:
            skipped.append({"paths": paths, "reason": f"several copies in {', '.join(twice)}"})
        else:
            r0, p0 = holders[0]
            try:
                doc = json.loads(subprocess.run(["git", "-C", str(repos[r0]), "cat-file", "blob", sha],
                                                capture_output=True, text=True).stdout)
            except ValueError:
                doc = None
            kind = "openapi" if isinstance(doc, dict) and "openapi" in doc else "file"
            gens = {r: generate_command(repos[r], p) for r, p in holders} if kind == "openapi" else {}
            pool = [h for h in holders if gens.get(h[0])] or holders
            if len(pool) == 1:
                first = [pool[0][0]]
            else:
                added = {r: first_added(repos[r], p) for r, p in pool}
                oldest = min((t for t in added.values() if t is not None), default=None)
                first = [r for r, t in added.items() if t == oldest and t is not None]
            if len(first) != 1:
                skipped.append({"paths": paths, "reason": "provider unclear: added at the same time"})
                continue
            provider = first[0]
            source = dict(holders)[provider]
            entry = {"type": kind, "provider": provider, "source": source}
            if gens.get(provider):
                entry["generate"] = gens[provider]
            entry["consumers"] = []
            for r, p in holders:
                if r != provider:
                    con = {"repo": r, "copy": p}
                    codegen = codegen_command(repos[r], p)
                    entry["consumers"].append({**con, "codegen": codegen} if codegen else con)
            cid = slug_id(provider if kind == "openapi" else Path(source).name.removesuffix(".json"))
            unique, n = cid, 2
            while unique in contracts:
                unique, n = f"{cid[:38]}-{n}", n + 1
            contracts[unique] = entry
    return dict(sorted(contracts.items())), sorted(skipped, key=lambda s: s["paths"])


EMPTY_BLOB = "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391"
SETUP_TEMPLATE = TOOLING_ROOT / "scripts/setup_template.sh"


def example_defaults(path):
    """{NAME: has a non-empty default} from a .env.example; the values themselves are not kept."""
    out = {}
    for line in path.read_text(errors="ignore").splitlines() if path.is_file() else []:
        line = line.strip()
        line = line[7:].lstrip() if line.startswith("export ") else line
        if line and not line.startswith("#") and "=" in line:
            key, value = (x.strip() for x in line.split("=", 1))
            if ENV_NAME_RE.match(key):
                out[key] = value.strip("'\"") != ""
    return out


def env_handover(cfg, enabled, project_dir):
    """({repo path: [names without a local default in .env.example]}, [system env names]). Names only."""
    if "env" not in enabled:
        return {}, []
    repo_secrets = {}
    for r in cfg["repos"]:
        path = r.get("path", r["name"])
        example = next((project_dir / path / n for n in ENV_EXAMPLES if (project_dir / path / n).is_file()), None)
        names = [n for n, has_default in example_defaults(example).items() if not has_default] if example else []
        if names:
            repo_secrets[path] = names
    system = list(system_env(cfg).values())
    if "db" in enabled:
        system += [n for _, spec in databases(cfg) if not spec["local"] for n in db_env_names(spec) if n not in system]
    return repo_secrets, system


def setup_guide(cfg, enabled, project_dir, dir_name):
    """Plain-text step-by-step guide that setup_<project>.sh prints (after setting up, or with --guide)."""
    repos = cfg["repos"]
    tokens = {t.lower() for r in repos for t in r.get("stack", []) + r.get("profiles", [])}
    tokens |= {t.lower() for r in repos for t in (r.get("test_command") or "").split()[:1]}
    out = ["Repos:"] + [f"  - {r.get('path', r['name'])}: {r.get('description') or ''}".rstrip(": ") for r in repos]
    out += ["", "You also need:"]
    if tokens & {"python", "python-uv", "uv"} or "db" in enabled:
        out.append("  - uv (https://docs.astral.sh/uv/): Python repos and the database tools run through it")
    if tokens & {"node", "npm", "react", "typescript", "vite", "react-vite-ts"}:
        out.append("  - Node.js with npm, for the frontend repos")
    if tokens & {"docker", "docker-compose"}:
        out.append("  - Docker with the Compose plugin (docker compose), for the local stack")
    out.append("  - the Claude Code CLI: claude (https://claude.com/claude-code)")

    home = layout(cfg)["home"]
    steps = [f"cd into the project dir (<parent_dir>/{dir_name}/ unless you passed another dir_name).",
             "Run: claude   then type: /angon-init\n"
             "It finds the project config. Choose \"regenerate as-is\", unless you want to change a personal\n"
             "setting such as the context window."
             + (f"\nIt links tasks/, notes/ and docs/ into {home.get('path', home['name'])}/." if home else "")
             + ("\nIt also creates each repo's .env from its .env.example (dev-only defaults for the local stack)."
                if "env" in enabled else "")]
    repo_secrets, system = env_handover(cfg, enabled, project_dir)
    if repo_secrets:
        steps.append("Fill in the values that have no local default. Get them from the project owner through a\n"
                     "secure channel (never chat, mail or a repo) and write them into the repo's .env yourself:\n"
                     + "\n".join(f"  {path}/.env: {', '.join(n)}" for path, n in repo_secrets.items()))
    if system:
        steps.append("Remote resources (QA/staging databases, external APIs) come from your system env. Get the\n"
                     "values from the project owner through a secure channel and export them in ~/.bashrc:\n"
                     + "\n".join(f"  export {n}=..." for n in system)
                     + "\nThen open a new terminal, so Claude Code starts with them.")
    if "env" in enabled and not repo_secrets and not system:
        steps.append("Env: every variable has a local default, so there is nothing to fill in for the local\n"
                     "stack. Each repo's .env is private: never commit, share or paste it.")
    steps.append("Restart Claude (exit, then claude again in the project dir). The generated agents, skills and\n"
                 "hooks load only at session start.")
    if "ops" in enabled:
        steps.append("Start the local stack: make up (or ask Claude: /angon-ops). make status shows what runs.\n"
                     "If make says \"not configured yet\", run /angon-ops-setup in Claude first.")
    if "maps" in enabled:
        steps.append("Build the code index (code orientation for the agents, generated per developer):\n"
                     "python3 .claude/angon/bin/code_index.py build"
                     + (".\nWith the database running, also /angon-update-db-map all." if "db" in enabled else "."))
    if "tasks" in enabled:
        steps.append("Start working: ask Claude \"what is the next task?\", then \"ok, do it\".")
    out += ["", "Steps:"]
    for i, step in enumerate(steps, 1):
        first, *rest = step.split("\n")
        out += [f"  {i}. {first}"] + [f"     {line}" for line in rest]
    out += ["", "If something goes wrong:",
            "  - a specialist agent is \"not found\": restart Claude after /angon-init."]
    if "db" in enabled:
        out += ["  - dbmcp says \"looks like a compose service name\" or \"nothing accepts connections\": the",
                "    local database URL in the owner repo's .env must be the host-side one (localhost + the",
                "    published port), and the database container must be running."]
    out += ["  - Claude logs tooling friction in notes/angon_feedback.md; pass useful entries to the project owner."]
    return "\n".join(out)


def tooling_ref(warnings):
    """The angon_tooling ref the setup script should clone: '' (the remote default branch) when HEAD is on
    it, the current branch when HEAD is only on that pushed branch; a warning when HEAD is not pushed."""
    remote = git_out(TOOLING_ROOT, "branch", "-r", "--contains", "HEAD", "--format=%(refname:short)").split()
    default = git_out(TOOLING_ROOT, "symbolic-ref", "--short", "refs/remotes/origin/HEAD") or "origin/main"
    branch = git_out(TOOLING_ROOT, "branch", "--show-current")
    if default in remote:
        return ""
    if branch and f"origin/{branch}" in remote:
        warnings.append(f"angon_tooling: this project is rendered from branch {branch}, not "
                        f"{default.split('/', 1)[-1]}; the script pins it (merge it to drop the pin)")
        return branch
    warnings.append(f"angon_tooling: HEAD {git_out(TOOLING_ROOT, 'rev-parse', '--short', 'HEAD')} is not pushed: "
                    f"the teammate would get an older tooling than this project is rendered with. Push it first")
    return branch if branch and f"origin/{branch}" in git_out(TOOLING_ROOT, "branch", "-r",
                                                            "--format=%(refname:short)").split() else ""


def git_origin(path, warnings):
    url = subprocess.run(["git", "-C", str(path), "remote", "get-url", "origin"],
                         capture_output=True, text=True).stdout.strip()
    if url and (url.startswith(("/", ".", "file:")) or Path(url).exists()):
        warnings.append(f"{path.name}: origin is a local path ({url}); other machines cannot clone it")
    return url


def cmd_export_setup(args):
    import shlex
    project_dir = Path(args.project_dir).resolve()
    use_local_overlay(project_dir)
    cfg = load_config(project_dir)
    _, _, enabled = plan_outputs(cfg, project_dir)  # the config must be valid before it is shared
    warnings = []
    tooling_url = args.tooling_url or git_origin(TOOLING_ROOT, warnings)
    if not tooling_url:
        die("angon_tooling has no 'origin' remote: push it somewhere shareable, or pass --tooling-url")
    default_base = cfg.get("conventions", {}).get("base_branch", "main")
    repos, missing = [], []
    for r in cfg["repos"]:
        path = r.get("path", r["name"])
        url = git_origin(project_dir / path, warnings) if (project_dir / path / ".git").exists() else ""
        if url:
            repos.append((path, url, r.get("base_branch") or default_base))
        else:
            missing.append(path)
    if missing and not args.allow_missing:
        die(f"repos without an 'origin' remote: {', '.join(missing)}; push them first "
            f"(or --allow-missing to leave them out of the script)")
    warnings += [f"{m}: no origin remote, left out of the script" for m in missing]

    slug = re.sub(r"[^a-z0-9]+", "_", cfg["project_name"].lower()).strip("_") or "project"
    dir_name = re.sub(r"[^A-Za-z0-9._-]+", "-", cfg["project_name"]).strip("-") or slug
    script = f"setup_{slug}.sh"
    out = Path(args.out) if args.out else project_dir / script
    text = SETUP_TEMPLATE.read_text()
    ref = tooling_ref(warnings)
    for key, value in {
        "@PROJECT@": cfg["project_name"].replace('"', "'"),
        "@DATE@": dt.date.today().isoformat(),
        "@SCRIPT@": script,
        "@GUIDE@": setup_guide(cfg, enabled, project_dir, dir_name),
        "@DIR_NAME@": dir_name,
        "@TOOLING_URL@": tooling_url.replace('"', "").replace("$", ""),
        "@TOOLING_REF@": ref,
        "@REPOS@": "\n".join("  " + shlex.quote("|".join(e)) for e in repos),
        "@CONFIG@": json.dumps(cfg, indent=2, ensure_ascii=False),
        "@TOOLING_COMMIT@": tooling_state()[0] or "unknown",
        "@CONFIG_SHA@": hashlib.sha256((project_dir / CONFIG_REL).read_bytes()).hexdigest()[:12],
    }.items():
        text = text.replace(key, value)
    overlay, n_overlay = [], 0
    if LOCAL_ROOT:
        for f in sorted(p for p in LOCAL_ROOT.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
            rel = f"{LOCAL_DIR}/{f.relative_to(LOCAL_ROOT)}"
            try:
                content = f.read_text()
            except UnicodeDecodeError:
                warnings.append(f"{rel}: binary file, not included in the script")
                continue
            n_overlay += 1
            tag = f"ANGON_LOCAL_{n_overlay}_END"
            overlay += [f"if [ ! -f {shlex.quote(rel)} ]; then",
                        f"  mkdir -p {shlex.quote(str(Path(rel).parent))}",
                        f"  cat > {shlex.quote(rel)} <<'{tag}'", content.rstrip("\n"), tag]
            if f.stat().st_mode & 0o111:
                overlay.append(f"  chmod +x {shlex.quote(rel)}")
            overlay += [f'  echo "  + {rel}"', "fi"]
    text = text.replace("@LOCAL_OVERLAY@", "\n".join(overlay) or "# (none)")
    out.write_text(text)
    out.chmod(0o755)
    print(f"wrote {out}")
    print(f"  angon_tooling: {tooling_url}" + (f" (ref {ref})" if ref else ""))
    for path, url, base in repos:
        print(f"  {path}: {url} ({base})")
    if n_overlay:
        print(f"  {LOCAL_DIR}/: {n_overlay} file(s) included")
    repo_secrets, system = env_handover(cfg, enabled, project_dir)
    if repo_secrets or system:
        print("  values to hand over (names only): "
              + ", ".join([f"{p}/.env: {len(n)}" for p, n in repo_secrets.items()]
                          + ([f"system env: {len(system)}"] if system else [])))
    for w in warnings:
        print(f"warning: {w}")


def cmd_discover(args):
    project_dir = Path(args.project_dir).resolve()
    use_local_overlay(project_dir)
    profiles = load_profiles()
    repos, other = [], []
    for d in sorted(p for p in project_dir.iterdir() if p.is_dir() and not p.name.startswith(".")):
        if d.resolve() == TOOLING_ROOT.resolve() or (d.name in NON_REPO_DIRS and not (d / ".git").exists()):
            continue
        if (d / ".git").exists():
            stack = detect_stack(d)
            is_empty = not any(p for p in d.iterdir() if p.name != ".git")
            subs = {sub.name: stack_markers(sub) for sub in subprojects(d)}
            repos.append({"name": d.name, "path": d.name, "empty": is_empty, "stack": stack,
                          "suggested_profiles": suggest_profiles(stack, profiles),
                          "has_tests_dir": (d / "tests").is_dir() or any((d / n / "tests").is_dir() for n in subs),
                          "spec": spec_scan(d),
                          **({"subprojects": subs} if subs else {})})
            if args.deep and not is_empty:
                repos[-1]["deep"] = deep_scan(d)
        else:
            other.append(d.name)
    config_exists = (project_dir / CONFIG_REL).exists()
    descriptions = description_candidates(project_dir)
    proposal = {}
    if args.deep:
        found, skipped = contract_proposal({r["name"]: project_dir / r["path"] for r in repos if not r["empty"]})
        proposal = {**({"contracts": found} if found else {}), **({"contracts_skipped": skipped} if skipped else {})}
    print(json.dumps({
        "project_dir": str(project_dir),
        "tooling_root": str(TOOLING_ROOT),
        "config_exists": config_exists,
        "suggested_mode": suggest_mode(config_exists, repos, descriptions),
        "description_candidates": descriptions,
        "repos": repos,
        "non_repo_dirs": other,
        "available_profiles": {n: p["description"] for n, p in profiles.items()},
        "available_modules": {n: component_meta(n).get("description", "")
                              for n in available_components()},
        "local_overlay": str(LOCAL_ROOT.relative_to(project_dir)) if LOCAL_ROOT else None,
        **proposal,
    }, indent=2))


def main():
    ap = argparse.ArgumentParser(prog="angon", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project-dir", default=str(default_project_dir()),
                    help="project_dir to operate on (default: parent of angon_tooling)")
    ap.add_argument("--version", action="version", version=tooling_version())
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("bootstrap", help="install the init-phase skills only")
    b.add_argument("--force", action="store_true")
    dsc = sub.add_parser("discover", help="print repos/stacks/modules as JSON")
    dsc.add_argument("--deep", action="store_true",
                     help="also infer conventions per repo (commits, branches, commands, docs, DB, size) and propose a "
                     "contract registry from files copied across repos")
    e = sub.add_parser("export-setup", help="write a shareable setup_<project>.sh that recreates this project_dir")
    e.add_argument("--out", help="output path (default: <project_dir>/setup_<project>.sh)")
    e.add_argument("--tooling-url", help="clone angon_tooling from here (default: its origin remote)")
    e.add_argument("--allow-missing", action="store_true", help="leave out repos that have no origin remote")
    a = sub.add_parser("apply-config", help="validate a config draft and install it as .claude/angon.config.json")
    a.add_argument("draft")
    r = sub.add_parser("render", help="(re)generate the instance from angon.config.json")
    r.add_argument("--dry-run", action="store_true")
    r.add_argument("--adopt", action="store_true", help="back up and take over pre-existing files")
    args = ap.parse_args()
    {"bootstrap": cmd_bootstrap, "discover": cmd_discover, "render": cmd_render,
     "apply-config": cmd_apply_config, "export-setup": cmd_export_setup}[args.cmd](args)


if __name__ == "__main__":
    main()
