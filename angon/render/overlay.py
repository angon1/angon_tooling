"""Components and the project's angon_local/ overlay over them (`LOCAL_ROOT`, set by `use_local_overlay`)."""
import hashlib
import json
from pathlib import Path

from angon import options, packages
from angon.components import ComponentError, load_merged
from angon.config.base import COMPONENTS_DIR, LOCAL_DIR, TOOLING_ROOT, die


LOCAL_ROOT = None          # set by use_local_overlay(); None = no overlay
PACKAGES_FILE = TOOLING_ROOT / "packages.json"  # ADR 0021: upstream only, never overlaid
OPTIONS_FILE = TOOLING_ROOT / "options.json"  # ADR 0023: upstream only, never overlaid


def use_local_overlay(project_dir):
    """Activate project_dir/angon_local/ (same layout as angon_tooling: components/<name>/..., stacks/*.md).
    A local file replaces the upstream file at the same path; new files and whole new components are added."""
    global LOCAL_ROOT
    root = Path(project_dir) / LOCAL_DIR
    LOCAL_ROOT = root if root.is_dir() else None
    if LOCAL_ROOT and (root / "modules").is_dir():
        die(f"{LOCAL_DIR}/modules/ is the old layout (angon_tooling 0.6.0 and earlier): move it to {LOCAL_DIR}/components/ "
            f"and rename each module.json to component.json (CHANGELOG \"Migration from 0.6.0\"), then re-render")
    if LOCAL_ROOT and (root / "profiles").is_dir():
        die(f"{LOCAL_DIR}/profiles/ is the old layout (angon_tooling 0.6.0 and earlier): move it to {LOCAL_DIR}/stacks/ "
            f"and rename stack_tokens to tech_tokens in each file (CHANGELOG \"Migration from 0.6.0\"), then re-render")
    for old in sorted(root.glob("components/*/module.json")) if LOCAL_ROOT else []:
        die(f"{old.relative_to(project_dir)}: rename it to component.json (CHANGELOG \"Migration from 0.6.0\")")
    for old in sorted(p for d in ("seed", "root") for p in root.glob(f"components/*/{d}")) if LOCAL_ROOT else []:
        die(f"{old.relative_to(project_dir)}/ is the old layout: move its files into templates/ of the component and "
            f"declare each in component.json \"templates\" (kind seed or managed; CHANGELOG \"Migration from 0.6.0\")")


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


def outdated_overrides(old_overrides):
    """The overlay paths whose upstream file changed since the last render (`old_overrides`: the manifest's
    `local_overrides`). Needs use_local_overlay first."""
    return [rel for rel, sha in local_overrides().items() if rel in old_overrides and old_overrides[rel] != sha]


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


def load_packages():
    """The validated packages.json (ADR 0021); every finding in one error."""
    data = json.loads(PACKAGES_FILE.read_text())
    requires = {p.parent.name: json.loads(p.read_text()).get("requires", [])
                for p in sorted(COMPONENTS_DIR.glob("*/component.json"))}
    findings = packages.validate(data, requires)
    if findings:
        die(f"{PACKAGES_FILE.name} is invalid:\n  " + "\n  ".join(findings))
    return data


def load_options(packages_data):
    """The validated options.json (ADR 0023); every finding in one error."""
    data = json.loads(OPTIONS_FILE.read_text())
    findings = options.validate(data, available_components(), packages_data)
    if findings:
        die(f"{OPTIONS_FILE.name} is invalid:\n  " + "\n  ".join(findings))
    return data


def selected_components(cfg, data):
    """The set the config asks for: config `packages` (presets and packages) expanded, plus `components`."""
    names, unknown = packages.expand(data, cfg["packages"])
    if unknown:
        die(f"unknown package or preset '{unknown[0]}' in packages (packages: {', '.join(data['packages'])}; "
            f"presets: {', '.join(data['presets'])})")
    return names | set(cfg.get("components", []))


def load_components(names, data):
    """[(name, dir, meta)] of `names` plus everything they require, in the canonical order (ADR 0021): core, the
    packaged components in packages.json order, the rest (local components) by name; requires before dependents.
    Only the set counts, so any spelling of the same set renders the same."""
    available = {n: component_dirs(n)[-1] for n in available_components()}
    metas, wanted = {}, set()

    def visit(name, chain=()):
        if name in wanted:
            return
        if name not in available:
            die(f"unknown component '{name}' in components (available: {', '.join(sorted(available))})")
        metas[name] = component_meta(name)
        for dep in metas[name].get("requires", []):
            if dep in chain + (name,):
                die(f"component dependency cycle: {' -> '.join(chain + (name, dep))}")
            visit(dep, chain + (name,))
        wanted.add(name)

    for n in ["core", *sorted(names)]:
        visit(n)
    rank = {n: i for i, n in enumerate(packages.order(data))}
    order, seen = [], set()

    def add(name):
        if name not in seen:
            seen.add(name)
            for dep in metas[name].get("requires", []):
                add(dep)
            order.append((name, available[name], metas[name]))

    for n in ["core", *sorted(wanted - {"core"}, key=lambda n: (n not in rank, rank.get(n, 0), n))]:
        add(n)
    return order
