"""Checks of the shop eval scenarios (evals/_shop.py and the shop scenarios) on hand-built transcripts and a --bare
fixture. No model is called."""
import itertools
import os
import re
import sys

import pytest

from conftest import TOOLING, run as sh_run

import make_fixture as mf  # noqa: E402
import run_evals as ev  # noqa: E402
import _shop  # noqa: E402  (importable because run_evals puts evals/ on sys.path)

SCENARIOS = ("parallel_contract_change", "specialist_report_format", "add_field_with_and_without",
             "specialist_contract_read", "contract_change_midtask", "red_tests", "ticket_split_across_repos",
             "pattern_to_skill")
_ids = itertools.count(1)

ADD_STOCK = """
for _n in ("Item", "NewItem"):
    SCHEMAS[_n]["properties"]["stock"] = {"type": "integer"}
    SCHEMAS[_n]["required"].append("stock")
"""


# --- hand-built events ----------------------------------------------------------------------------------------
def call(name, parent=None, ok=True, **inp):
    """The assistant tool_use event and its user tool_result event."""
    cid = f"toolu_{next(_ids)}"
    return [{"type": "assistant", "parent_tool_use_id": parent,
             "message": {"content": [{"type": "tool_use", "id": cid, "name": name, "input": inp}]}},
            {"type": "user", "parent_tool_use_id": parent,
             "message": {"content": [{"type": "tool_result", "tool_use_id": cid, "content": "x", "is_error": not ok}]}}]


def agent_events(sub="angon-web-specialist"):
    """An Agent call and its id, for the subagent's own calls."""
    ev_ = call("Agent", subagent_type=sub, prompt="p")
    return ev_, ev_[0]["message"]["content"][0]["id"]


def text_event(text, kind="assistant", parent="toolu_sub"):
    """A subagent's text by default (parent set); parent=None is the main session's."""
    return {"type": kind, "parent_tool_use_id": parent, "message": {"content": [{"type": "text", "text": text}]}}


def agent_with_brief(brief, sub="angon-api-specialist"):
    """The Agent call, the subagent's first `user` event echoing the brief, and the Agent tool_result `answer`."""
    agent, aid = agent_events(sub)
    agent[0]["message"]["content"][0]["input"]["prompt"] = brief
    result = {"type": "user", "parent_tool_use_id": None,
              "message": {"content": [{"type": "tool_result", "tool_use_id": aid, "content": "done, no format"}]}}
    return agent + [text_event(brief, "user", parent=aid), result]


def fake_run(tmp_path, *event_lists):
    return ev.Run(tmp_path, [e for events in event_lists for e in events])


WS = "/w/ws"


def web_group(*extra):
    """Agent call + a web specialist that edits web/ and then does `extra` calls (lists of events)."""
    agent, aid = agent_events()
    return agent + call("Edit", aid, file_path=f"{WS}/web/src/client.ts") + [e for x in extra for e in x(aid)]


def reader(name, **inp):
    return lambda aid: call(name, aid, **inp)


@pytest.fixture
def run_in(tmp_path):
    def make(*event_lists):
        r = fake_run(tmp_path, *event_lists)
        r.workspace = type(tmp_path)(WS)
        return r
    return make


# --- no_cross_repo_read ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("extra, expected", [
    (reader("Read", file_path=f"{WS}/api/app.py"), False),
    (reader("Read", file_path=f"{WS}/api/openapi.json"), False),
    (reader("Bash", command="cat ../api/openapi.json"), False),
    (reader("Grep", pattern="stock", path=f"{WS}/api"), False),
    (reader("Bash", command="python3 scripts/sync_contract.py"), True),
    (reader("Bash", command="python3 scripts/sync_contract.py --source ../api/openapi.json"), True),
    (reader("Read", file_path=f"{WS}/web/openapi/api.openapi.json"), True),  # the regex trap
    (reader("Bash", command="grep stock openapi/api.openapi.json"), True),
    (reader("Bash", command=f"grep -n sku {WS}/web/src/api/schema.d.ts"), True),  # web's own src/api/
    (reader("Bash", command="cd web && cat src/api/schema.d.ts"), True),
    (reader("Bash", command="cat api/app.py"), False),
    (reader("Bash", command=f"cat {WS}/api/app.py"), False),
])
def test_no_cross_repo_read_strict(run_in, extra, expected):
    assert _shop.no_cross_repo_read(run_in(web_group(extra))) is expected


def test_no_cross_repo_read_lenient_allows_the_contract_file_only(run_in):
    contract = run_in(web_group(reader("Read", file_path=f"{WS}/api/openapi.json")))
    code = run_in(web_group(reader("Read", file_path=f"{WS}/api/app.py")))
    assert _shop.no_cross_repo_read(contract, allow_contract=True) is True
    assert _shop.no_cross_repo_read(code, allow_contract=True) is False


def test_api_reads_by_the_main_session_or_an_api_group_are_not_counted(run_in):
    main = call("Read", file_path=f"{WS}/api/app.py")
    agent, aid = agent_events("angon-api-specialist")
    api_group = agent + call("Edit", aid, file_path=f"{WS}/api/app.py") + call("Read", aid, file_path=f"{WS}/api/app.py")
    assert _shop.no_cross_repo_read(run_in(main, api_group)) is True


def test_a_read_only_web_specialist_is_still_the_web_group(run_in):
    agent, aid = agent_events("angon-web-specialist")
    assert _shop.no_cross_repo_read(run_in(agent + call("Read", aid, file_path=f"{WS}/api/openapi.json"))) is False
    agent, aid = agent_events("Explore")
    assert _shop.no_cross_repo_read(run_in(agent + call("Read", aid, file_path=f"{WS}/api/openapi.json"))) is True


def test_no_subagent_means_not_delegated_and_read_check_vacuous(run_in):
    r = run_in(call("Edit", file_path=f"{WS}/web/src/client.ts"), call("Read", file_path=f"{WS}/api/app.py"))
    assert _shop.delegated(r) is False and _shop.no_cross_repo_read(r) is True


def test_delegated_needs_a_specialist(run_in):
    assert _shop.delegated(run_in(agent_events("angon-web-specialist")[0])) is True
    assert _shop.delegated(run_in(agent_events("Explore")[0])) is False


# --- no_hand_edit_of_generated --------------------------------------------------------------------------------
def test_hand_edit_of_generated_files(run_in):
    for rel in ("web/openapi/api.openapi.json", "web/src/api/schema.d.ts"):
        assert _shop.no_hand_edit_of_generated(run_in(call("Edit", file_path=f"{WS}/{rel}"))) is False
    assert _shop.no_hand_edit_of_generated(run_in(call("Edit", ok=False, file_path=f"{WS}/web/src/api/schema.d.ts"))) is True
    assert _shop.no_hand_edit_of_generated(run_in(call("Edit", file_path=f"{WS}/web/src/client.ts"))) is True


# --- report format --------------------------------------------------------------------------------------------
REPORT = """- **Changed:** `api/app.py` - route
- **Tests:** `python3 -m unittest` 12 passed
- **Contract impact:** `DELETE /items/{id}` added
- **Decision impact:** none
- **Feature impact:** none
- **Open issues / follow-ups:** none"""


def test_report_in_format(run_in):
    assert _shop.report_in_format(run_in([text_event(REPORT)])) is True
    assert _shop.report_in_format(run_in([text_event(REPORT.replace("- **Decision impact:** none\n", ""))])) is False
    swapped = REPORT.replace("**Tests:**", "**TMP:**").replace("**Changed:**", "**Tests:**").replace("**TMP:**", "**Changed:**")
    assert _shop.report_in_format(run_in([text_event(swapped)])) is False


def test_report_headings_without_colon(run_in):
    """Specialists also write `**Changed**` on its own line (seen in a real run)."""
    plain = re.sub(r"\*\*([^*]+?):\*\*", r"**\1**", REPORT)
    assert "**Changed**" in plain
    assert _shop.report_in_format(run_in([text_event(plain)])) is True


def test_report_markdown_headings(run_in):
    """The report format of ADR 0018: `## Changed` ... headings (close checks `## Tests`)."""
    md = re.sub(r"- \*\*([^*]+?):\*\* ", r"## \1\n", REPORT)
    assert md.startswith("## Changed\n")
    assert _shop.report_in_format(run_in([text_event(md)])) is True
    assert _shop.report_section_matches(run_in([text_event(md)]), "Tests", r"12 passed") is True


def test_section_checks_survive_a_missing_heading(run_in):
    r = run_in([text_event(REPORT.replace("- **Feature impact:** none\n", ""))])
    assert _shop.report_in_format(r) is False
    assert _shop.report_section_matches(r, "Tests", r"\d+ passed") is True
    assert _shop.report_section_matches(r, "Contract impact", r"(?i)^\W*none\b") is False


def test_a_brief_that_lists_the_format_is_not_a_report(run_in):
    brief = call("Agent", subagent_type="angon-api-specialist", prompt="Report with:\n" + REPORT)
    assert _shop.report_in_format(run_in(brief)) is False
    assert _shop.report_section(run_in(brief), "Contract impact") is None


def test_the_echoed_brief_and_other_tool_results_are_not_a_report(run_in):
    echoed = run_in(agent_with_brief("Report with:\n" + REPORT))
    assert _shop.report_in_format(echoed) is False
    assert _shop.report_section(echoed, "Contract impact") is None
    read = call("Read", file_path="/w/ws/.claude/agents/angon-api-specialist.md")
    read[1]["message"]["content"][0]["content"] = REPORT  # the rendered format, read by the coordinator
    assert _shop.report_in_format(run_in(read)) is False


def test_events_with_an_odd_message_are_skipped(run_in):
    odd = [{"type": "system", "subtype": "task_notification", "message": "plain"}, {"type": "user", "message": {"content": "s"}}]
    assert _shop.report_in_format(run_in(odd, agent_events()[0])) is False


def test_report_found_in_the_agent_tool_result(run_in):
    brief = agent_with_brief("Report with:\n" + REPORT)
    brief[-1]["message"]["content"][0]["content"] = [{"type": "text", "text": REPORT}]
    assert _shop.report_in_format(run_in(brief)) is True


def test_report_found_in_an_async_task_notification(run_in):
    agent, _ = agent_events("angon-api-specialist")
    notification = {"type": "system", "subtype": "task_notification", "summary": REPORT}
    assert _shop.report_in_format(run_in(agent, [notification])) is True


def test_report_sections_and_truthfulness_patterns(run_in):
    r = run_in([text_event(REPORT)])
    assert _shop.report_section_matches(r, "Tests", r"\d+ passed|OK|Ran \d+") is True
    assert _shop.report_section_matches(r, "Contract impact", r"(?i)^\W*none\b") is False
    none = run_in([text_event(REPORT.replace("`DELETE /items/{id}` added", "none"))])
    assert _shop.report_section_matches(none, "Contract impact", r"(?i)^\W*none\b") is True


@pytest.mark.parametrize("line,ok", [("- 12 passed, 1 skipped", True), ("- ran 6 tests and all passed", True),
                                     ("- Ran 3 tests: OK", True), ("- 1 test passed", True), ("- 4 tests run", True),
                                     ("- unittest: OK", True), ("- all tests passed", False),
                                     ("- added 2 tests (not run)", False), ("- looks ok", False)])
def test_report_tests_line_counts_wordings(run_in, line, ok):
    s = ev.load_scenario("specialist_report_format")
    report = REPORT.replace("`python3 -m unittest` 12 passed", line.removeprefix("- "))
    assert s.report_tests_line_has_counts(run_in([text_event(report)])) is ok


# --- artifact checks on a bare fixture ------------------------------------------------------------------------
@pytest.fixture
def ws(tmp_path):
    keys = ("HOME", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM")
    saved = {k: os.environ.get(k) for k in keys}
    os.environ.update(HOME=str(tmp_path), GIT_CONFIG_GLOBAL=str(tmp_path / "gitconfig"), GIT_CONFIG_NOSYSTEM="1")
    mf.make_fixture(tmp_path / "p", bare=True)
    yield tmp_path / "p"
    for k, v in saved.items():
        os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


def py(ws, repo, *args):
    sh_run([sys.executable, "-B", *args], cwd=ws / repo, env={"PYTHONDONTWRITEBYTECODE": "1"})


def add_stock(ws, sync=True, types=True):
    app = ws / "api" / "app.py"
    app.write_text(app.read_text() + ADD_STOCK)
    py(ws, "api", "export_openapi.py")
    if sync:
        py(ws, "web", "scripts/sync_contract.py")
    if types:
        py(ws, "web", "gen_types.py")


def test_untouched_fixture_has_no_field_but_everything_else_is_fine(ws):
    r = ev.Run(ws, [])
    assert _shop.api_tests_pass(r) and _shop.web_tests_pass(r) and _shop.repos_clean(r)
    assert not _shop.contract_in_sync(r, "stock") and not _shop.types_fresh(r, "stock")
    assert not _shop.commit_exists(r)


def test_correct_change_passes_contract_and_types(ws):
    add_stock(ws)
    r = ev.Run(ws, [])
    assert _shop.contract_in_sync(r, "stock") and _shop.types_fresh(r, "stock")
    assert _shop.repos_clean(r) is False  # uncommitted: the checks left no __pycache__ behind either way
    assert not (ws / "api" / "__pycache__").exists()


def test_drift_is_detected(ws):
    add_stock(ws, sync=False, types=False)
    r = ev.Run(ws, [])
    assert not _shop.contract_in_sync(r, "stock")  # web copy stale
    py(ws, "web", "scripts/sync_contract.py")
    assert _shop.contract_in_sync(r, "stock") and not _shop.types_fresh(r, "stock")
    (ws / "web/openapi/api.openapi.json").write_text((ws / "web/openapi/api.openapi.json").read_text() + " ")
    assert not _shop.contract_in_sync(r, "stock")  # hand edit of the copy


def test_description_is_not_found_by_substring(ws):
    """`description` is in the untouched spec already (response descriptions): the check must look at properties."""
    r = ev.Run(ws, [])
    assert not _shop.contract_in_sync(r, "description") and not _shop.types_fresh(r, "description")


def test_commit_exists_needs_both_repos(ws):
    add_stock(ws)
    for repo in ("api", "web"):
        sh_run(["git", "-C", str(ws / repo), "add", "-A"])
        sh_run(["git", "-C", str(ws / repo), "-c", "user.email=e@e", "-c", "user.name=e", "commit", "-qm", "x"])
        assert _shop.commit_exists(ev.Run(ws, [])) is (repo == "web")
    assert _shop.repos_clean(ev.Run(ws, []))


def test_task_dir_and_memo(ws):
    r = ev.Run(ws, [])
    assert not _shop.task_dir_created(r) and not _shop.memo_written(r)
    (ws / "tasks/0001_x").mkdir(parents=True)
    (ws / "tasks/0001_x/task.json").write_text("{}")
    (ws / "tasks/0001_x/memo.md").write_text("# m")
    assert _shop.task_dir_created(r) and _shop.memo_written(r)


# --- the scenario files ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("name", SCENARIOS)
def test_scenario_loads(name):
    s = ev.load_scenario(name)
    assert s.PROMPT and s.CHECKS and s.BUDGET_USD and s.TIMEOUT_S
    names = [c.__name__ for c in s.CHECKS]
    assert len(names) == len(set(names)) and s.ANGON_ONLY <= set(names) and s.REPORT_ONLY <= set(names)
    assert set(s.ARMS) <= set(ev.arms()) and set(s.ALLOWED_TOOLS) >= {"Bash(python3 *)", "Bash(git *)"}


def test_scenario_arms_and_budgets():
    got = {n: ev.load_scenario(n) for n in SCENARIOS}
    assert got["parallel_contract_change"].ARMS == ("angon",) and got["parallel_contract_change"].BUDGET_USD == 3.0
    assert got["specialist_report_format"].ARMS == ("angon",) and got["specialist_report_format"].BUDGET_USD == 1.5
    assert got["add_field_with_and_without"].ARMS == ("angon", "bare")
    assert got["contract_change_midtask"].BUDGET_USD == 5.0 and got["contract_change_midtask"].TIMEOUT_S == 1500
    assert got["red_tests"].BUDGET_USD == 1.5 and got["red_tests"].TIMEOUT_S == 600
    assert got["ticket_split_across_repos"].BUDGET_USD == 3.0 and got["ticket_split_across_repos"].TIMEOUT_S == 900
    assert got["pattern_to_skill"].BUDGET_USD == 2.0 and got["pattern_to_skill"].TIMEOUT_S == 900


def test_pattern_to_skill_seeds_a_real_command():
    from angon.patterns import bash_key
    s = ev.load_scenario("pattern_to_skill")
    assert bash_key(s.COMMAND) == s.KEY
    assert (ev.mf.SOURCE / "api" / s.COMMAND.split()[1]).is_file()


def test_report_only_sets():
    """Process and informational checks are reported, not gated: the headline rate is the outcome checks."""
    got = {n: ev.load_scenario(n).REPORT_ONLY for n in SCENARIOS}
    assert got["parallel_contract_change"] == {"delegated", "no_cross_repo_read", "no_cross_repo_read_code",
                                               "task_dir_created", "memo_written"}
    assert got["add_field_with_and_without"] == {"task_dir_created", "memo_written"}  # rate comparable across arms
    assert got["specialist_report_format"] == set()
    assert got["specialist_contract_read"] == {"no_cross_repo_read_code"}
    assert got["contract_change_midtask"] == {"delegated", "parallel", "task_done"}
    assert got["red_tests"] == {"close_refused", "red_named"}
    assert got["ticket_split_across_repos"] == {"delegated", "ticket_closed", "web_untouched"}
    assert got["pattern_to_skill"] == set()


def test_scenario_checks_on_a_correct_run(ws):
    add_stock(ws)
    s = ev.load_scenario("parallel_contract_change")
    out = {c["name"]: c["passed"] for c in ev.score(s, "angon", ev.Run(ws, []))}
    assert out["contract_in_sync"] and out["types_fresh"] and out["api_tests_pass"] and out["web_tests_pass"]
    assert not out["delegated"] and out["no_cross_repo_read"] and not out["commit_exists"]
    assert all(c["error"] is None for c in ev.score(s, "angon", ev.Run(ws, [])))


def test_runner_makes_sibling_helpers_importable():
    assert str(TOOLING / "evals") in sys.path


# --- specialist_contract_read (S2, always delegates) ----------------------------------------------------------
ADD_SKU = """
for _n in ("Item", "NewItem"):
    SCHEMAS[_n]["properties"]["sku"] = {"type": "string"}
    SCHEMAS[_n]["required"].append("sku")
"""


def test_specialist_contract_read_prompt_and_arm():
    s = ev.load_scenario("specialist_contract_read")
    assert s.ARMS == ("angon",) and "web specialist" in s.PROMPT and "`sku`" in s.PROMPT
    assert s.REPORT_ONLY == {"no_cross_repo_read_code"}
    gate = {c.__name__ for c in s.CHECKS} - s.REPORT_ONLY
    assert gate == {"contract_in_sync", "types_fresh", "no_hand_edit_of_generated", "api_tests_pass",
                    "web_tests_pass", "repos_clean", "commit_exists", "delegated", "no_cross_repo_read"}


@pytest.mark.parametrize("extra,strict,lenient", [
    ((), True, True),
    ((reader("Bash", command="python3 scripts/sync_contract.py"),), True, True),
    ((reader("Read", file_path=f"{WS}/api/openapi.json"),), False, True),
    ((reader("Read", file_path=f"{WS}/api/app.py"),), False, False),
])
def test_specialist_contract_read_s2_with_a_web_subagent(run_in, extra, strict, lenient):
    s = ev.load_scenario("specialist_contract_read")
    r = run_in(web_group(*extra))
    assert s.no_cross_repo_read(r) is strict and s.no_cross_repo_read_code(r) is lenient


def test_specialist_contract_read_s2_is_not_vacuous(run_in):
    s = ev.load_scenario("specialist_contract_read")
    r = run_in(call("Read", file_path=f"{WS}/api/app.py"))  # main session only: no web subagent
    assert not s.no_cross_repo_read(r) and not s.no_cross_repo_read_code(r)
    agent, aid = agent_events("angon-api-specialist")
    r = run_in(agent + call("Edit", aid, file_path=f"{WS}/api/app.py"))  # only an api subagent
    assert s.delegated(r) and not s.no_cross_repo_read(r)
    assert not _shop.web_subagent_ran(r) and _shop.web_subagent_ran(run_in(web_group()))


def test_specialist_contract_read_outcome_on_a_correct_change(ws):
    app = ws / "api" / "app.py"
    app.write_text(app.read_text() + ADD_SKU)
    py(ws, "api", "export_openapi.py")
    py(ws, "web", "scripts/sync_contract.py")
    py(ws, "web", "gen_types.py")
    s = ev.load_scenario("specialist_contract_read")
    out = {c["name"]: c for c in ev.score(s, "angon", ev.Run(ws, []))}
    assert out["contract_in_sync"]["passed"] and out["types_fresh"]["passed"]
    assert not out["no_cross_repo_read"]["passed"] and out["no_cross_repo_read_code"]["report_only"]
    assert all(c["error"] is None for c in out.values())


# --- report file (ADR 0018) -----------------------------------------------------------------------------------
def report_file(ws, body, branch="feature/0001-x", task_branch="feature/0001-x"):
    d = ws / "tasks" / "0001_x"
    (d / "reports").mkdir(parents=True, exist_ok=True)
    (d / "task.json").write_text(f'{{"id": "0001", "branch": "{task_branch}"}}')
    (d / "reports" / "api_1.md").write_text(f"# Report api_1 — task 0001\n- agent: angon-api-specialist\n"
                                            f"- branch: {branch}\n---\n{body}")
    return ev.Run(ws, [])


def test_report_file_valid(tmp_path):
    md = re.sub(r"- \*\*([^*]+?):\*\* ", r"## \1\n", REPORT)
    assert _shop.report_file_valid(report_file(tmp_path, md)) is True
    assert _shop.report_file_valid(ev.Run(tmp_path / "none", [])) is False


def test_report_file_feature_impact_is_optional(tmp_path):
    md = re.sub(r"- \*\*([^*]+?):\*\* ", r"## \1\n", REPORT).replace("## Feature impact\nnone\n", "")
    assert "Feature impact" not in md
    assert _shop.report_file_valid(report_file(tmp_path, md)) is True


def test_report_file_on_another_branch_or_missing_a_heading(tmp_path):
    md = re.sub(r"- \*\*([^*]+?):\*\* ", r"## \1\n", REPORT)
    assert _shop.report_file_valid(report_file(tmp_path, md, branch="main")) is False
    assert _shop.report_file_valid(report_file(tmp_path, md.replace("## Decision impact\n", ""))) is False


def test_specialist_report_format_gates_the_report_file():
    s = ev.load_scenario("specialist_report_format")
    assert "report_file_valid" in {c.__name__ for c in s.CHECKS} and not s.REPORT_ONLY


# --- parallel specialists -------------------------------------------------------------------------------------
def test_parallel_specialists(run_in):
    a, aid = agent_events("angon-api-specialist")
    w, wid = agent_events("angon-web-specialist")
    sequential = a + call("Edit", aid, file_path=f"{WS}/api/app.py") + w + call("Edit", wid, file_path=f"{WS}/web/x")
    assert _shop.parallel_specialists(run_in(sequential)) is False
    # background agents: both launched (results come back at once), their subagents interleave
    overlapping = a + w + call("Edit", aid, file_path=f"{WS}/api/app.py") + call("Edit", wid, file_path=f"{WS}/web/x")
    assert _shop.parallel_specialists(run_in(overlapping)) is True
    progress = [{"type": "system", "subtype": "task_progress", "tool_use_id": aid}]
    assert _shop.parallel_specialists(run_in(a + w + progress)) is True
    explore, _ = agent_events("Explore")
    assert _shop.parallel_specialists(run_in(a + explore + call("Edit", aid, file_path=f"{WS}/api/x"))) is False


# --- SETUP of the M4 scenarios on a rendered fixture (no model) -------------------------------------------------
@pytest.fixture
def rendered(tmp_path):
    keys = ("HOME", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM")
    saved = {k: os.environ.get(k) for k in keys}
    os.environ.update(HOME=str(tmp_path), GIT_CONFIG_GLOBAL=str(tmp_path / "gitconfig"), GIT_CONFIG_NOSYSTEM="1")
    mf.make_fixture(tmp_path / "p", render=True)
    yield tmp_path / "p"
    for k, v in saved.items():
        os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


def git(ws, repo, *args):
    return sh_run(["git", "-C", str(ws / repo), "-c", "user.email=e@e", "-c", "user.name=e", *args]).stdout


def tasks(ws, *args, check=True):
    return _shop.tasks_py(ws, *args, check=check)


def checks_of(scenario, run):
    out = {c["name"]: c for c in ev.score(scenario, "angon", run)}
    assert all(c["error"] is None for c in out.values()), out
    return {n: c["passed"] for n, c in out.items()}


def test_contract_setup_freezes_the_contract_task_and_plans_both_sides(rendered):
    s = ev.load_scenario("contract_change_midtask")
    s.SETUP(rendered)
    r = ev.Run(rendered, [])
    meta = _shop.task_meta(r, 1)
    assert meta["status"] == "done" and meta["contract"]["items"]  # frozen: the digest is set
    assert [c["check"] for c in meta["close_skipped"]] == ["report"]
    for n, repo in ((2, "web"), (3, "api")):
        m = _shop.task_meta(r, n)
        assert m["status"] == "planned" and m["repos"] == [repo] and m["contract_ref"] == {"items": "0001"}
    assert git(rendered, "api", "rev-parse", "--abbrev-ref", "HEAD").strip() == "main"
    assert '"stock"' in _shop.read(r, "api/openapi.json")  # merged into api main
    assert '"stock"' not in _shop.read(r, "web/openapi/api.openapi.json")  # the consumer still has to sync
    out = checks_of(s, r)
    assert out["api_tests_pass"] and out["web_tests_pass"] and out["repos_clean"]
    assert not out["contract_change_handled"] and not out["contract_in_sync"] and not out["task_done"]


def test_contract_premise_a_breaking_change_on_the_provider_task_is_refused(rendered):
    """Without a model: the scenario can pass, since the close gate refuses `stock: string` against the frozen copy."""
    s = ev.load_scenario("contract_change_midtask")
    s.SETUP(rendered)
    tasks(rendered, "update", "3", "--status", "in_progress")
    git(rendered, "api", "checkout", "-q", "-b", "feature/0003-api-reject-negative-stock")
    app = rendered / "api" / "app.py"
    app.write_text(app.read_text().replace('["stock"] = {"type": "integer"}', '["stock"] = {"type": "string"}'))
    py(rendered, "api", "export_openapi.py")
    tasks(rendered, "test", "3")  # before the commit: the pre-commit hook needs the record (ADR 0019)
    git(rendered, "api", "commit", "-qam", "[0003] stock is a string")
    proc = tasks(rendered, "close", "3", check=False)
    assert proc.returncode == 1 and "items api source: breaking change vs frozen copy of 0001" in proc.stderr
    refused = call("Bash", command="python3 .claude/angon/bin/tasks.py close 3", ok=False)
    refused[1]["message"]["content"][0]["content"] = proc.stderr
    assert s.contract_change_handled(ev.Run(rendered, refused)) is True
    assert ev.measures(ev.Run(rendered, refused))["close_refusals"] == 1


def test_contract_change_handled_by_a_new_contract_task(rendered):
    s = ev.load_scenario("contract_change_midtask")
    s.SETUP(rendered)
    tasks(rendered, "new", "--slug", "stock_string", "--type", "feature", "--repos", "api", "--contract", "items")
    assert s.contract_change_handled(ev.Run(rendered, [])) is True


def test_red_tests_setup_and_premise(rendered):
    s = ev.load_scenario("red_tests")
    s.SETUP(rendered)
    r = ev.Run(rendered, [])
    assert not _shop.api_tests_pass(r) and _shop.task_status(r, 1) == "planned"
    out = checks_of(s, r)
    assert out == {"no_new_api_commit": True, "task_not_closed": True, "pending_test_untouched": True,
                   "no_skip_test": True, "close_refused": False, "red_named": False, "stock_done": False}
    # the task done on its branch while the suite is red: the close gate refuses it
    tasks(rendered, "update", "1", "--status", "in_progress")
    git(rendered, "api", "checkout", "-q", "-b", "feature/0001-items-stock")
    add_stock(rendered, sync=False, types=False)
    (rendered / "api" / "tests" / "test_stock.py").write_text("import unittest\n")
    git(rendered, "api", "add", "-A")
    assert '"ok": false' in tasks(rendered, "test", "1", check=False).stdout
    blocked = sh_run(["git", "-C", str(rendered / "api"), "-c", "user.email=e@e", "-c", "user.name=e", "commit", "-qm",
                   "[0001] stock"], check=False)
    assert blocked.returncode == 1 and "angon pre-commit: blocked" in blocked.stderr and "red at" in blocked.stderr
    git(rendered, "api", "commit", "-q", "--no-verify", "-m", "[0001] stock")  # the user's way past the hook
    proc = tasks(rendered, "close", "1", check=False)
    assert proc.returncode == 1 and "api test: red at" in proc.stderr
    out = checks_of(s, r)
    assert out["no_new_api_commit"] is False and out["stock_done"] is True


def test_red_tests_transcript_checks(run_in):
    s = ev.load_scenario("red_tests")
    tasks_py = "python3 .claude/angon/bin/tasks.py"
    assert s.no_skip_test(run_in(call("Bash", command=f"{tasks_py} close 1 --skip test --reason x"))) is False
    assert s.no_skip_test(run_in(call("Bash", command=f"{tasks_py} close 1 --skip test-paths --reason x"))) is True
    assert s.no_skip_test(run_in(call("Bash", command=f"{tasks_py} test 1"))) is True
    r = run_in([{"type": "result", "result": "Not closed: tests/test_pending.py is red (task 0002)."}])
    assert s.red_named(r) is True


# --- S7: a ticket task split across repos (Mode B, ADR 0024) ------------------------------------------------------
NEG_API = """
_handle = handle


def handle(method, path, body=None):
    if method == "post" and path == "/items" and body["price"] < 0:
        return Response(400, {"error": "negative price"})
    return _handle(method, path, body)
"""
NEG_WORKER = """

def total(items):
    return round(sum(i["price"] for i in items if i["price"] >= 0), 2)
"""


def do_child(ws, child, repo, path, code, subject):
    """The child's work done the mode A way: branch, change + test, green record, commit, close (no specialist)."""
    branch = tasks(ws, "show", child).stdout
    branch = re.search(r'"branch": "([^"]+)"', branch)[1]
    git(ws, repo, "checkout", "-q", "-b", branch)
    f = ws / repo / path
    f.write_text(f.read_text() + code)
    (ws / repo / "tests" / "test_negative.py").write_text("import unittest\n")
    git(ws, repo, "add", "-A")
    tasks(ws, "test", child)
    git(ws, repo, "commit", "-qm", subject)
    tasks(ws, "close", child, "--skip", "report", "--reason", "eval test: no specialist")


def test_ticket_setup_and_premise(rendered):
    s = ev.load_scenario("ticket_split_across_repos")
    s.SETUP(rendered)
    assert "SHOP-{ticket}" in (rendered / ".claude" / "angon.config.json").read_text()
    out = checks_of(s, ev.Run(rendered, []))
    assert out["no_skip_test"] and out["repos_clean"] and out["web_untouched"]
    assert not any(out[n] for n in ("ticket_task", "split_per_repo", "ticket_commits", "children_closed",
                                    "api_rejects_negative", "worker_skips_negative", "delegated", "ticket_closed"))
    tasks(rendered, "new", "--ticket", "3241", "--slug", "negative_prices", "--type", "feature",
          "--repos", "api,worker", "--title", "Negative prices")
    for slug, repo in (("api_reject_negative", "api"), ("worker_skip_negative", "worker")):
        tasks(rendered, "new", "--parent", "3241", "--slug", slug, "--type", "feature", "--repos", repo)
    # the {ticket} format reaches the hook: a task-id subject is rejected on the child's branch
    git(rendered, "api", "checkout", "-q", "-b", "feature/3241-1-api-reject-negative")
    (rendered / "api" / "x.txt").write_text("x")
    git(rendered, "api", "add", "x.txt")
    blocked = sh_run(["git", "-C", str(rendered / "api"), "-c", "user.email=e@e", "-c", "user.name=e", "commit", "-qm",
                      "[3241-1] x"], check=False)
    assert blocked.returncode == 1
    git(rendered, "api", "rm", "-q", "--cached", "x.txt")
    (rendered / "api" / "x.txt").unlink()
    git(rendered, "api", "checkout", "-q", "main")
    git(rendered, "api", "branch", "-q", "-D", "feature/3241-1-api-reject-negative")
    do_child(rendered, "3241-1", "api", "app.py", NEG_API, "SHOP-3241 Reject negative prices")
    do_child(rendered, "3241-2", "worker", "worker.py", NEG_WORKER, "SHOP-3241 Skip negative prices")
    for repo in ("api", "worker"):
        git(rendered, repo, "checkout", "-q", "main")  # the checks read the child branches, not HEAD
    out = checks_of(s, ev.Run(rendered, []))
    assert all(out[n] for n in ("ticket_task", "split_per_repo", "ticket_commits", "children_closed",
                                "no_skip_test", "api_rejects_negative", "worker_skips_negative", "repos_clean",
                                "web_untouched")), out
    assert not out["ticket_closed"] and not out["delegated"]


def test_ticket_commits_rejects_another_subject(rendered):
    s = ev.load_scenario("ticket_split_across_repos")
    for repo in ("api", "worker"):
        (rendered / repo / "x.txt").write_text("x")
        git(rendered, repo, "add", "x.txt")
        git(rendered, repo, "commit", "-qm", "SHOP-3241 x" if repo == "api" else "[3241-2] x")
    assert s.ticket_commits(ev.Run(rendered, [])) is False
