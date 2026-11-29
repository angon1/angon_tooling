"""packages.json (ADR 0021): the real file is valid, the validator finds planted errors, expand/needs/order."""
import json

import pytest

from angon import packages
from conftest import TOOLING


def upstream_requires():
    return {p.parent.name: json.loads(p.read_text())["requires"]
            for p in sorted((TOOLING / "components").glob("*/component.json"))}


REAL = json.loads((TOOLING / "packages.json").read_text())


def test_real_packages_json_is_valid():
    assert packages.validate(REAL, upstream_requires()) == []


def test_real_packages_and_the_one_preset():
    assert list(REAL["packages"]) == ["tasks", "guards", "specialists", "maps", "docs", "environment", "services",
                                      "databases", "statusline", "openspec", "adaptation", "feedback"]
    assert list(REAL["presets"]) == ["recommended"]
    assert REAL["presets"]["recommended"]["packages"] == ["tasks", "guards", "specialists", "maps", "docs",
                                                          "environment", "services", "adaptation"]


def test_cross_package_requires_are_pinned():
    """A new edge between packages is a conscious change (ADR 0021: packages are sugar, components decide)."""
    assert packages.needs(REAL, upstream_requires()) == {
        "tasks": [], "guards": ["tasks"], "specialists": [], "maps": [], "docs": [], "environment": [],
        "services": ["env", "tasks"], "databases": ["env"], "statusline": ["handoff", "tasks"], "openspec": ["tasks"],
        "adaptation": ["session-status", "tasks"], "feedback": []}


REQ = {"core": [], "a": [], "b": ["a"], "c": [], "d": ["b"]}


def data(pkgs=None, presets=None):
    return {"packages": pkgs if pkgs is not None else {"one": {"description": "x", "components": ["a", "b"]},
                                                        "two": {"description": "y", "components": ["c", "d"]}},
            "presets": presets if presets is not None else {"all": {"description": "z", "packages": ["one", "two"]}}}


def test_planted_valid_data_has_no_findings():
    assert packages.validate(data(), REQ) == []


@pytest.mark.parametrize("bad, finding", [
    ({"packages": {}, "presets": {}, "extra": 1}, "unknown key 'extra'"),
    (data(pkgs={"one": {"description": "x", "components": ["a", "b", "c"]},
                "two": {"description": "y", "components": ["c", "d"]}}), "component 'c' is in 2 packages: one, two"),
    (data(pkgs={"one": {"description": "x", "components": ["a", "b"]},
                "two": {"description": "y", "components": ["d"]}}), "component 'c' is in no package"),
    (data(pkgs={"one": {"description": "x", "components": ["core", "a", "b"]},
                "two": {"description": "y", "components": ["c", "d"]}}), "'core' is always on: it is in no package"),
    (data(pkgs={"one": {"description": "x", "components": ["a", "b", "zz"]},
                "two": {"description": "y", "components": ["c", "d"]}}), "package 'one': unknown component 'zz'"),
    (data(pkgs={"one": {"description": "x", "components": ["b", "a"]},
                "two": {"description": "y", "components": ["c", "d"]}}),
     "component 'b' requires 'a', which comes later in packages.json"),
    (data(pkgs={"one": {"description": "x", "components": []},
                "two": {"description": "y", "components": ["a", "b", "c", "d"]}}),
     "package 'one': components must be a non-empty list of names"),
    (data(pkgs={"one": {"components": ["a", "b"]}, "two": {"description": "y", "components": ["c", "d"]}}),
     "package 'one': description must be a string"),
    (data(pkgs={"One": {"description": "x", "components": ["a", "b"]},
                "two": {"description": "y", "components": ["c", "d"]}}), "package name 'One' must match"),
    (data(presets={"all": {"description": "z", "packages": ["one", "nope"]}}), "preset 'all': unknown package 'nope'"),
    (data(presets={"one": {"description": "z", "packages": ["one"]}}), "'one' is both a package and a preset"),
    (data(presets={"all": {"description": "z", "packages": []}}),
     "preset 'all': packages must be a non-empty list of names"),
])
def test_validator_flags_planted_errors(bad, finding):
    assert any(finding in f for f in packages.validate(bad, REQ)), packages.validate(bad, REQ)


def test_expand_presets_and_packages_to_a_set():
    assert packages.expand(data(), ["all"]) == ({"a", "b", "c", "d"}, [])
    assert packages.expand(data(), ["two", "one", "two"]) == ({"a", "b", "c", "d"}, [])
    assert packages.expand(data(), []) == (set(), [])
    assert packages.expand(data(), ["one", "nope", "x"]) == ({"a", "b"}, ["nope", "x"])


def test_order_is_the_flattened_declaration_order():
    assert packages.order(data()) == ["a", "b", "c", "d"]
    assert packages.order(REAL)[:4] == ["tasks", "handoff", "session-status", "git-guard"]
    assert packages.order(REAL)[-1] == "feedback"


def test_needs_is_transitive_and_outside_the_package():
    pkgs = {"one": {"description": "x", "components": ["a"]}, "two": {"description": "y", "components": ["b", "c"]},
            "three": {"description": "w", "components": ["d"]}}
    assert packages.needs({"packages": pkgs, "presets": {}}, REQ) == {"one": [], "two": ["a"], "three": ["a", "b"]}


RECOMMENDED = REAL["presets"]["recommended"]["packages"]


def real_needs():
    return packages.needs(REAL, upstream_requires())


def test_owner_maps_each_component_to_its_package():
    owner = packages.owner(REAL)
    assert owner["handoff"] == "tasks" and owner["env"] == "environment" and owner["hud"] == "statusline"


def test_dependents_are_the_selected_packages_that_need_it():
    assert packages.dependents(REAL, real_needs(), RECOMMENDED, "tasks") == ["guards", "services", "adaptation"]
    assert packages.dependents(REAL, real_needs(), RECOMMENDED, "environment") == ["services"]
    without_services = [p for p in RECOMMENDED if p != "services"]
    assert packages.dependents(REAL, real_needs(), without_services, "environment") == []


def test_missing_lists_needed_packages_that_are_not_selected():
    assert packages.missing(REAL, real_needs(), ["guards"]) == {"guards": ["tasks"]}
    assert packages.missing(REAL, real_needs(), ["statusline"]) == {"statusline": ["tasks"]}
    assert packages.missing(REAL, real_needs(), RECOMMENDED) == {}
