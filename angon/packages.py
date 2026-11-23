"""packages.json (ADR 0021): named groups of components (packages) and named groups of packages (presets).

Config sugar only: the config's `packages` expand here to a set of components; everything downstream works on
components. Pure functions over the parsed file, stdlib only."""
import re

KEYS = ("packages", "presets")
NAME_RE = re.compile(r"^[a-z][a-z0-9-]{0,30}$")


def validate(data, requires):
    """Every finding in `data` (parsed packages.json); requires = {upstream component: its requires}."""
    if not isinstance(data, dict):
        return ["packages.json must be an object {packages, presets}"]
    bad = [f"unknown key '{k}'" for k in data if k not in KEYS]
    pkgs, presets = data.get("packages"), data.get("presets")
    if not isinstance(pkgs, dict) or not isinstance(presets, dict):
        return bad + ["packages and presets must be maps"]
    owner = {}
    for kind, items, member in (("package", pkgs, "components"), ("preset", presets, "packages")):
        for name, spec in items.items():
            if not NAME_RE.match(name):
                bad.append(f"{kind} name '{name}' must match {NAME_RE.pattern}")
            if not isinstance(spec, dict):
                bad.append(f"{kind} '{name}' must be an object {{description, {member}}}")
                continue
            bad += [f"{kind} '{name}': unknown key '{k}'" for k in spec if k not in ("description", member)]
            if not isinstance(spec.get("description"), str):
                bad.append(f"{kind} '{name}': description must be a string")
            names = spec.get(member)
            if not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names):
                bad.append(f"{kind} '{name}': {member} must be a non-empty list of names")
                continue
            if kind == "package":
                for c in names:
                    if c == "core":
                        bad.append(f"package '{name}': 'core' is always on: it is in no package")
                    elif c not in requires:
                        bad.append(f"package '{name}': unknown component '{c}'")
                    else:
                        owner.setdefault(c, []).append(name)
            else:
                bad += [f"preset '{name}': unknown package '{p}'" for p in names if p not in pkgs]
    bad += [f"'{n}' is both a package and a preset" for n in pkgs if n in presets]
    bad += [f"component '{c}' is in {len(o)} packages: {', '.join(o)}" for c, o in owner.items() if len(o) > 1]
    bad += [f"component '{c}' is in no package" for c in requires if c != "core" and c not in owner]
    if not bad:
        flat = order(data)
        for i, c in enumerate(flat):
            bad += [f"component '{c}' requires '{r}', which comes later in packages.json (declare it first)"
                    for r in requires[c] if r in flat[i + 1:]]
    return bad


def order(data):
    """Every packaged component in declaration order: the canonical render order (ADR 0021)."""
    return [c for spec in data["packages"].values() for c in spec["components"]]


def expand(data, names):
    """(set of components, unknown names) for config `packages`: preset names expand to packages first."""
    out, unknown = set(), []
    for name in names:
        if name in data["presets"]:
            pkgs = data["presets"][name]["packages"]
        elif name in data["packages"]:
            pkgs = [name]
        else:
            unknown.append(name)
            continue
        for p in pkgs:
            out.update(data["packages"][p]["components"])
    return out, unknown


def needs(data, requires):
    """{package: sorted components its components require outside it, transitively, without core}."""
    def closure(names):
        seen, todo = set(), list(names)
        while todo:
            for r in requires.get(todo.pop(), []):
                if r not in seen:
                    seen.add(r)
                    todo.append(r)
        return seen

    return {name: sorted(closure(spec["components"]) - set(spec["components"]) - {"core"})
            for name, spec in data["packages"].items()}


def owner(data):
    """{component: the package it is in}."""
    return {c: name for name, spec in data["packages"].items() for c in spec["components"]}


def dependents(data, needs, selected, name):
    """The selected packages other than `name` that need a component of `name`, in packages.json order."""
    mine = set(data["packages"][name]["components"])
    return [p for p in data["packages"] if p in selected and p != name and mine & set(needs[p])]


def missing(data, needs, selected):
    """{selected package: the packages it needs that are not selected, packages.json order}; only non-empty ones."""
    own = owner(data)
    out = {}
    for p in data["packages"]:
        if p in selected:
            lack = {own[c] for c in needs[p]} - set(selected)
            if lack:
                out[p] = [q for q in data["packages"] if q in lack]
    return out
