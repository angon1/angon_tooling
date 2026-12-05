"""The instance manifest (`.claude/angon/manifest.json`, written by render): what the instance has enabled."""
import json
from pathlib import Path

MANIFEST_REL = ".claude/angon/manifest.json"  # = angon.config.base.MANIFEST_REL; hooks never import angon.config


def enabled_components(project_dir):
    """The components the last render enabled (resolved, requires included); [] before the first render."""
    path = Path(project_dir) / MANIFEST_REL
    if not path.is_file():
        return []
    return json.loads(path.read_text()).get("components") or []


def instance_version(project_dir):
    """The tooling_version the last render recorded (the instance's version); None before a render or without one."""
    path = Path(project_dir) / MANIFEST_REL
    if not path.is_file():
        return None
    return json.loads(path.read_text()).get("tooling_version") or None
