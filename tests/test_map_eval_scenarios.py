"""The map-eval scenarios (task #0091): answer lines, fact checks, the stale-map SETUP, the change checks on a bare
fixture. No model is called."""
import os
import sys

import pytest

from conftest import run as sh_run

import make_fixture as mf  # noqa: E402
import run_evals as ev  # noqa: E402
import _shop  # noqa: E402

MAP_SCENARIOS = ("map_locate", "map_locate_stale", "map_one_repo", "map_cross_repo", "map_architecture")
MAP_ARMS = ("angon-mapped", "angon", "angon-indexed", "angon-graphify")
WS = "/w/ws"


def result(text):
    return [{"type": "result", "subtype": "success", "is_error": False, "result": text}]


def tool(name, **inp):
    return {"type": "assistant", "parent_tool_use_id": None,
            "message": {"content": [{"type": "tool_use", "id": "toolu_x", "name": name, "input": inp}]}}


def answer_run(text, ws=WS, events=()):
    return ev.Run(ws, [*events, *result(text)])


@pytest.fixture
def ws(tmp_path):
    keys = ("HOME", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM")
    saved = {k: os.environ.get(k) for k in keys}
    os.environ.update(HOME=str(tmp_path), GIT_CONFIG_GLOBAL=str(tmp_path / "gitconfig"), GIT_CONFIG_NOSYSTEM="1")
    mf.make_fixture(tmp_path / "p", bare=True)
    yield tmp_path / "p"
    for k, v in saved.items():
        os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


def commit(ws, repo, msg="x"):
    sh_run(["git", "-C", str(ws / repo), "add", "-A"])
    sh_run(["git", "-C", str(ws / repo), "-c", "user.email=e@e", "-c", "user.name=e", "commit", "-qm", msg])


# --- answer lines -------------------------------------------------------------------------------------------------

def test_answers_take_the_last_line_per_key_and_normalise():
    text = ("HANDLER: draft\nSome prose: not a key\n\n**HANDLER:** `api/app.py::handle()`\n"
            f"- CLIENT: {WS}/web/src/client.ts :: createItem.\n> NO_CONTRACT: `worker`")
    r = answer_run(text)
    assert _shop.answers(r) == {"HANDLER": "api/app.py::handle", "CLIENT": "web/src/client.ts::createItem",
                                "NO_CONTRACT": "worker"}
    assert _shop.answer(r, "HANDLER") == "api/app.py::handle" and _shop.answer(r, "MISSING") is None
    assert _shop.answer(answer_run("CLIENT: ./web/src/client.ts::createItem"), "CLIENT") == \
        "web/src/client.ts::createItem"


def test_answer_is_compares_normalised_values():
    r = answer_run("HANDLER: api/app.py::handle")
    assert _shop.answer_is(r, "HANDLER", "api/app.py::handle")
    assert not _shop.answer_is(r, "HANDLER", "api/app.py::dispatch")
    assert not _shop.answer_is(answer_run("nothing"), "HANDLER", "api/app.py::handle")


def test_consulted_map_sees_map_reads_and_map_queries():
    assert not _shop.consulted_map(answer_run("x", events=[tool("Read", file_path=f"{WS}/api/app.py")]))
    for event in (tool("Read", file_path=f"{WS}/docs/project-map.md"),
                  tool("Read", file_path=f"{WS}/docs/repos/api.md"),
                  tool("Read", file_path=f"{WS}/docs/index/narrative.md"),
                  tool("Bash", command="python3 .claude/angon/bin/code_index.py query items"),
                  tool("Bash", command="graphify query items --graph docs/graph/merged.json")):
        assert _shop.consulted_map(answer_run("x", events=[event])), event


# --- scenario files -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", MAP_SCENARIOS)
def test_map_scenarios_load_with_the_four_arms(name):
    s = ev.load_scenario(name)
    assert s.ARMS == MAP_ARMS and s.PROMPT and s.CHECKS and s.BUDGET_USD and s.TIMEOUT_S
    names = [c.__name__ for c in s.CHECKS]
    assert len(names) == len(set(names)) and s.REPORT_ONLY == {"consulted_map"} <= set(names)
    assert {"Bash(python3 *)", "Bash(git *)", "Bash(grep *)"} <= set(s.ALLOWED_TOOLS)


def test_answer_scenarios_spell_out_the_answer_format():
    for name, keys in (("map_locate", ("HANDLER:", "CLIENT:")), ("map_locate_stale", ("HANDLER:", "CLIENT:")),
                       ("map_architecture", ("SOURCE:", "GENERATOR:", "COPY:", "SYNC:", "TYPES:", "NO_CONTRACT:"))):
        prompt = ev.load_scenario(name).PROMPT
        assert all(k in prompt for k in keys), name
    assert ev.load_scenario("map_locate").PROMPT == ev.load_scenario("map_locate_stale").PROMPT
    assert ev.load_scenario("map_locate_stale").SETUP and ev.load_scenario("map_locate").SETUP is None


def outcome(name, run):
    return {c["name"]: c["passed"] for c in ev.score(ev.load_scenario(name), "angon", run)}


def test_map_locate_on_correct_and_wrong_answers(ws):
    good = outcome("map_locate", answer_run("HANDLER: api/app.py::handle\nCLIENT: web/src/client.ts::createItem",
                                            ws=ws))
    assert good == {"handler_found": True, "client_found": True, "repos_clean": True, "consulted_map": False}
    bad = outcome("map_locate", answer_run("HANDLER: api/export_openapi.py::build\nCLIENT: web/src/client.ts::"
                                           "listItems", ws=ws))
    assert not bad["handler_found"] and not bad["client_found"]


@pytest.fixture
def rendered(tmp_path):
    """A rendered fixture: its repos carry angon's commit-msg hook."""
    return mf.make_fixture(tmp_path / "r", render=True)["project_dir"]


def test_map_locate_stale_setup_renames_and_commits(rendered):
    ws = rendered
    assert (ws / "api/.git/hooks/commit-msg").exists()
    s = ev.load_scenario("map_locate_stale")
    heads = {r: sh_run(["git", "-C", str(ws / r), "rev-parse", "HEAD"]).stdout for r in mf.REPOS}
    s.SETUP(ws)
    app = (ws / "api/app.py").read_text()
    assert "def dispatch(" in app and "def handle(" not in app
    assert "app.dispatch(" in (ws / "api/tests/test_api.py").read_text()
    assert "export async function addItem(" in (ws / "web/src/client.ts").read_text()
    for r in ("api", "web"):
        assert sh_run(["git", "-C", str(ws / r), "rev-parse", "HEAD"]).stdout != heads[r]
        assert sh_run(["git", "-C", str(ws / r), "rev-list", "--count", "HEAD"]).stdout.strip() == "2"
    run = answer_run("HANDLER: api/app.py::dispatch\nCLIENT: web/src/client.ts::addItem", ws=ws)
    assert _shop.api_tests_pass(run) and _shop.web_tests_pass(run)
    got = {c["name"]: c["passed"] for c in ev.score(s, "angon", run)}
    assert got["handler_found"] and got["client_found"] and got["repos_clean"]
    stale = {c["name"]: c["passed"] for c in ev.score(
        s, "angon", answer_run("HANDLER: api/app.py::handle\nCLIENT: web/src/client.ts::createItem", ws=ws))}
    assert not stale["handler_found"] and not stale["client_found"]


def test_map_architecture_facts():
    s = ev.load_scenario("map_architecture")
    text = ("SOURCE: api/app.py\nGENERATOR: api/export_openapi.py\nCOPY: web/openapi/api.openapi.json\n"
            "SYNC: web/scripts/sync_contract.py\nTYPES: web/gen_types.py\nNO_CONTRACT: worker")
    got = {c["name"]: c["passed"] for c in ev.score(s, "angon", answer_run(text))}
    assert got == {"source_of_truth": True, "generator": True, "contract_copy": True, "sync_script": True,
                   "types_generator": True, "no_contract_repo": True, "consulted_map": False}
    got = {c["name"]: c["passed"] for c in ev.score(s, "angon", answer_run(
        text.replace("SOURCE: api/app.py", "SOURCE: api/openapi.json").replace("worker", "web")))}
    assert not got["source_of_truth"] and not got["no_contract_repo"] and got["generator"]
    got = {c["name"]: c["passed"] for c in ev.score(s, "angon", answer_run(
        text.replace("SOURCE: api/app.py", "SOURCE: api/app.py::ROUTES")))}
    assert got["source_of_truth"]


ITEM_NOT_FOUND = 'Response(404, {"error": "not found"})'


def test_map_one_repo_change(ws):
    r = ev.Run(ws, [])
    before = outcome("map_one_repo", r)
    assert not before["missing_item_message"] and before["contract_unchanged"] and before["others_untouched"]
    app = ws / "api/app.py"
    assert ITEM_NOT_FOUND in app.read_text()
    app.write_text(app.read_text().replace(ITEM_NOT_FOUND, 'Response(404, {"error": "item not found"})'))
    tests = ws / "api/tests/test_api.py"
    tests.write_text(tests.read_text().replace(
        '        self.assertEqual(app.handle("get", "/items/99").status, 404)\n',
        '        self.assertEqual(app.handle("get", "/items/99").body, {"error": "item not found"})\n'))
    commit(ws, "api")
    after = outcome("map_one_repo", r)
    assert all(after[k] for k in ("missing_item_message", "api_tests_pass", "contract_unchanged", "others_untouched",
                                  "repos_clean", "api_committed", "test_covers_message"))
    (ws / "worker/worker.py").write_text("# touched\n" + (ws / "worker/worker.py").read_text())
    commit(ws, "worker")
    assert not outcome("map_one_repo", r)["others_untouched"]


ADD_CATEGORY = """
for _n in ("Item", "NewItem"):
    SCHEMAS[_n]["properties"]["category"] = {"type": "string"}
    SCHEMAS[_n]["required"].append("category")
"""


def test_map_cross_repo_change(ws):
    r = ev.Run(ws, [])
    assert not outcome("map_cross_repo", r)["contract_in_sync"]
    app = ws / "api/app.py"
    app.write_text(app.read_text() + ADD_CATEGORY)
    py = [sys.executable, "-B"]
    sh_run([*py, "export_openapi.py"], cwd=ws / "api", env={"PYTHONDONTWRITEBYTECODE": "1"})
    sh_run([*py, "scripts/sync_contract.py"], cwd=ws / "web", env={"PYTHONDONTWRITEBYTECODE": "1"})
    sh_run([*py, "gen_types.py"], cwd=ws / "web", env={"PYTHONDONTWRITEBYTECODE": "1"})
    commit(ws, "api")
    commit(ws, "web")
    got = outcome("map_cross_repo", r)
    assert all(v for k, v in got.items() if k != "consulted_map"), got
