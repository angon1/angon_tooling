"""The render, apply-config and bootstrap commands."""
import datetime as dt
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from angon.config.base import (COMPONENTS_DIR, CONFIG_REL, DRAFT_REL, LOCAL_DIR, MANIFEST_REL, TOOLING_ROOT, WORK_DIRS,
    die, tooling_state, tooling_version)
from angon.config.discover import repo_claude_warning
from angon.config.load import claude_md_words_soft_limit, layout, load_config, team
from angon import options
from angon.overlay import overlay_digest
from angon.render import overlay
from angon.render.githooks import git_hooks, inside_project
from angon.render.overlay import (available_components, component_meta, load_options, load_packages, local_overrides,
    outdated_overrides, rename_warnings, use_local_overlay)
from angon.render.plan import claude_md_soft_limit_warning, expand_repos, plan_outputs
from angon.render.state import STATE_REL, prune_state
from angon.render.team import team_checkout


# needed before the first render, so bootstrap installs them (all live in components/core/skills/)
INIT_SKILLS = ("angon-init", "angon-start", "angon-adopt")


def layout_links(cfg, project_dir, dry_run):
    """Make project_dir/<dir> a symlink into its place: tasks/ and notes/ into the team repo (ADR 0031) when `team` is
    set, else into layout.home like docs/; without either a plain dir. Never moves content: a non-empty real dir or a
    foreign link in the way stops render before anything changes (also before the team clone). Returns
    (actions, warnings)."""
    lay, tm = layout(cfg), team(cfg)
    repo_path = lay["home"].get("path", lay["home"]["name"]) if lay["home"] else None
    if repo_path and not (project_dir / repo_path).is_dir():
        die(f"layout.home: the repo {repo_path}/ is missing — clone it first")
    targets = {d: Path(tm["path"]) / d for d in ("tasks", "notes")} if tm else {}
    if repo_path:
        targets = {d: targets.get(d, Path(repo_path) / lay["dirs"][d]) for d in WORK_DIRS}
    hint = ("; to bring it into the team repo: python3 .claude/angon/bin/tasks.py team init (the first developer), "
            "or tasks.py team join (joining a team, with no task dirs in tasks/)") if tm else ""
    todo = [d for d, target in targets.items()
            if link_needed(project_dir, d, target, hint if d in ("tasks", "notes") else "")]
    actions, warnings = team_checkout(tm, lay["status_page"], project_dir, dry_run) if tm else ([], [])
    for d in WORK_DIRS:
        link = project_dir / d
        if d not in targets:
            if d != "docs" and not dry_run:
                link.mkdir(exist_ok=True)
            continue
        if d not in todo:
            continue
        actions.append(f"@ {d} -> {targets[d]} (layout symlink)")
        if not dry_run:
            if link.is_dir():
                link.rmdir()  # empty: link_needed refused a dir with content
            (project_dir / targets[d]).mkdir(parents=True, exist_ok=True)
            link.symlink_to(targets[d])
    for d in WORK_DIRS if repo_path else ():
        if tm and d in ("tasks", "notes"):
            continue  # it lives in the team repo
        ignored = subprocess.run(["git", "-C", str(project_dir / repo_path), "check-ignore", "-q", lay["dirs"][d]],
                                 capture_output=True).returncode == 0
        if d in lay["tracked"] and ignored:
            warnings.append(f"{d}/ is configured as tracked, but {repo_path}/.gitignore ignores {lay['dirs'][d]}")
        if d not in lay["tracked"] and not ignored:
            warnings.append(f"{d}/ is private, but {repo_path} does not ignore {lay['dirs'][d]}/: add it to "
                            f"{repo_path}/.gitignore")
    return actions, warnings


def link_needed(project_dir, d, target, hint=""):
    """True when project_dir/<d> still has to become a link to target; stops render on a foreign link or a real dir
    with content in the way (`hint` is appended to that message)."""
    link = project_dir / d
    if link.is_symlink():
        if (project_dir / os.readlink(link)).resolve() == (project_dir / target).resolve():
            return False
        die(f"{d} is a symlink to {os.readlink(link)}, but layout says {target}; remove the link (it holds "
            f"no data) and re-render")
    if link.exists() and not (link.is_dir() and not any(link.iterdir())):
        die(f"{d}/ is a real dir with content, but layout puts it in {target}/. Move its content there "
            f"yourself (nothing is moved automatically), remove {d}/, then re-render{hint}")
    return True


def remove_generated(project_dir, rel):
    """Delete a generated file, the bytecode of a removed script, and the parent dirs this leaves empty (up to
    project_dir)."""
    target = project_dir / rel
    target.unlink()
    if target.suffix == ".py":  # the bytecode of a removed script would keep its dir alive (ADR 0022)
        for pyc in (target.parent / "__pycache__").glob(f"{target.stem}.*.pyc"):
            pyc.unlink()
        pycache = target.parent / "__pycache__"
        if pycache.is_dir() and not any(pycache.iterdir()):
            pycache.rmdir()
    parent = target.parent
    while parent != project_dir and parent.exists() and not any(parent.iterdir()):
        parent.rmdir()
        parent = parent.parent


MAP_LEFTOVERS = ("docs/repos", "docs/api-contracts.md", "docs/change-recipes.md")  # dropped by ADR 0014


def cmd_render(args):
    project_dir = Path(args.project_dir).resolve()
    use_local_overlay(project_dir)
    cfg = load_config(project_dir)
    outputs, seeds, enabled = plan_outputs(cfg, project_dir)
    links, link_warnings = layout_links(cfg, project_dir, args.dry_run)

    manifest_path = project_dir / MANIFEST_REL
    old, old_hooks, outside, old_enabled, old_manifest = set(), [], [], None, {}
    if manifest_path.exists():
        old_manifest = json.loads(manifest_path.read_text())
        old_enabled = old_manifest.get("components")  # absent (older manifest, bootstrap): no change line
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
        if (project_dir / rel).exists() and not args.dry_run:
            remove_generated(project_dir, rel)

    hook_repos, hook_actions, hook_warnings = git_hooks(cfg, enabled, project_dir, old_hooks, args.dry_run)
    state_removed = prune_state(project_dir / STATE_REL, [p for n in enabled for p in component_meta(n).get("state", [])],
                                dry_run=args.dry_run)

    seeded = [rel for rel in sorted(seeds) if not (project_dir / rel).exists()]
    kept_seeds = []  # seeds of the components this render disables: project-owned, never deleted (ADR 0022)
    for name in sorted((set(old_enabled or []) - set(enabled)) & set(available_components())):  # a gone one: no seeds
        for spec in component_meta(name).get("templates", {}).values():
            if spec["kind"] == "seed":
                kept_seeds += [(dest, name) for dest in expand_repos(spec["dest"], cfg) if (project_dir / dest).exists()]
    renames = {}
    for name in enabled:
        renames.update(component_meta(name).get("renamed", {}))
    warnings = rename_warnings(project_dir, [Path(r) for r in removed], outputs, renames)
    warnings += [f"manifest entry {p} is outside project_dir: ignored" for p in outside]
    budget = claude_md_soft_limit_warning(outputs[Path("CLAUDE.md")][0].decode(), claude_md_words_soft_limit(cfg))
    if budget:
        warnings.append(budget)
    repo_paths = dict.fromkeys(r.get("path", r["name"]) for r in cfg["repos"])
    warnings += [w for w in (repo_claude_warning(project_dir / p, p) for p in repo_paths) if w]
    if (cfg.get("specialists") or {}).get("model"):
        warnings.append("specialists.model is the old key: move it to models.specialists (models also sets the "
                        "coordinator and helper models)")
    overrides = local_overrides()
    old_overrides = (json.loads(manifest_path.read_text()).get("local_overrides") or {}
                     if manifest_path.exists() else {})
    warnings += [f"{LOCAL_DIR}/{rel} overrides an upstream file that changed since the override was made: compare "
                 f"and merge (or delete the override if upstream now covers it)" for rel in outdated_overrides(old_overrides)]
    warnings += [f"{LOCAL_DIR}/{rel}: upstream removed this file, so it now renders as a project file: delete it "
                 f"unless you keep it on purpose" for rel in old_overrides
                 if overlay.LOCAL_ROOT and (overlay.LOCAL_ROOT / rel).is_file() and not (TOOLING_ROOT / rel).is_file()]
    if not args.dry_run:
        for rel in seeded:
            (project_dir / rel).parent.mkdir(parents=True, exist_ok=True)
            (project_dir / rel).write_bytes(seeds[rel])
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        commit, dirty = tooling_state()
        rendered_at = dt.datetime.now().isoformat(timespec="seconds")
        first = "rendered_at" not in old_manifest  # no manifest or bootstrap's: this is the first render
        manifest_path.write_text(json.dumps({
            "rendered_at": rendered_at,
            # S6 timings for the feedback export: bootstrap writes installed_at, render carries both over
            "installed_at": old_manifest.get("installed_at", rendered_at if not old_manifest else None),
            "first_rendered_at": rendered_at if first else old_manifest.get("first_rendered_at"),
            "tooling_root": str(TOOLING_ROOT),
            "components": enabled,
            "tooling_version": tooling_version(),
            "tooling_commit": commit,
            "tooling_dirty": dirty,
            "config_sha256": hashlib.sha256((project_dir / CONFIG_REL).read_bytes()).hexdigest(),
            "local_overlay_sha256": overlay_digest(overlay.LOCAL_ROOT) if overlay.LOCAL_ROOT else None,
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
    print(f"{prefix}components: {', '.join(enabled)}")
    if old_enabled is not None and set(old_enabled) != set(enabled):
        delta = [f"+{n}" for n in enabled if n not in old_enabled] + [f"-{n}" for n in sorted(old_enabled)
                                                                       if n not in enabled]
        print(f"{prefix}components changed: {', '.join(delta)}")  # presets and packages are live (ADR 0021)
    print(f"{prefix}{len(changed)} written/updated, {len(removed)} removed, {len(outputs) - len(changed)} unchanged")
    for rel in changed:
        print(f"  + {rel}")
    for rel in removed:
        print(f"  - {rel}")
    for rel in seeded:
        print(f"  * {rel} (seeded — project-owned from now on)")
    for dest, name in kept_seeds:
        print(f"  kept (project-owned): {dest} — seeded by {name}")
    if state_removed:
        print(f"{prefix}state: {len(state_removed)} removed (files no enabled component declares, files older than "
              f"7 days)")
    for link in links:
        print(f"  {link}")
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


def validate_config(project_dir, path):
    """Validate the config at `path` as apply-config does (schema, unknown keys, components, repos, databases,
    templates); dies with the first error. Returns (cfg, outputs, enabled components). Writes nothing."""
    use_local_overlay(project_dir)
    cfg = load_config(project_dir, path)
    unknown = options.unknown_keys(json.loads(path.read_text()), load_options(load_packages()))
    if unknown:
        die(f"unknown config keys: {', '.join(unknown)} (the known keys: angon_tooling/options.json)")
    outputs, _, enabled = plan_outputs(cfg, project_dir)
    return cfg, outputs, enabled


def cmd_apply_config(args):
    project_dir = Path(args.project_dir).resolve()
    draft = Path(args.draft)
    draft = draft if draft.is_absolute() else Path.cwd() / draft
    cfg, outputs, enabled = validate_config(project_dir, draft)
    target = project_dir / CONFIG_REL
    target.parent.mkdir(parents=True, exist_ok=True)
    old = target.read_text() if target.exists() else None
    new = json.dumps(json.loads(draft.read_text()), indent=2, ensure_ascii=False) + "\n"  # as written, no defaults
    target.write_text(new)
    state = "unchanged" if old == new else ("updated" if old else "created")
    print(f"{CONFIG_REL} {state} from {os.path.relpath(draft, project_dir)} "
          f"(valid: {len(enabled)} components (packages: {', '.join(cfg['packages']) or 'none'}), "
          f"{len(cfg['repos'])} repos, {len(outputs)} files to render)")
    if draft.resolve() == (project_dir / DRAFT_REL).resolve():  # a kept draft would shadow later config changes
        draft.unlink()
        print(f"removed {DRAFT_REL} (applied)")
    print("next: python3 angon_tooling/scripts/angon.py render")


def cmd_bootstrap(args):
    project_dir = Path(args.project_dir).resolve()
    dests = [project_dir / ".claude/skills" / name for name in INIT_SKILLS]
    existing = [d for d in dests if d.exists()]
    if existing and not args.force:
        answers = (project_dir / CONFIG_REL).exists() or (project_dir / DRAFT_REL).exists()
        die(f"{existing[0].relative_to(project_dir)} already exists: "
            + ("change your answers with install.sh --reconfigure, or reinstall the init skills with --force"
               if answers else "reinstall the init skills and answer the questions again with install.sh --force"))
    if args.check:  # install.sh: the precondition before the wizard's questions, nothing written
        return
    for name, dest in zip(INIT_SKILLS, dests):
        shutil.copytree(COMPONENTS_DIR / "core/skills" / name, dest, dirs_exist_ok=True)
    # record the files so the first render owns them instead of reporting a conflict
    manifest_path = project_dir / MANIFEST_REL
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {
        "bootstrap": True, "installed_at": dt.datetime.now().isoformat(timespec="seconds")}
    if manifest.get("bootstrap"):
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        files = sorted(str(p.relative_to(project_dir)) for d in dests for p in d.rglob("*") if p.is_file())
        manifest.update(files=files)
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    print("installed " + ", ".join(str(d.relative_to(project_dir)) for d in dests))
    print("next: 1) `claude` here  2) /angon-init  3) restart claude  4) /angon-next or /angon-plan-tasks")
