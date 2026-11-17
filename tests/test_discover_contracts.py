"""`discover --deep` proposes a contract registry (ADR 0013 section 1, task #0087): same-hash copies of a file
across repos, provider by its generate command or by the oldest add, codegen from package.json scripts."""
import json
import sys

from conftest import TOOLING, run

sys.path.insert(0, str(TOOLING))
from angon.contracts import registry  # noqa: E402

SPEC = json.dumps({"openapi": "3.1.0", "info": {"title": "api", "version": "1"}, "paths": {}}, indent=2) + "\n"
CORPUS = json.dumps({"cases": [{"text": "call 555-0100", "stripped": "call"}]}) + "\n"


def repo(root, name, files, when):
    """A git repo `root/name` with `files` committed at unix time `when` (committer and author date)."""
    path = root / name
    path.mkdir(parents=True, exist_ok=True)
    if not (path / ".git").exists():
        run(["git", "init", "-q", "-b", "main", str(path)])
    for rel, content in files.items():
        (path / rel).parent.mkdir(parents=True, exist_ok=True)
        (path / rel).write_text(content)
    date = f"@{when} +0000"
    run(["git", "-C", str(path), "add", "-A"])
    run(["git", "-C", str(path), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", f"add {when}"],
        env={"GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date})
    return path


def discover(project):
    return json.loads(project.angon("discover", "--deep").stdout)


def valid(d):
    """The proposal passes the registry validation with the discovered repos as config repos."""
    cfg = {"repos": [{"name": r["name"]} for r in d["repos"]], "contracts": d["contracts"]}
    return registry.load(cfg)


def test_same_hash_openapi_copies_become_one_contract(project):
    repo(project.root, "api", {
        "openapi.json": SPEC,
        ".github/workflows/ci.yml": "jobs:\n  test:\n    steps:\n      - run: uv run ruff format --check\n"
                                    "      - run: uv run python -m api.export_openapi --check\n"}, 1000)
    repo(project.root, "web", {
        "openapi/api.openapi.json": SPEC,
        "package.json": json.dumps({"scripts": {"api:check": "node scripts/api-check.mjs",
                                                "api:types": "openapi-typescript openapi/api.openapi.json -o s.d.ts"}})},
         2000)
    repo(project.root, "worker", {"contracts/api.openapi.json": SPEC}, 3000)
    d = discover(project)
    assert d["contracts"] == {"api": {
        "type": "openapi", "provider": "api", "source": "openapi.json", "generate": "uv run python -m api.export_openapi",
        "consumers": [{"repo": "web", "copy": "openapi/api.openapi.json", "codegen": "npm run api:types"},
                      {"repo": "worker", "copy": "contracts/api.openapi.json"}]}}
    assert valid(d)["api"].provider == "api"


def test_generate_from_a_run_block_and_provider_by_generate_not_age(project):
    # the copy is older than the provider's file: the generate command still names the provider
    repo(project.root, "web", {"contracts/ingest.openapi.json": SPEC}, 1000)
    repo(project.root, "ingest", {
        "openapi.json": SPEC,
        ".github/workflows/ci.yml": "jobs:\n  t:\n    steps:\n      - name: OpenAPI drift\n        run: |\n"
                                    "          uv run python -m ingest.export_openapi\n"
                                    "          git diff --exit-code -- openapi.json\n"}, 2000)
    c = discover(project)["contracts"]["ingest"]
    assert (c["provider"], c["generate"]) == ("ingest", "uv run python -m ingest.export_openapi")
    assert c["consumers"] == [{"repo": "web", "copy": "contracts/ingest.openapi.json"}]


def test_vendored_file_copy_becomes_a_file_contract_provider_oldest_add(project):
    repo(project.root, "ingest", {"tests/fixtures/contacts/corpus.json": CORPUS, ".python-version": "3.13\n"}, 1000)
    repo(project.root, "api", {"contracts/contact_corpus.json": CORPUS, ".python-version": "3.13\n"}, 2000)
    repo(project.root, "gw", {"contracts/contact_corpus.json": CORPUS}, 3000)
    d = discover(project)
    assert d["contracts"] == {"corpus": {
        "type": "file", "provider": "ingest", "source": "tests/fixtures/contacts/corpus.json",
        "consumers": [{"repo": "api", "copy": "contracts/contact_corpus.json"},
                      {"repo": "gw", "copy": "contracts/contact_corpus.json"}]}}
    assert valid(d)["corpus"].type == "file"
    assert {"paths": ["api/.python-version", "ingest/.python-version"],
            "reason": "same path in every repo"} in d["contracts_skipped"]


def test_unclear_provider_and_several_copies_in_one_repo_are_skipped(project):
    repo(project.root, "a", {"data/x.json": CORPUS, "one.json": "[1]\n", "two.json": "[1]\n"}, 1000)
    repo(project.root, "b", {"copy/x.json": CORPUS, "three.json": "[1]\n"}, 1000)
    d = discover(project)
    assert "contracts" not in d
    assert d["contracts_skipped"] == [
        {"paths": ["a/data/x.json", "b/copy/x.json"], "reason": "provider unclear: added at the same time"},
        {"paths": ["a/one.json", "a/two.json", "b/three.json"], "reason": "several copies in a"}]


def test_nothing_found_means_no_contracts_key(project):
    repo(project.root, "api", {"openapi.json": SPEC, "main.py": "x = 1\n"}, 1000)
    repo(project.root, "web", {"src/app.ts": "x\n"}, 2000)
    d = discover(project)
    assert "contracts" not in d and "contracts_skipped" not in d
    assert "contracts" not in json.loads(project.angon("discover").stdout)
