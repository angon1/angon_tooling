"""options.json (ADR 0023): one entry per user-facing config key with its question, explanation, choices and
default. File order is question order. Pure functions over the parsed file, stdlib only."""

KEYS = ("key", "component", "ask", "question", "why", "choices", "default")
ASK = ("wizard", "init", "advanced")
PACKAGES_CHOICES = "packages.json"  # `choices` built from packages.json, not duplicated


def validate(data, components, packages_data):
    """Every finding in `data` (parsed options.json); components = known component names, packages_data = the
    parsed packages.json (a packages default must name its packages or presets)."""
    if not isinstance(data, dict) or set(data) != {"options"} or not isinstance(data["options"], list):
        return ['options.json must be an object {"options": [...]}']
    bad, seen = [], set()
    for i, entry in enumerate(data["options"]):
        if not isinstance(entry, dict) or not isinstance(entry.get("key"), str):
            bad.append(f"options[{i}] must be an object with a string key")
            continue
        key = entry["key"]
        where = f"option '{key}'"
        bad += [f"{where}: unknown key '{k}'" for k in entry if k not in KEYS]
        if key in seen:
            bad.append(f"{where}: listed twice")
        seen.add(key)
        if entry.get("component") not in components:
            bad.append(f"{where}: unknown component {entry.get('component')!r}")
        ask = entry.get("ask")
        if ask not in ASK:
            bad.append(f"{where}: ask must be one of {', '.join(ASK)}")
        elif ask == "advanced":
            bad += [f"{where}: an advanced entry has no {k}: the code default is the answer"
                    for k in ("question", "why", "default", "choices") if k in entry]
            continue
        else:
            bad += [f"{where}: {k} must be a non-empty string" for k in ("question", "why")
                    if not isinstance(entry.get(k), str) or not entry[k].strip()]
        choices = entry.get("choices")
        if choices == PACKAGES_CHOICES:
            names = set(packages_data["packages"]) | set(packages_data["presets"])
            default = entry.get("default", [])
            if not isinstance(default, list):
                bad.append(f"{where}: default must be a list of package or preset names")
            else:
                bad += [f"{where}: default names an unknown package or preset '{n}'" for n in default if n not in names]
        elif choices is not None:
            if not isinstance(choices, list) or not all(
                    isinstance(c, dict) and set(c) == {"value", "label"} for c in choices):
                bad.append(f'{where}: choices must be a list of {{value, label}} or "{PACKAGES_CHOICES}"')
                continue
            values = [c["value"] for c in choices]
            if len(set(values)) != len(values):
                bad.append(f"{where}: a choice value is listed twice")
            if "default" in entry and entry["default"] not in values:
                bad.append(f"{where}: default {entry['default']!r} is not one of the choices")
    return bad


def entry(data, key):
    """The options.json entry of a config key."""
    return next(e for e in data["options"] if e["key"] == key)


def values(option):
    """The choice values of an entry with a choice list."""
    return [c["value"] for c in option["choices"]]
