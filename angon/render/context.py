"""Template context of a render: the values filled into CLAUDE.md, skills, agents and rules."""
import datetime as dt
import json
import re

from angon.config.base import DEFAULT_COMMIT_FORMAT, GENERATED_NOTE, TOOLING_ROOT, WORK_DIRS, die
from angon.config.load import (DB_COMPONENT_ENVS, GIT_LEVELS, databases, env_access_list, git_level, layout, models,
    repo_alias, system_env)
from angon.render import overlay
from angon.render.githooks import wanted_git_hooks
from angon.render.overlay import component_meta


PROFILES_DIR = TOOLING_ROOT / "profiles"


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
    if overlay.LOCAL_ROOT and (overlay.LOCAL_ROOT / "profiles").is_dir():
        paths.update({p.stem: p for p in (overlay.LOCAL_ROOT / "profiles").glob("*.md")})  # local profiles win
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
