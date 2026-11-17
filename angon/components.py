"""component.json schema (ADR 0011): parse, collect owned files, validate across components."""
import json
from dataclasses import dataclass, field
from pathlib import Path

KINDS = ("managed", "seed")
KEYS = ("description", "requires", "optional_uses", "skills", "renamed", "templates")
CODE_DIRS = {  # convention dirs -> destination under project_dir (ADR 0010)
    "skills": ".claude/skills", "agents": ".claude/agents", "rules": ".claude/rules",
    "bin": ".claude/angon/bin", "hooks": ".claude/angon/hooks",
}


class ComponentError(Exception):
    """Raised with all findings, one per line."""


@dataclass(frozen=True)
class Component:
    name: str
    description: str
    requires: tuple = ()
    optional_uses: tuple = ()
    files: dict = field(default_factory=dict)  # dest -> (kind, src)


def parse_component(name: str, data: dict) -> Component:
    """Check one component.json (types, keys, kinds, dests); files holds the declared templates only."""
    bad = [f"{name}: unknown key '{k}'" for k in data if k not in KEYS]
    if not isinstance(data.get("description"), str):
        bad.append(f"{name}: description must be a string")
    for key in ("requires", "optional_uses"):
        value = data.get(key, [] if key == "optional_uses" else None)
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            bad.append(f"{name}: {key} must be a list of names")
    files = {}
    templates = data.get("templates", {})
    for src, spec in (templates.items() if isinstance(templates, dict) else []):
        dest, kind = (spec.get("dest"), spec.get("kind")) if isinstance(spec, dict) else (None, None)
        if kind not in KINDS:
            bad.append(f"{name}: template '{src}' kind must be one of {', '.join(KINDS)}")
        if not isinstance(dest, str) or dest.startswith("/") or ".." in Path(dest).parts:
            bad.append(f"{name}: template '{src}' dest must be a relative path without '..'")
        else:
            files[dest] = (kind, f"templates/{src}")
    if bad:
        raise ComponentError("\n".join(bad))
    return Component(name, data["description"], tuple(data["requires"]), tuple(data.get("optional_uses", [])), files)


def owned_files(root: Path, comp: Component) -> tuple[dict, list]:
    """(comp.files + files of the convention dirs under root, findings for declared templates missing on disk)."""
    files = dict(comp.files)
    findings = [f"{comp.name}: template '{src}' not found" for _, src in comp.files.values() if not (root / src).is_file()]
    for entry, dest in CODE_DIRS.items():
        base = root / entry
        for path in sorted(base.rglob("*")) if base.is_dir() else []:
            if path.is_file() and "__pycache__" not in path.parts:
                rel = path.relative_to(base).as_posix()
                files[f"{dest}/{rel}"] = ("managed", f"{entry}/{rel}")
    return files, findings


def validate(components: dict) -> list:
    """Cross-component findings: unknown or self names, requires/optional_uses overlap, requires cycles, double owners."""
    out = []
    for name, c in components.items():
        for key in ("requires", "optional_uses"):
            out += [f"{name}: unknown {key} '{d}'" for d in getattr(c, key) if d not in components]
        if name in c.requires:
            out.append(f"{name}: requires itself")
        if name in c.optional_uses:
            out.append(f"{name}: optional_uses itself")
        out += [f"{name}: '{d}' is in requires and optional_uses" for d in c.requires if d in c.optional_uses]
    done = set()

    def walk(name, chain):
        if name in chain:
            out.append("requires cycle: " + " -> ".join(chain[chain.index(name):] + (name,)))
        elif name in components and name not in done:
            for dep in components[name].requires:
                if dep != name:
                    walk(dep, chain + (name,))
            done.add(name)

    for name in components:
        walk(name, ())
    owners = {}
    for name, c in components.items():
        for dest in c.files:
            owners.setdefault(dest, []).append(name)
    out += [f"file owned by two components: {d} ({', '.join(o)})" for d, o in owners.items() if len(o) > 1]
    return out


def load_dir(root: Path, filename: str = "component.json") -> dict:
    """Load <root>/<name>/<filename> for every component, add owned files, validate; ComponentError on any finding."""
    comps, findings = {}, []
    for path in sorted(Path(root).glob(f"*/{filename}")):
        name = path.parent.name
        try:
            c = parse_component(name, json.loads(path.read_text()))
        except ComponentError as e:
            findings.append(str(e))
            continue
        files, missing = owned_files(path.parent, c)
        findings += missing
        comps[name] = Component(name, c.description, c.requires, c.optional_uses, files)
    findings += validate(comps)
    if findings:
        raise ComponentError("\n".join(findings))
    return comps
