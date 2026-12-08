"""options.json (ADR 0023): the real file is valid, the validator finds planted errors, choices and defaults equal
the code constants (drift), and every wizard key has its texts."""
import copy
import json

import pytest

from angon import options
from angon.config import wizard
from angon.config.load import (DEFAULT_ENV_ACCESS, DEFAULT_GIT_LEVEL, DEFAULT_LANGUAGE, DEFAULT_WORK_MODE, ENV_ACCESS,
    GIT_LEVELS, WORK_MODES)
from conftest import TOOLING

REAL = json.loads((TOOLING / "options.json").read_text())
PACKAGES = json.loads((TOOLING / "packages.json").read_text())
COMPONENTS = sorted(p.parent.name for p in (TOOLING / "components").glob("*/component.json"))


def test_real_options_json_is_valid():
    assert options.validate(REAL, COMPONENTS, PACKAGES) == []


def planted(change):
    data = copy.deepcopy(REAL)
    change(data["options"])
    return data


def git(opts):
    return options.entry({"options": opts}, "conventions.git")


@pytest.mark.parametrize("change, finding", [
    (lambda o: o[0].update(extra=1), "option 'language': unknown key 'extra'"),
    (lambda o: o.append(dict(o[0])), "option 'language': listed twice"),
    (lambda o: o[0].update(component="nope"), "option 'language': unknown component 'nope'"),
    (lambda o: o[0].update(ask="sometimes"), "option 'language': ask must be one of wizard, init, advanced"),
    (lambda o: o.append({"key": "hud.max_tasks", "component": "hud", "ask": "advanced", "default": 3}),
     "option 'hud.max_tasks': an advanced entry has no default"),
    (lambda o: o.append({"key": "hud.max_tasks", "component": "hud", "ask": "advanced", "why": "x"}),
     "option 'hud.max_tasks': an advanced entry has no why"),
    (lambda o: o[0].pop("why"), "option 'language': why must be a non-empty string"),
    (lambda o: o[0].pop("question"), "option 'language': question must be a non-empty string"),
    (lambda o: options.entry({"options": o}, "repos").pop("why"), "option 'repos': why must be a non-empty string"),
    (lambda o: git(o).update(default="merge"), "option 'conventions.git': default 'merge' is not one of the choices"),
    (lambda o: git(o)["choices"].append({"value": "ask", "label": "again"}),
     "option 'conventions.git': a choice value is listed twice"),
    (lambda o: git(o).update(choices="levels"),
     'option \'conventions.git\': choices must be a list of {value, label} or "packages.json"'),
    (lambda o: options.entry({"options": o}, "packages").update(default=["recommended", "nope"]),
     "option 'packages': default names an unknown package or preset 'nope'"),
])
def test_validator_finds_planted_errors(change, finding):
    assert any(f.startswith(finding) for f in options.validate(planted(change), COMPONENTS, PACKAGES))


def test_git_choices_and_default_equal_the_code():
    entry = options.entry(REAL, "conventions.git")
    assert tuple(options.values(entry)) == GIT_LEVELS
    assert entry["default"] == DEFAULT_GIT_LEVEL


def test_env_choices_and_default_equal_the_code():
    entry = options.entry(REAL, "env.access")
    assert tuple(options.values(entry)) == tuple(ENV_ACCESS)
    assert entry["default"] == DEFAULT_ENV_ACCESS


def test_work_mode_choices_and_default_equal_the_code():
    entry = options.entry(REAL, "conventions.work_mode")
    assert tuple(options.values(entry)) == WORK_MODES and entry["default"] == DEFAULT_WORK_MODE == "roadmap"
    assert "{ticket}" in options.entry(REAL, "conventions.commit_format")["question"]


def test_language_default_equals_the_code():
    assert options.entry(REAL, "language")["default"] == DEFAULT_LANGUAGE


def test_packages_default_names_exist():
    default = options.entry(REAL, "packages")["default"]
    assert default and all(n in PACKAGES["packages"] or n in PACKAGES["presets"] for n in default)


def test_wizard_keys_have_texts_in_file_order():
    asked = [e for e in REAL["options"] if e["ask"] == "wizard"]
    assert tuple(e["key"] for e in asked) == wizard.WIZARD_KEYS
    assert all(e["question"].strip() and e["why"].strip() for e in asked)


def test_an_init_entry_needs_no_question():
    data = planted(lambda o: options.entry({"options": o}, "repos").pop("question", None))
    assert options.validate(data, COMPONENTS, PACKAGES) == []


@pytest.mark.parametrize("rel", ["fixtures/shop/angon.config.json", "tests/golden/playground/angon.config.json",
                                 "tests/golden/tasks_project/angon.config.json"])
def test_the_fixture_configs_have_no_unknown_key(rel):
    """Drift guard: a new config key the code reads needs an options.json entry."""
    assert options.unknown_keys(json.loads((TOOLING / rel).read_text()), REAL) == []


def test_unknown_keys_are_named():
    cfg = {"schema_version": 3, "project_name": "p", "packages": [], "convetions": {"git": "push"},
           "conventions": {"git": "push", "gti": 1}, "models": {"whatever": "opus"}, "specialists": {"model": "opus"},
           "repos": [{"name": "api", "tset_command": "x", "test_command": None}, {"name": "web"}]}
    assert options.unknown_keys(cfg, REAL) == ["convetions", "conventions.gti", "specialists",
                                               "repos[api].tset_command"]


def test_unknown_keys_accept_conventions_stacked_tasks():
    assert options.unknown_keys({"conventions": {"stacked_tasks": True}}, REAL) == []


def test_unknown_keys_accept_repos_worktrees():
    assert options.unknown_keys({"repos": [{"name": "a", "worktrees": 2}]}, REAL) == []


SHOP = json.loads((TOOLING / "fixtures/shop/angon.config.json").read_text())
PLAYGROUND = json.loads((TOOLING / "tests/golden/playground/angon.config.json").read_text())


def missing(cfg, enabled=None):
    """The keys options.missing reports (per-repo ones as `key@repo`); enabled from the config's packages."""
    if enabled is None:
        enabled = wizard.components_on(PACKAGES, cfg.get("packages", []), cfg) | {"core"}
    items = options.missing(cfg, REAL, enabled, PACKAGES)
    return [f"{i['key']}@{i['repo']}" if "repo" in i else i["key"] for i in items]


def test_a_complete_config_misses_nothing():
    assert missing(SHOP) == []


def test_the_playground_misses_only_env_access():
    assert missing(PLAYGROUND) == ["conventions.work_mode", "env.access"]  # asked along (task #0325)


def test_missing_choices():
    cfg = copy.deepcopy(SHOP)
    del cfg["language"]
    assert missing(cfg) == ["language", "conventions.work_mode"]
    assert missing({**SHOP, "packages": []}) == []  # an empty list is an answer


def test_conventions_git_is_answered_by_every_repo_git():
    cfg = copy.deepcopy(SHOP)
    assert "conventions" not in cfg and all("git" in r for r in cfg["repos"])
    assert missing(cfg) == []
    del cfg["repos"][0]["git"]
    assert missing(cfg) == ["conventions.git", "conventions.work_mode"]


def test_a_disabled_component_asks_nothing():
    assert "env" not in wizard.components_on(PACKAGES, SHOP["packages"], SHOP) and "env" not in SHOP
    assert missing(SHOP) == []
    cfg = copy.deepcopy(PLAYGROUND)
    del cfg["databases"]
    assert missing(cfg) == ["conventions.work_mode", "env.access", "databases"]


def test_missing_facts_per_repo():
    cfg = copy.deepcopy(SHOP)
    name = cfg["repos"][0]["name"]
    del cfg["repos"][0]["description"]
    cfg["repos"][1]["test_command"] = None  # null = no tests: answered
    assert missing(cfg) == ["conventions.work_mode", f"repos[].description@{name}"]
    item = options.missing(cfg, REAL, {"core"}, PACKAGES)[0]
    assert item["repo"] == name and item["why"] and item["ask"] == "init"


def test_empty_facts_are_missing():
    assert missing({**SHOP, "repos": [], "conventions": {"git": "push", "work_mode": "roadmap"}}) == ["repos"]
    assert missing({**SHOP, "project_description": ""}) == ["conventions.work_mode", "project_description"]


def test_the_packages_item_carries_its_choices():
    cfg = {k: v for k, v in SHOP.items() if k != "packages"}
    item = options.missing(cfg, REAL, {"core"}, PACKAGES)[0]
    assert item["key"] == "packages" and item["default"] == ["recommended"]
    values = [c["value"] for c in item["choices"]]
    assert values == list(PACKAGES["presets"]) + list(PACKAGES["packages"])
    assert item["choices"][1]["label"] == PACKAGES["packages"][values[1]]["description"]


def test_the_work_mode_alone_is_not_missing():
    """Task #0325: a config complete before the question existed works as roadmap; with another gap it is asked."""
    assert "work_mode" not in json.dumps(SHOP) and missing(SHOP) == []
    tickets = {**SHOP, "conventions": {"work_mode": "tickets"}}
    assert missing(tickets) == ["conventions.commit_format"]
    assert missing({**SHOP, "conventions": {"work_mode": "tickets", "commit_format": "JB-{ticket} {short description}"}}) == []


def test_get_reads_dotted_keys():
    assert options.get({"a": {"b": 1}}, "a.b") == 1
    assert options.get({"a": {}}, "a.b") is options.MISSING
    assert options.get({}, "a.b") is options.MISSING
