"""component.json schema (ADR 0011): parse, collect owned files, validate across components."""
import json
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

KINDS = ("managed", "seed")
KEYS = ("description", "requires", "skills", "renamed", "templates")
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
    skills: dict = field(default_factory=dict)
    renamed: dict = field(default_factory=dict)
    files: dict = field(default_factory=dict)  # dest -> (kind, src)


def parse_component(name: str, data: dict) -> Component:
    """Check one component.json (types, keys, kinds, dests); files holds the declared templates only."""
    bad = [f"{name}: unknown key '{k}'" for k in data if k not in KEYS]
    if not isinstance(data.get("description"), str):
        bad.append(f"{name}: description must be a string")
    requires = data.get("requires")
    if not isinstance(requires, list) or not all(isinstance(v, str) for v in requires):
        bad.append(f"{name}: requires must be a list of names")
    for key in ("skills", "renamed"):
        value = data.get(key, {})
        if not isinstance(value, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in value.items()):
            bad.append(f"{name}: {key} must be a map of strings")
    files = {}
    templates = data.get("templates", {})
    if not isinstance(templates, dict) or not all(isinstance(v, dict) for v in templates.values()):
        bad.append(f"{name}: templates must be a map of {{dest, kind}} objects")
        templates = {}
    for src, spec in templates.items():
        dest, kind = spec.get("dest"), spec.get("kind")
        if kind not in KINDS:
            bad.append(f"{name}: template '{src}' kind must be one of {', '.join(KINDS)}")
        path = PurePosixPath(dest) if isinstance(dest, str) else None
        if path is None or str(path) == "." or path.is_absolute() or ".." in path.parts:
            bad.append(f"{name}: template '{src}' dest must be a non-empty relative path without '..'")
            continue
        if str(path) in files:
            bad.append(f"{name}: dest '{path}' is declared twice")
        files[str(path)] = (kind, f"templates/{src}")
    if bad:
        raise ComponentError("\n".join(bad))
    return Component(name, data["description"], tuple(requires), dict(data.get("skills", {})),
                     dict(data.get("renamed", {})), files)


def owned_files(root: Path, comp: Component) -> tuple[dict, list]:
    """(comp.files + files of the convention dirs under root, findings: declared templates missing on disk,
    files under templates/ not declared, a dest owned twice inside the component)."""
    files = dict(comp.files)
    declared = {src for _, src in comp.files.values()}
    findings = [f"{comp.name}: template '{src}' not found" for src in sorted(declared) if not (root / src).is_file()]
    tdir = root / "templates"
    for path in sorted(tdir.rglob("*")) if tdir.is_dir() else []:
        src = path.relative_to(root).as_posix()
        if path.is_file() and "__pycache__" not in path.parts and src not in declared:
            findings.append(f"{comp.name}: template file not declared: {src}")
    for entry, dest in CODE_DIRS.items():
        base = root / entry
        for path in sorted(base.rglob("*")) if base.is_dir() else []:
            if path.is_file() and "__pycache__" not in path.parts:
                rel = path.relative_to(base).as_posix()
                if f"{dest}/{rel}" in files:
                    findings.append(f"{comp.name}: file owned twice: {dest}/{rel}")
                files[f"{dest}/{rel}"] = ("managed", f"{entry}/{rel}")
    return files, findings


def validate(components: dict) -> list:
    """Cross-component findings: unknown or self requires, requires cycles, a dest owned by two components."""
    out = []
    for name, c in components.items():
        out += [f"{name}: unknown requires '{d}'" for d in c.requires if d not in components]
        if name in c.requires:
            out.append(f"{name}: requires itself")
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
        comps[name] = Component(name, c.description, c.requires, c.skills, c.renamed, files)
    findings += validate(comps)
    if findings:
        raise ComponentError("\n".join(findings))
    return comps
