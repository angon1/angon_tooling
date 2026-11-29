"""`angon.py init-step` (ADR 0023): what /angon-init does next. Reads the config draft when it exists, else the
config, and prints the mode (start | adopt | init | complete) and the required keys still missing, per enabled
component. An incomplete config is copied as written into the draft, where Claude writes the answers;
apply-config installs it."""
import json
from pathlib import Path

from angon import options
from angon.config import wizard
from angon.config.base import CONFIG_REL, DRAFT_REL
from angon.config.discover import description_candidates, scan_repos, suggest_mode
from angon.config.load import load_config
from angon.render.context import load_stacks
from angon.render.overlay import load_options, load_packages, use_local_overlay


def missing_keys(raw, data):
    """The asked options.json items of the enabled components that the raw config (as written) lacks."""
    enabled = wizard.components_on(data, raw.get("packages", []), raw) | {"core"}
    return options.missing(raw, load_options(data), enabled, data)


def init_step(project_dir):
    """{"config": the file read (relative), "mode", "missing": [options.json items]}; writes the draft when the
    mode is not complete and there is none."""
    use_local_overlay(project_dir)
    data = load_packages()
    config, draft = project_dir / CONFIG_REL, project_dir / DRAFT_REL
    found = scan_repos(project_dir, load_stacks())[0]
    path = draft if draft.exists() else config if config.exists() else None
    if path:
        load_config(project_dir, path, partial=True)  # exits with the message on an old schema or a bad value
        raw = json.loads(path.read_text())
    else:
        raw = wizard.skeleton(project_dir, [wizard.repo_copy(r) for r in found if not r["empty"]])
    facts = bool(raw.get("project_description")) or any(r.get("description") for r in raw.get("repos") or [])
    mode = suggest_mode(config.exists() or facts, found, description_candidates(project_dir))
    missing = missing_keys(raw, data)
    if mode == "init" and not missing:
        mode = "complete"
    if mode != "complete" and not draft.exists():
        wizard.write_draft(draft, raw)  # the config as written (no defaults filled), or the skeleton
        path = draft
    return {"config": str(path.relative_to(project_dir)), "mode": mode, "missing": missing}


def cmd_init_step(args):
    print(json.dumps(init_step(Path(args.project_dir).resolve()), indent=2, ensure_ascii=False))
