import json

import pytest

from angon.contracts.registry import Consumer, Contract, ContractError, conflicts, graph, load, validate
from conftest import TOOLING, git_repo

REPOS = [{"name": "svc-api", "alias": "api"}, {"name": "svc-web", "alias": "web"}, {"name": "infra"}]
ITEMS = {"type": "openapi", "provider": "api", "source": "openapi.json", "generate": "python3 export_openapi.py",
         "consumers": [{"repo": "web", "copy": "openapi/api.openapi.json", "codegen": "python3 gen_types.py"}]}
PROXY = {"type": "file", "provider": "infra", "source": "proxy.conf",
         "consumers": [{"repo": "svc-web", "copy": "proxy.conf"}, {"repo": "api", "copy": "proxy.conf"}]}


def cfg(**contracts):
    return {"repos": REPOS, "contracts": contracts}


def test_without_the_key_nothing_changes():
    assert validate({"repos": REPOS}) == [] and load({"repos": REPOS}) == {}


def test_load_resolves_aliases_to_names():
    got = load(cfg(items=ITEMS, proxy=PROXY))
    assert got["items"] == Contract("items", "openapi", "svc-api", "openapi.json", "python3 export_openapi.py",
                                    (Consumer("svc-web", "openapi/api.openapi.json", "python3 gen_types.py"),))
    assert got["proxy"] == Contract("proxy", "file", "infra", "proxy.conf",
                                    consumers=(Consumer("svc-web", "proxy.conf"), Consumer("svc-api", "proxy.conf")))


@pytest.mark.parametrize("entry, text", [
    ({**ITEMS, "provider": "nope"}, "items: unknown repo 'nope'"),
    ({**ITEMS, "consumers": [{"repo": "nope", "copy": "a.json"}]}, "items: unknown repo 'nope'"),
    ({**ITEMS, "consumers": [{"repo": "svc-api", "copy": "a.json"}]}, "items: provider 'svc-api' is listed as its own consumer"),
    ({**ITEMS, "consumers": [{"repo": "web", "copy": "a.json"}, {"repo": "svc-web", "copy": "b.json"}]},
     "items: consumer 'svc-web' is listed twice"),
    ({k: v for k, v in ITEMS.items() if k != "source"}, "items: source is required"),
    ({**ITEMS, "consumers": [{"repo": "web"}]}, "items: consumer 'svc-web': copy is required"),
    ({**ITEMS, "owner": "x"}, "items: unknown key 'owner'"),
    ({**ITEMS, "consumers": [{"repo": "web", "copy": "a.json", "sync": "x"}]}, "items: consumer 'svc-web': unknown key 'sync'"),
    ({**ITEMS, "type": "yaml"}, "items: type must be one of openapi, file"),
    ({**ITEMS, "source": "/abs/openapi.json"}, "items: source must be a relative path without '..'"),
    ({**ITEMS, "source": "../api/openapi.json"}, "items: source must be a relative path without '..'"),
    ({**ITEMS, "consumers": [{"repo": "web", "copy": "a/../../x.json"}]}, "items: consumer 'svc-web': copy must be a relative path without '..'"),
    ({**ITEMS, "source": "openapi.yaml"}, "items: an openapi source must be a .json file"),
    ({**ITEMS, "generate": ["python3"]}, "items: generate must be a command string"),
    ({**ITEMS, "consumers": {"repo": "web"}}, "items: consumers must be a list of {repo, copy, codegen} objects"),
])
def test_invalid_entry_is_reported(entry, text):
    assert text in validate(cfg(items=entry))
    with pytest.raises(ContractError, match=text.replace("'", ".").replace("(", ".")):
        load(cfg(items=entry))


@pytest.mark.parametrize("cid", ["Items", "1items", "items_v2", "a" * 42, ""])
def test_bad_id(cid):
    assert any(f"contract id {cid!r}" in f for f in validate(cfg(**{cid: ITEMS})))


def test_narrative_type_was_removed_with_the_steps_to_migrate():
    findings = validate(cfg(proxy={"type": "narrative", "provider": "infra", "consumers": [{"repo": "web"}]}))
    assert findings == ["proxy: type 'narrative' was removed (ADR 0014): delete the entry (draft -> apply-config -> "
                        "render) and describe the boundary in docs/project-map.md"]


def test_file_type_needs_paths_but_not_json():
    assert validate(cfg(corpus={"type": "file", "provider": "api", "source": "corpus.yaml",
                                "consumers": [{"repo": "web", "copy": "corpus.yaml"}]})) == []


def test_all_findings_at_once():
    bad = {"type": "openapi", "provider": "nope", "colour": 1, "consumers": [{"repo": "api"}, {"repo": "ghost"}]}
    findings = validate(cfg(items=bad, Proxy=PROXY))
    assert findings == [
        "items: unknown key 'colour'",
        "items: unknown repo 'nope'",
        "items: source is required",
        "items: consumer 'svc-api': copy is required",
        "items: unknown repo 'ghost'",
        "items: consumer 'ghost': copy is required",
        "contract id 'Proxy' must match [a-z][a-z0-9-]{0,40}",
    ]


def test_contracts_must_be_a_map():
    assert validate({"repos": REPOS, "contracts": []}) == ['contracts must be a map {"<id>": {...}}']
    assert validate(cfg(items="x")) == ["items: must be an object"]


def test_graph_is_derived():
    assert graph(load(cfg(items=ITEMS, proxy=PROXY))) == {
        "infra": {"provides": ["proxy"], "consumes": []},
        "svc-api": {"provides": ["items"], "consumes": ["proxy"]},
        "svc-web": {"provides": [], "consumes": ["items", "proxy"]},
    }


def meta(tid, repos, status="ready", **extra):
    return {"id": tid, "repos": repos, "status": status, **extra}


def test_conflicts_provider_against_consumer_only():
    c = cfg(items=ITEMS)
    api = meta("0001", ["svc-api"], contract={"items": None})  # a contract task: a missing ref is base otherwise
    web, infra = meta("0002", ["svc-web"]), meta("0003", ["infra"])
    assert conflicts(c, api, web, {}) == ["items"]
    assert conflicts(c, web, api, {}) == ["items"]
    assert conflicts(c, infra, web, {}) == []  # infra is in no contract
    assert conflicts(c, web, meta("0004", ["svc-web"]), {}) == []  # two consumers


def test_conflicts_cleared_by_a_shared_frozen_or_base_ref():
    c = cfg(items=ITEMS)
    frozen = meta("0010", ["svc-api"], "done", contract={"items": "ab12"})
    planned = meta("0011", ["svc-api"], "in_progress", contract={"items": None})
    metas = {"0010": frozen, "0011": planned}
    pair = lambda ra, rb: conflicts(c, meta("0001", ["svc-api"], contract_ref={"items": ra}),
                                    meta("0002", ["svc-web"], contract_ref={"items": rb}), metas)
    assert pair("base", "base") == []
    assert pair("0010", "0010") == []
    assert pair("0011", "0011") == ["items"]  # not frozen yet
    assert pair("0010", "base") == ["items"]
    assert conflicts(c, meta("0001", ["svc-api"], contract_ref={"items": "base"}), meta("0002", ["svc-web"]), metas) == []


def test_conflicts_missing_ref_is_base():
    c = cfg(items=ITEMS)
    metas = {"0010": meta("0010", ["svc-api"], "done", contract={"items": "ab12"})}
    assert conflicts(c, meta("0001", ["svc-api"]), meta("0002", ["svc-web"]), metas) == []
    assert conflicts(c, meta("0001", ["svc-api"], contract_ref={"items": "0010"}), meta("0002", ["svc-web"]),
                     metas) == ["items"]
    contract_task = meta("0011", ["svc-api"], "in_progress", contract={"items": None})  # changes items: never base
    assert conflicts(c, contract_task, meta("0002", ["svc-web"]), metas) == ["items"]
    assert conflicts(c, meta("0002", ["svc-web"]), contract_task, metas) == ["items"]


def test_fixture_registry_is_valid():
    shop = json.loads((TOOLING / "fixtures/shop/angon.config.json").read_text())
    contracts = load(shop)
    assert set(contracts) == {"items"}
    assert graph(contracts) == {"api": {"provides": ["items"], "consumes": []}, "web": {"provides": [], "consumes": ["items"]}}
    items = contracts["items"]
    assert (TOOLING / "fixtures/shop/api" / items.source).is_file()
    assert (TOOLING / "fixtures/shop/web" / items.consumers[0].copy).is_file()


def test_render_rejects_a_broken_registry_with_all_findings(project):
    git_repo(project.root / "svc-api")
    project.config(repos=[{"name": "svc-api", "alias": "api", "path": "svc-api", "description": "API",
                           "stack": ["python"], "profiles": [], "test_command": "true"}],
                   contracts={"items": {"type": "openapi", "provider": "api", "consumers": [{"repo": "api"}, {"repo": "ghost"}]}})
    out = project.angon("render", check=False)
    assert out.returncode == 1
    for text in ("unknown repo 'ghost'", "source is required", "copy is required", "own consumer"):
        assert text in out.stderr
    assert not project.exists("CLAUDE.md")


def test_render_accepts_a_valid_registry(project):
    git_repo(project.root / "svc-api")
    git_repo(project.root / "svc-web")
    repos = [{"name": n, "alias": a, "path": n, "description": a, "stack": ["python"], "profiles": [],
              "test_command": "true"} for n, a in (("svc-api", "api"), ("svc-web", "web"))]
    project.config(repos=repos, contracts={"items": ITEMS})
    project.angon("render")
    assert project.exists("CLAUDE.md") and project.exists(".claude/angon/lib/angon/contracts/registry.py")
