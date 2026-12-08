"""options.json (ADR 0023): one entry per user-facing config key. `wizard` and `init` entries are asked (question,
explanation, choices, default; file order is question order); `advanced` ones are only listed, so apply-config can
reject a key that is not there. Pure functions over the parsed file, stdlib only."""

KEYS = ("key", "component", "ask", "question", "why", "choices", "default")
ASK = ("wizard", "init", "advanced")
PACKAGES_CHOICES = "packages.json"  # `choices` built from packages.json, not duplicated
MISSING = object()
EMPTY = ("", [], {})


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
        else:  # an init entry is a fact Claude asks in its own words: `question` is optional
            asked = ("question", "why") if ask == "wizard" else ("why",) + (("question",) if "question" in entry else ())
            bad += [f"{where}: {k} must be a non-empty string" for k in asked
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


def unknown_keys(cfg, data):
    """The keys of a config that options.json does not list: `x`, `x.sub`, `repos[<name>].x`. A listed key takes any
    value (map-like ones: models, databases, system_env, contracts); a key with listed `key.sub` entries needs each
    sub-key listed."""
    listed = {e["key"] for e in data["options"]}
    bad = []
    for key, value in cfg.items():
        if key == "repos":
            bad += [f"repos[{r.get('name')}].{k}" for r in value for k in r if f"repos[].{k}" not in listed]
        elif key in listed:
            continue
        elif any(k.startswith(key + ".") for k in listed) and isinstance(value, dict):
            bad += [f"{key}.{sub}" for sub in value if f"{key}.{sub}" not in listed]
        else:
            bad.append(key)
    return bad


def get(raw, key):
    """The value at a dotted key (`a.b`) of a raw config, or MISSING."""
    for part in key.split("."):
        if not isinstance(raw, dict) or part not in raw:
            return MISSING
        raw = raw[part]
    return raw


def missing(raw, data, enabled, packages_data):
    """The asked entries (`wizard`, `init`) of the enabled components that the raw config (the JSON as written, not
    the loaded dict) still lacks, in options.json order. A choice counts as answered when present; a fact when present
    and not empty (null is an answer). `repos[].x`: one item per repo, with `"repo": name`. The packages item carries
    its choices expanded from packages.json (presets first). `conventions.work_mode` is asked only together with another
    item, and `conventions.commit_format` only with work_mode `tickets`."""
    repos = raw.get("repos") or []
    out = []
    for e in data["options"]:
        if e["ask"] == "advanced" or e["component"] not in enabled:
            continue
        item = dict(e)
        if e.get("choices") == PACKAGES_CHOICES:
            item["choices"] = [{"value": n, "label": s["description"]} for kind in ("presets", "packages")
                               for n, s in packages_data[kind].items()]
        if e["key"].startswith("repos[]."):
            sub = e["key"].removeprefix("repos[].")
            out += [{**item, "repo": r.get("name")} for r in repos if r.get(sub, MISSING) in (MISSING, *EMPTY)]
            continue
        value = get(raw, e["key"])
        if e["key"] == "conventions.git" and repos and all("git" in r for r in repos):
            continue  # every repo has its own level: no project default is needed
        if e["key"] == "conventions.commit_format" and get(raw, "conventions.work_mode") != "tickets":
            continue  # only tickets asks for it (task #0325); otherwise the default format is the answer
        if value is MISSING or (e["ask"] == "init" and value in EMPTY):
            out.append(item)
    if all(i["key"] == "conventions.work_mode" for i in out):
        return []  # a config complete before the question existed (task #0325) works as roadmap: not re-asked
    return out
