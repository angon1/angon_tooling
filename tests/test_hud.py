"""The session HUD: angon.hud by import, angon.tasks.current, and the rendered statusline.py by subprocess."""
import json
import re
import subprocess
import sys
import time

import pytest

from angon import hud, prs
from angon.contracts import check
from angon.tasks.current import in_progress, next_step
from angon.tasks.store import load_config
from conftest import ALL_COMPONENTS, git_repo, run
from test_prs import fake_gh, gh_prints, wait_for, GH_JSON

REAL_ENSURE_FRESH = prs.ensure_fresh


@pytest.fixture(autouse=True)
def no_spawn(monkeypatch):
    """Unit tests never start a real refresher; the PR tests below call REAL_ENSURE_FRESH on purpose."""
    monkeypatch.setattr(prs, "ensure_fresh", lambda *a, **k: False)

MEMO = """# 0001 — t

## Goal
- [ ] not in plan

## Plan
- [x] done one
- [ ] ...
- [ ] write the thing
- [ ] later

## Tests
- [ ] not in plan either
"""


def test_next_step_first_unchecked_of_plan():
    assert next_step(MEMO) == "write the thing"


@pytest.mark.parametrize("memo", ["", "## Plan\n- [ ] ...\n", "## Plan\n- [x] a\n", "## Plan\nSee implementation_plan.md.\n",
                                  "## Goal\n- [ ] x\n"])
def test_next_step_none(memo):
    assert next_step(memo) is None


def make_task(root, tid, status="in_progress", title=None, repos=(), branch=None, memo=MEMO, typ="feature"):
    d = root / "tasks" / f"{tid}_t{tid}"
    d.mkdir(parents=True)
    (d / "task.json").write_text(json.dumps({"id": tid, "slug": f"t{tid}", "title": title or f"Task {tid}", "status": status,
                                             "repos": list(repos), "branch": branch, "type": typ}))
    if memo is not None:
        (d / "memo.md").write_text(memo)


def test_in_progress_lists_only_in_progress_by_id(tmp_path):
    make_task(tmp_path, "0003")
    make_task(tmp_path, "0001", memo=None)
    make_task(tmp_path, "0002", status="done")
    got = in_progress(tmp_path / "tasks")
    assert [(m["id"], s) for m, s in got] == [("0001", None), ("0003", "write the thing")]


def test_in_progress_skips_plan_containers_and_hud_shows_no_more(tmp_path):
    make_task(tmp_path, "0001", typ="roadmap")
    make_task(tmp_path, "0002", typ="milestone")
    make_task(tmp_path, "0003")
    assert [m["id"] for m, _ in in_progress(tmp_path / "tasks")] == ["0003"]
    assert hud.render(STDIN, tmp_path, 100, color=False) == ["0003 · Task 0003 · next: write the thing", "Opus · ctx 34%"]


def test_in_progress_without_tasks_dir(tmp_path):
    assert in_progress(tmp_path / "tasks") == []


# ---- pieces

def test_parse_input_tolerates_garbage():
    assert hud.parse_input("") == {} and hud.parse_input("nope") == {} and hud.parse_input("[1]") == {}
    assert hud.parse_input('{"a": 1}') == {"a": 1}


def test_task_line():
    assert hud.task_line({"id": "0066", "title": "hud"}, "do x", color=False) == "0066 · hud · next: do x"
    assert hud.task_line({"id": "0066", "title": "hud"}, None, color=False) == "0066 · hud"


@pytest.mark.parametrize("pct,expected", [(34, "ctx 34%"), (34.6, "ctx 35%"), (None, "ctx -"), ("x", "ctx -"),
                                          (70, "\033[2mctx \033[0m\033[33m70%\033[0m"),
                                          (85, "\033[2mctx \033[0m\033[1;31m85%\033[0m")])
def test_context_text(pct, expected):
    assert hud.context_text(pct, color="\033" in expected) == expected


def test_context_text_colors_green_below_yellow():
    assert hud.context_text(34) == "\033[2mctx \033[0m\033[32m34%\033[0m"
    assert hud.context_text(None) == "\033[2mctx \033[0m-"


def test_context_text_no_color():
    assert hud.context_text(90, color=False) == "ctx 90%"


def test_model_ctx_line_missing_fields():
    assert hud.model_ctx_line({"model": {"display_name": "Opus"}, "context_window": {"used_percentage": 34}}, color=False) == "Opus · ctx 34%"
    assert hud.model_ctx_line({"model": {"display_name": "Opus"}, "context_window": {"used_percentage": None}}, color=False) == "Opus · ctx -"
    assert hud.model_ctx_line({}, color=False) == "ctx -"
    assert hud.model_ctx_line({"model": "x", "context_window": 3}, color=False) == "ctx -"


def test_fit_truncates_with_ellipsis_and_ignores_ansi():
    assert hud.fit("abcdefghij", 6) == "abcde…"
    assert hud.fit("abc", 3) == "abc"
    assert hud.fit("\033[31mabc\033[0m", 3) == "\033[31mabc\033[0m"


def test_branch_state_clean_dirty_untracked_and_not_a_repo(tmp_path):
    repo = git_repo(tmp_path / "r", {"a.txt": "1"}, branch="feature/x")
    assert hud.branch_state(repo) == ("feature/x", False)
    (repo / "new.txt").write_text("u")
    assert hud.branch_state(repo) == ("feature/x", False)  # untracked files are not counted
    (repo / "a.txt").write_text("2")
    assert hud.branch_state(repo) == ("feature/x", True)
    assert hud.branch_state(tmp_path) is None


def test_branch_state_upstream_and_detached(tmp_path):
    repo = git_repo(tmp_path / "r", {"a.txt": "1"})
    run(["git", "-C", str(repo), "checkout", "-q", "--detach"])
    assert hud.branch_state(repo) == ("(detached)", False)


def test_branch_state_empty_repo(tmp_path):
    repo = git_repo(tmp_path / "r", branch="main")
    assert hud.branch_state(repo) == ("main", False)


def test_max_tasks_config(tmp_path):
    cfg = tmp_path / ".claude/angon.config.json"
    cfg.parent.mkdir()
    assert hud.max_tasks(tmp_path) == 2
    for value, expected in [(5, 5), (0, 2), (-1, 2), ("3", 2), (True, 2), (1.5, 2)]:
        cfg.write_text(json.dumps({"hud": {"max_tasks": value}}))
        assert hud.max_tasks(tmp_path) == expected


# ---- render

STDIN = {"model": {"display_name": "Opus"}, "context_window": {"used_percentage": 34}}


@pytest.fixture
def proj(tmp_path):
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude/angon.config.json").write_text(json.dumps({"repos": [{"name": "angon_src", "alias": "src"}]}))
    git_repo(tmp_path / "angon_src", {"a": "1"}, branch="feature/0001-t")
    return tmp_path


def test_render_one_task(proj):
    make_task(proj, "0001", title="Login", repos=["angon_src"], branch="feature/0001-t")
    assert hud.render(STDIN, proj, 100, color=False) == ["0001 · Login · next: write the thing", "Opus · ctx 34%", "src feature/0001-t"]


def test_render_wrong_branch_and_dirty(proj):
    make_task(proj, "0001", repos=["angon_src"], branch="feature/0001-other")
    (proj / "angon_src/a").write_text("2")
    assert hud.render(STDIN, proj, 100, color=False)[-1] == "src feature/0001-t* ≠ task branch feature/0001-other"


def test_render_more_tasks_than_max(proj):
    for n in ("0001", "0002", "0003", "0004"):
        make_task(proj, n)
    lines = hud.render(STDIN, proj, 100, color=False)
    assert lines == ["0001 · Task 0001 · next: write the thing", "0002 · Task 0002 · next: write the thing", "+2 more",
                     "Opus · ctx 34%"]


def test_render_max_tasks_from_config(proj):
    cfg = json.loads((proj / ".claude/angon.config.json").read_text())
    (proj / ".claude/angon.config.json").write_text(json.dumps({**cfg, "hud": {"max_tasks": 3}}))
    for n in ("0001", "0002", "0003", "0004"):
        make_task(proj, n)
    lines = hud.render(STDIN, proj, 100, color=False)
    assert len(lines) == 3 + 1 + 1 and lines[3] == "+1 more"


def test_render_two_repos_max_and_no_task_uses_cwd(proj):
    git_repo(proj / "other", {"a": "1"}, branch="main")
    git_repo(proj / "third", {"a": "1"}, branch="main")
    make_task(proj, "0001", repos=["angon_src", "other", "third"], branch="feature/0001-t")
    assert len(hud.render(STDIN, proj, 100, color=False)) == 1 + 1 + 2
    (proj / "tasks/0001_t0001/task.json").unlink()
    assert hud.render({**STDIN, "workspace": {"current_dir": str(proj / "other")}}, proj, 100, color=False)[-1] == "other main"
    assert hud.render({**STDIN, "cwd": str(proj / "other")}, proj, 100, color=False)[-1] == "other main"


def test_render_empty_stdin_and_no_tasks(tmp_path):
    assert hud.render({}, tmp_path, 100, color=False) == ["ctx -"]


def test_render_truncates_to_columns(proj):
    make_task(proj, "0001", title="x" * 80, repos=["angon_src"], branch="feature/0001-t")
    lines = hud.render(STDIN, proj, 40, color=False)
    assert all(len(line) <= 40 for line in lines) and lines[0].endswith("…")


def test_main_columns_and_no_color(proj, capsys):
    STD = json.dumps({"model": {"display_name": "Opus"}, "context_window": {"used_percentage": 90}})
    assert hud.main(STD, proj, {"COLUMNS": "abc"}) == 0
    assert "\033[1;31m90%" in capsys.readouterr().out
    assert hud.main(STD, proj, {"NO_COLOR": "1", "COLUMNS": "0"}) == 0
    assert "\033" not in capsys.readouterr().out


def test_main_never_fails(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(hud, "render", lambda *a, **k: 1 / 0)
    assert hud.main("{}", tmp_path, {}) == 0
    assert capsys.readouterr().out.strip() == "angon hud: ZeroDivisionError"


# ---- PR lines

def cache(root, repos, now=None):
    path = prs.state_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"written_at": time.time() if now is None else now, "repos": repos}))


def pr(n, status="open", branch="x", title="title", url=None):
    return {"number": n, "title": title, "url": url or f"https://h/pr/{n}", "status": status, "branch": branch}


def test_pr_text_shortens_title_before_status():
    p = pr(7, "draft", title="a long title here", url="https://h/7")
    assert hud.pr_text(p, 100, color=False) == "#7 - https://h/7 - a long title here - draft"
    assert hud.pr_text(p, 38, color=False) == "#7 - https://h/7 - a long tit… - draft"
    assert len(hud.pr_text(p, 38, color=False)) == 38
    assert hud.pr_text(p, 10, color=False) == "#7 - https://h/7 - draft"
    assert hud.pr_text(pr(7, title=""), 100, color=False) == "#7 - https://h/pr/7 - open"


def test_render_pr_rows_task_branch_first_and_overflow(proj):
    make_task(proj, "0001", repos=["angon_src"], branch="feature/0001-t")
    cache(proj, {"angon_src": [pr(1), pr(2), pr(3), pr(4, branch="feature/0001-t", status="mergeable"), pr(5)], "other": [pr(9)]})
    lines = hud.render(STDIN, proj, 100, color=False)
    assert lines[-4:] == ["#4 - https://h/pr/4 - title - mergeable", "#1 - https://h/pr/1 - title - open",
                          "#2 - https://h/pr/2 - title - open", "+3 PRs"]


def test_render_pr_row_retarget(proj):
    cache(proj, {"angon_src": [pr(5, status="retarget")]})
    assert hud.render(STDIN, proj, 100, color=False)[-1] == "#5 - https://h/pr/5 - title - retarget"


def test_render_pr_rows_of_all_repos(proj):
    make_task(proj, "0001", repos=["angon_src"], branch="feature/0001-t")
    cache(proj, {"angon_src": [pr(1)], "other": [pr(9)]})
    assert hud.render(STDIN, proj, 100, color=False)[-2:] == ["#1 - https://h/pr/1 - title - open", "#9 - https://h/pr/9 - title - open"]


def test_render_pr_rows_without_task_or_task_repos(proj):
    cache(proj, {"angon_src": [pr(1)]})
    assert hud.render(STDIN, proj, 100, color=False)[-1] == "#1 - https://h/pr/1 - title - open"  # no task in progress
    make_task(proj, "0002")
    assert hud.render(STDIN, proj, 100, color=False)[-1] == "#1 - https://h/pr/1 - title - open"  # the shown task has no repo


def test_render_pr_rows_not_shown_when_too_old(proj):
    make_task(proj, "0001", repos=["angon_src"], branch="feature/0001-t")
    cache(proj, {"angon_src": [pr(1)]}, now=time.time() - prs.SHOW_MAX_AGE - 5)
    assert not any("#1" in line for line in hud.render(STDIN, proj, 100, color=False))


def test_render_starts_refresh_without_task_repos(proj, tmp_path, monkeypatch):
    called = []
    monkeypatch.setattr(prs, "ensure_fresh", lambda *a, **k: called.append(a))
    hud.render(STDIN, proj, 100, color=False)
    assert called


def test_render_ignores_malformed_cache_entries(proj):
    make_task(proj, "0001", repos=["angon_src"], branch="feature/0001-t")
    cache(proj, {"angon_src": [{"number": 1}, "x", pr(2)]})
    assert hud.render(STDIN, proj, 100, color=False)[-1] == "#2 - https://h/pr/2 - title - open"


def test_render_starts_refresh_and_does_not_wait_for_gh(proj, tmp_path, monkeypatch):
    monkeypatch.setattr(prs, "ensure_fresh", REAL_ENSURE_FRESH)
    log = fake_gh(tmp_path, monkeypatch, "sleep 3\n" + gh_prints(GH_JSON[2:3]))
    make_task(proj, "0001", repos=["angon_src"], branch="feature/0001-t")
    t0 = time.time()
    first = hud.render(STDIN, proj, 100, color=False)
    assert time.time() - t0 < 2.5 and not any("#3" in line for line in first)
    hud.render(STDIN, proj, 100, color=False)  # inside GUARD: no second spawn
    assert wait_for(prs.state_path(proj), 20)
    assert log.read_text().count("pr list") == 1
    assert hud.render(STDIN, proj, 100, color=False)[-1] == "#3 - https://x/3 - fine - mergeable"


def test_render_with_failing_gh_has_no_rows(proj, tmp_path, monkeypatch):
    monkeypatch.setattr(prs, "ensure_fresh", REAL_ENSURE_FRESH)
    fake_gh(tmp_path, monkeypatch, "exit 1")
    make_task(proj, "0001", repos=["angon_src"], branch="feature/0001-t")
    hud.render(STDIN, proj, 100, color=False)
    assert wait_for(prs.state_path(proj), 20)
    assert hud.render(STDIN, proj, 100, color=False) == ["0001 · Task 0001 · next: write the thing", "Opus · ctx 34%", "src feature/0001-t"]


# ---- the module

@pytest.fixture
def rendered(project):
    project.config(components=ALL_COMPONENTS + ["hud"], repos=[])
    project.angon("render")
    return project


def statusline(project, stdin, env=None):
    return run([sys.executable, str(project.root / ".claude/angon/bin/statusline.py")], stdin=stdin,
               env={"CLAUDE_PROJECT_DIR": str(project.root), "COLUMNS": "80", **(env or {})})


def test_module_off_by_default(project):
    project.config(components=ALL_COMPONENTS, repos=[])
    project.angon("render")
    assert not project.exists(".claude/angon/bin/statusline.py")
    assert "statusLine" not in json.loads(project.read(".claude/settings.json"))


def test_module_renders_settings_and_script(rendered):
    sl = json.loads(rendered.read(".claude/settings.json"))["statusLine"]
    assert sl == {"type": "command", "command": 'python3 "$CLAUDE_PROJECT_DIR/.claude/angon/bin/statusline.py"',
                  "refreshInterval": 30}
    assert rendered.exists(".claude/angon/lib/angon/hud.py")


def test_hud_requires_tasks_and_handoff(project):
    project.config(components=["core", "hud"], repos=[])
    project.angon("render")
    assert project.exists(".claude/angon/bin/statusline.py") and project.exists(".claude/angon/bin/tasks.py")
    assert project.exists(".claude/skills/angon-handoff/SKILL.md")


def test_script_prints_hud(rendered):
    make_task(rendered.root, "0001", title="Login")
    out = statusline(rendered, json.dumps(STDIN), {"NO_COLOR": "1"}).stdout
    assert out == "0001 · Login · next: write the thing\nOpus · ctx 34%\n"


@pytest.mark.parametrize("stdin", ["", "not json", "{}", '{"context_window": {"used_percentage": null}}'])
def test_script_tolerates_bad_stdin(rendered, stdin):
    proc = subprocess.run([sys.executable, str(rendered.root / ".claude/angon/bin/statusline.py")], input=stdin,
                          capture_output=True, text=True, env={"CLAUDE_PROJECT_DIR": str(rendered.root)})
    assert proc.returncode == 0 and "ctx -" in hud.ANSI_RE.sub("", proc.stdout) and proc.stderr == ""


# ---- colours (task #0075)

def test_task_line_colors():
    meta = {"id": "0066", "title": "hud"}
    dot = "\033[2m · \033[0m"
    assert hud.task_line(meta, "do x") == f"\033[1;36m0066\033[0m{dot}hud{dot}\033[2mnext: \033[0mdo x"
    assert hud.task_line(meta, None) == f"\033[1;36m0066\033[0m{dot}hud"


def test_git_lines_colors(proj):
    make_task(proj, "0001", repos=["angon_src"], branch="feature/0001-other")
    (proj / "angon_src/a").write_text("2")
    line = hud.render(STDIN, proj, 100)[-1]
    assert line == ("\033[2msrc \033[0m\033[1;31mfeature/0001-t\033[0m\033[33m*\033[0m"
                    "\033[2m ≠ task branch \033[0mfeature/0001-other")


def test_git_lines_clean_right_branch_only_green(proj):
    make_task(proj, "0001", repos=["angon_src"], branch="feature/0001-t")
    assert hud.render(STDIN, proj, 100)[-1] == "\033[2msrc \033[0m\033[32mfeature/0001-t\033[0m"


DASH = "\033[2m - \033[0m"


@pytest.mark.parametrize("status,code", [("mergeable", "32"), ("conflicts", "31"), ("draft", "2"), ("retarget", "1;35")])
def test_pr_text_status_colors(status, code):
    text = hud.pr_text(pr(7, status, title="t", url="https://h/7"), 100)
    assert text == f"\033[36m#7\033[0m{DASH}\033[94mhttps://h/7\033[0m{DASH}t{DASH}\033[{code}m{status}\033[0m"


def test_pr_text_open_is_plain_and_title_shortening_keeps_status():
    p = pr(7, "conflicts", title="a long title here", url="https://h/7")
    assert hud.pr_text(pr(7, "open", title="t", url="https://h/7"), 100) == \
        f"\033[36m#7\033[0m{DASH}\033[94mhttps://h/7\033[0m{DASH}t{DASH}open"
    text = hud.pr_text(p, 38)
    assert len(hud.ANSI_RE.sub("", text)) == 38 and text.endswith("\033[31mconflicts\033[0m")


def test_render_no_color_is_plain(proj):
    make_task(proj, "0001", repos=["angon_src"], branch="feature/0001-other")
    cache(proj, {"angon_src": [pr(1, "mergeable")]})
    assert "\033" not in "".join(hud.render(STDIN, proj, 100, color=False))
    assert hud.render(STDIN, proj, 100, color=False)[0] == "0001 · Task 0001 · next: write the thing"


def test_fit_cuts_by_visible_width_and_closes_colour():
    line = "\033[1;36m0066\033[0m · \033[2mnext: a long step here\033[0m"
    cut = hud.fit(line, 11)
    assert hud.ANSI_RE.sub("", cut) == "0066 · nex…"
    assert hud.ANSI_RE.findall(cut)[-1] == "\033[0m" and cut.startswith("\033[1;36m0066")
    assert hud.fit("abcdefghij", 6) == "abcde…"  # no colour: no reset added


def test_render_narrow_columns_with_colors(proj):
    make_task(proj, "0001", title="x" * 80, repos=["angon_src"], branch="feature/0001-t")
    lines = hud.render(STDIN, proj, 40)
    assert all(len(hud.ANSI_RE.sub("", line)) <= 40 for line in lines)
    assert hud.ANSI_RE.sub("", lines[0]).endswith("…")


def test_render_cut_inside_dim_part_closes_colour(proj):
    make_task(proj, "0001", title="T", repos=["angon_src"], branch="feature/0001-t")
    line = hud.render(STDIN, proj, 15)[0]  # cut inside the dim `next:` part
    assert hud.ANSI_RE.sub("", line) == "0001 · T · nex…" and hud.ANSI_RE.findall(line)[-1] == "\033[0m"


def test_model_line_colors():
    line = hud.model_ctx_line({"model": {"display_name": "Opus"}, "context_window": {"used_percentage": 34}})
    assert line == "\033[1;32mOpus\033[0m\033[2m · \033[0m\033[2mctx \033[0m\033[32m34%\033[0m"


def test_render_no_color_text_unchanged(proj):
    make_task(proj, "0001", title="Login", repos=["angon_src"], branch="feature/0001-t")
    cache(proj, {"angon_src": [pr(4, "mergeable", title="t", url="https://h/4")]})
    assert hud.render(STDIN, proj, 100, color=False) == [
        "0001 · Login · next: write the thing", "Opus · ctx 34%", "src feature/0001-t", "#4 - https://h/4 - t - mergeable"]


# ---- session cost without rate_limits (task #0326)

API_KEY_STDIN = {"session_id": "s1", "model": {"display_name": "Opus"}, "context_window": {"used_percentage": 34},
                 "cost": {"total_cost_usd": 1.2345, "total_duration_ms": 60000}}


@pytest.mark.parametrize("cost, warn, expected", [
    (1.2345, None, "\033[2m$1.23\033[0m"),
    (0.6, 1, "\033[2m$0.60\033[0m"),
    (0.7, 1, "\033[33m$0.70\033[0m"),
    (1, 1, "\033[1;31m$1.00\033[0m"),
    (2.5, 1, "\033[1;31m$2.50\033[0m"),
])
def test_cost_text_levels(cost, warn, expected):
    assert hud.cost_text({"cost": {"total_cost_usd": cost}}, warn) == expected


@pytest.mark.parametrize("data", [{}, {"cost": None}, {"cost": 3}, {"cost": {}}, {"cost": {"total_cost_usd": None}},
                                  {"cost": {"total_cost_usd": "1.2"}}, {"cost": {"total_cost_usd": True}}])
def test_cost_text_nothing_without_a_number(data):
    assert hud.cost_text(data, 5) == ""


def test_cost_text_no_color():
    assert hud.cost_text({"cost": {"total_cost_usd": 12}}, 1, color=False) == "$12.00"


def test_cost_warn_usd_config(tmp_path):
    cfg = tmp_path / ".claude/angon.config.json"
    cfg.parent.mkdir()
    assert hud.cost_warn_usd(tmp_path) is None
    for value, expected in [(5, 5), (2.5, 2.5), (None, None), (0, None), (-1, None), ("3", None), (True, None)]:
        cfg.write_text(json.dumps({"hud": {"cost_warn_usd": value}}))
        assert hud.cost_warn_usd(tmp_path) == expected


def test_render_shows_cost_without_rate_limits(proj):
    assert hud.render(API_KEY_STDIN, proj, 100, color=False)[0] == "Opus · ctx 34% · $1.23"


def test_render_cost_warn_from_config(proj):
    (proj / ".claude/angon.config.json").write_text(json.dumps({"repos": [], "hud": {"cost_warn_usd": 1}}))
    assert hud.render(API_KEY_STDIN, proj, 100)[0].endswith("\033[2m · \033[0m\033[1;31m$1.23\033[0m")


def test_render_rate_limits_win_over_cost(proj):
    reset = time.time() + 3600
    data = {**API_KEY_STDIN, "rate_limits": {"five_hour": {"used_percentage": 72, "resets_at": reset},
                                             "seven_day": {"used_percentage": 31, "resets_at": reset + 86400}}}
    line = hud.render(data, proj, 100, color=False)[0]
    assert line == f"Opus · ctx 34% · 5h 72% ↻{time.strftime('%H:%M', time.localtime(reset))} · 7d 31%"


def test_render_without_cost_and_rate_limits_unchanged(proj):
    assert hud.render(STDIN, proj, 100, color=False)[0] == "Opus · ctx 34%"


@pytest.mark.parametrize("value", [0, -1, "5", True])
def test_cost_warn_usd_must_be_a_positive_number(project, value):
    project.config(hud={"cost_warn_usd": value})
    proc = project.angon("render", check=False)
    assert proc.returncode == 1 and "hud.cost_warn_usd must be a positive number" in proc.stderr


@pytest.mark.parametrize("value", [None, 5, 2.5])
def test_cost_warn_usd_accepts_null_and_numbers(project, value):
    project.config(hud={"cost_warn_usd": value})
    assert project.angon("render", check=False).returncode == 0


def test_max_prs_config(tmp_path):
    cfg = tmp_path / ".claude/angon.config.json"
    cfg.parent.mkdir()
    assert hud.max_prs(tmp_path) == 3
    for value, expected in [(0, 0), (1, 1), (50, 50), (-1, 3), ("2", 3), (True, 3), (1.5, 3), (None, 3), ([], 3)]:
        cfg.write_text(json.dumps({"hud": {"max_prs": value}}))
        assert hud.max_prs(tmp_path) == expected


@pytest.mark.parametrize("hud_cfg, expected", [
    ({}, ["#1", "#2", "#3", "+2 PRs"]),
    ({"max_prs": 1}, ["#1", "+4 PRs"]),
    ({"max_prs": 5}, ["#1", "#2", "#3", "#4", "#5"]),
    ({"max_prs": 0}, []),
    ({"max_prs": "x", "pr_authors": 5}, ["#1", "#2", "#3", "+2 PRs"]),  # bad values: the status line uses the default
])
def test_render_max_prs(proj, monkeypatch, hud_cfg, expected):
    (proj / ".claude/angon.config.json").write_text(json.dumps({"repos": [], "hud": hud_cfg}))
    cache(proj, {"angon_src": [pr(n) for n in range(1, 6)]})
    refreshes = []
    monkeypatch.setattr(prs, "ensure_fresh", lambda *a, **k: refreshes.append(a))
    lines = hud.render(STDIN, proj, 100, color=False)
    assert [line.split(" - ")[0] for line in lines if line.startswith("#") or line.endswith(" PRs")] == expected
    assert len(refreshes) == 1  # also with max_prs 0: the retarget reminder reads the cache


BAD_PR_CONFIG = [({"max_prs": v}, "hud.max_prs must be an integer >= 0") for v in (-1, "3", True, 1.5, None)] + [
    ({"pr_authors": v}, "hud.pr_authors must be a non-empty list") for v in ([], "bob", [""], ["bob", 1], {"a": 1}, False)]


@pytest.mark.parametrize("hud_cfg, message", BAD_PR_CONFIG)
def test_bad_pr_config_stops_render_and_apply_config(project, hud_cfg, message):
    project.config(hud=hud_cfg)
    config = project.root / ".claude/angon.config.json"
    draft = project.root / "draft.json"
    draft.write_text(config.read_text())
    for args in (["render"], ["apply-config", str(draft)]):
        proc = project.angon(*args, check=False)
        assert proc.returncode == 1 and message in proc.stderr


@pytest.mark.parametrize("hud_cfg", [{"pr_authors": None}, {"pr_authors": ["@me", "bob"]}, {"max_prs": 0}, {"max_prs": 7}])
def test_good_pr_config_renders(project, hud_cfg):
    project.config(hud=hud_cfg)
    assert project.angon("render", check=False).returncode == 0


# ---- failed checks in the PR line (task #0329)

def failing(*names, status="open", title="title", url="https://h/7"):
    return {**pr(7, status, title=title, url=url), "failed_checks": [{"name": n, "url": f"https://c/{i}"}
                                                                     for i, n in enumerate(names)]}


def visible(text):
    return hud.ANSI_RE.sub("", text)


def links_balanced(text):
    """Every OSC 8 link that opens is closed before the next one and before the end."""
    marks = [m != "\033]8;;\a" for m in re.findall(r"\033\]8;;[^\a]*\a", text)]
    return marks == [True, False] * (len(marks) // 2)


@pytest.mark.parametrize("status, expected", [
    ("open", "✗ lint"), ("mergeable", "✗ lint"), ("draft", "draft · ✗ lint"), ("conflicts", "conflicts · ✗ lint"),
    ("retarget", "retarget · ✗ lint")])
def test_pr_text_failed_check_and_status(status, expected):
    p = failing("lint", status=status)
    assert hud.pr_text(p, 100, color=False) == f"#7 - https://h/7 - title - {expected}"
    assert visible(hud.pr_text(p, 100)) == f"#7 - https://h/7 - title - {expected}"


def test_pr_text_failed_check_colours_and_links():
    text = hud.pr_text(failing("lint", "b", "c", "d", status="conflicts"), 100)
    link = "\033]8;;https://c/{}\a\033[31m{}\033[0m\033]8;;\a"
    comma = "\033[2m, \033[0m"
    assert text.endswith("\033[31mconflicts\033[0m\033[2m · \033[0m\033[31m✗ \033[0m" + comma.join(
        link.format(i, n) for i, n in enumerate(["lint", "b", "c"])) + "\033[2m +1\033[0m")


def test_pr_text_check_without_url_is_plain_text():
    p = {**pr(7), "failed_checks": [{"name": "a", "url": ""}, {"name": "b"}, {"name": "c", "url": None}]}
    text = hud.pr_text(p, 100)
    assert "\033]8" not in text and visible(text).endswith("✗ a, b, c")


def test_check_names_are_cut_in_the_middle():
    names = ["integration-tests (windows-latest)", "integration-tests (ubuntu-latest)", "x" * 20]
    assert hud.pr_text(failing(*names), 150, color=False).endswith(
        "✗ integratio…s-latest), integratio…u-latest), " + "x" * 20)


@pytest.mark.parametrize("columns, expected", [
    (60, "#7 - https://h/7 - a long title of … - ✗ aaaa, bbbb, cccc +2"),
    (43, "#7 - https://h/7 - ✗ aaaa, bbbb, cccc +2"),
    (36, "#7 - https://h/7 - ✗ aaaa, bbbb +3"),
    (28, "#7 - https://h/7 - ✗ aaaa +4"),
    (10, "#7 - https://h/7 - ✗ aaaa +4"),  # one name is always attempted, fit cuts the line
])
def test_pr_text_title_goes_first_then_names(columns, expected):
    p = failing("aaaa", "bbbb", "cccc", "dddd", "eeee", title="a long title of the pull request")
    got = hud.pr_text(p, columns, color=False)
    assert got == expected


@pytest.mark.parametrize("columns", [20, 40, 80, 100, 150])
@pytest.mark.parametrize("count", [1, 3, 5])
@pytest.mark.parametrize("status", ["mergeable", "conflicts"])
def test_render_failed_checks_fit_the_width(proj, columns, count, status):
    names = [f"integration-tests ({n}-latest)" for n in ("windows", "ubuntu", "macos", "debian", "alpine")][:count]
    url = "https://github.com/some-owner/some-repository/pull/1234"
    cache(proj, {"angon_src": [failing(*names, status=status, title="t" * 90, url=url)]})
    line = hud.render(STDIN, proj, columns)[-1]
    plain = hud.render(STDIN, proj, columns, color=False)[-1]
    assert visible(line) == plain and len(plain) <= columns and "\033" not in plain
    assert links_balanced(line) and (hud.ANSI_RE.findall(line) or [hud.RESET])[-1] in (hud.RESET, "\033]8;;\a")
    if columns >= 80:
        assert "✗ in" in plain  # at 80 the long url and `conflicts` leave room for a part of one name
    if columns >= 100:
        assert "✗ integratio…s-latest)" in plain
    if columns == 150:
        shown = plain.split("✗ ")[1]
        assert shown.count("…") == min(count, 3) and shown.endswith(" +2") == (count == 5)


def test_fit_closes_a_cut_link():
    line = "ab \033]8;;https://c/1\a\033[31mlint\033[0m\033]8;;\a, \033]8;;https://c/2\a\033[31mbuild\033[0m\033]8;;\a"
    assert hud.fit(line, 14) == line  # the url does not count
    cut = hud.fit(line, 6)
    assert visible(cut) == "ab li…" and links_balanced(cut) and "https://c/2" not in cut
    assert visible(hud.fit(line, 12)) == "ab lint, bu…" and links_balanced(hud.fit(line, 12))
    unclosed = hud.fit("\033]8;;https://c/1\aabcdef", 4)
    assert unclosed == "\033]8;;https://c/1\aabc…\033]8;;\a"


def test_control_characters_in_checks_are_stripped():
    evil = {"name": "li\033]8;;https://evil\ant\n\x9b31m", "url": "https://c/1\a\033[2J\x9c\r"}
    text = hud.pr_text({**pr(7), "failed_checks": [evil]}, 200)
    assert "\033]8;;https://c/1[2J\a\033[31mli]8;;http…evilnt31m\033[0m\033]8;;\a" in text
    assert not re.search(r"[\x00-\x1f\x7f-\x9f]", hud.pr_text({**pr(7), "failed_checks": [evil]}, 200, color=False))
    assert links_balanced(text)


@pytest.mark.parametrize("checks", [None, [], "lint", {"name": "a"}, 5, [1, None, {}, {"name": 3}, {"url": "u"}]])
def test_pr_line_with_a_broken_failed_checks_entry_is_as_before(checks):
    for color in (True, False):
        assert hud.pr_text({**pr(7), "failed_checks": checks}, 100, color) == hud.pr_text(pr(7), 100, color)


@pytest.mark.parametrize("value", [None, "true", 1, 0, []])
def test_show_failed_checks_must_be_a_bool(project, value):
    project.config(hud={"show_failed_checks": value})
    draft = project.root / "draft.json"
    draft.write_text((project.root / ".claude/angon.config.json").read_text())
    for args in (["render"], ["apply-config", str(draft)]):
        proc = project.angon(*args, check=False)
        assert proc.returncode == 1 and "hud.show_failed_checks must be true or false" in proc.stderr


@pytest.mark.parametrize("value", [True, False])
def test_show_failed_checks_accepts_a_bool(project, value):
    project.config(hud={"show_failed_checks": value})
    assert project.angon("render", check=False).returncode == 0


# ---- short PR links (hud.short_pr_links, task #0348)

def test_short_pr_link_replaces_the_url():
    p = pr(7, "mergeable", title="a long title here", url="https://h/7")
    text = hud.pr_text(p, 100, name="web#7")
    assert visible(text) == "web#7 - a long title here - mergeable" and links_balanced(text)
    assert text.startswith("\033]8;;https://h/7\a\033[36mweb#7\033[0m\033]8;;\a")
    assert visible(hud.pr_text(p, 29, name="web#7")) == "web#7 - a long t… - mergeable"
    assert visible(hud.pr_text(p, 10, name="web#7")) == "web#7 - mergeable"


def test_without_colours_the_url_stays():
    assert hud.pr_text(pr(7), 100, color=False, name="web#7") == hud.pr_text(pr(7), 100, color=False)


def short_links(proj, *repos):
    config = {"repos": [{"name": n, "alias": a} for n, a in repos], "hud": {"short_pr_links": True}}
    (proj / ".claude/angon.config.json").write_text(json.dumps(config))


def test_short_pr_links_name_the_repo_when_there_are_several(proj):
    cache(proj, {"angon_src": [pr(7)], "web": [pr(7, "draft", url="https://h/web/7")]})
    short_links(proj, ("angon_src", "src"), ("web", None))
    lines = hud.render(STDIN, proj, 100)
    assert [visible(line) for line in lines[-2:]] == ["src#7 - title - open", "web#7 - title - draft"]
    assert "https://h/pr/7" in lines[-2] and "https://h/web/7" in lines[-1]
    short_links(proj, ("angon_src", "src"))
    assert "#7 - title - open" in [visible(line) for line in hud.render(STDIN, proj, 100)]


@pytest.mark.parametrize("value", [None, False, "yes", 1])
def test_without_short_pr_links_the_line_is_as_before(proj, value):
    cache(proj, {"angon_src": [pr(7)]})
    before = hud.render(STDIN, proj, 100)
    config = json.loads((proj / ".claude/angon.config.json").read_text())
    (proj / ".claude/angon.config.json").write_text(json.dumps(config | {"hud": {"short_pr_links": value}}))
    assert hud.render(STDIN, proj, 100) == before


@pytest.mark.parametrize("columns", [12, 30, 60])
def test_short_pr_links_fit_the_width(proj, columns):
    short_links(proj, ("angon_src", "src"), ("web", "web"))
    cache(proj, {"angon_src": [failing("lint", "build", "test", status="conflicts", title="t" * 90)]})
    line = hud.render(STDIN, proj, columns)[-1]
    assert len(visible(line)) <= columns and visible(line).startswith("src#7 - ") and links_balanced(line)


def test_short_pr_link_strips_control_characters_of_the_url():
    text = hud.pr_text(pr(7, url="https://h/7\a\033[2J"), 100, name="#7")
    assert text.startswith("\033]8;;https://h/7[2J\a") and links_balanced(text)


def test_short_pr_link_keeps_the_failed_checks():
    p = {**pr(7, "conflicts", title="t", url="https://h/7"), "failed_checks": [{"name": "lint", "url": "https://c/1"}]}
    text = hud.pr_text(p, 100, name="#7")
    assert visible(text) == "#7 - t - conflicts · ✗ lint" and "https://c/1" in text and links_balanced(text)


@pytest.mark.parametrize("value", [None, "true", 1, 0, []])
def test_short_pr_links_must_be_a_bool(project, value):
    project.config(hud={"short_pr_links": value})
    draft = project.root / "draft.json"
    draft.write_text((project.root / ".claude/angon.config.json").read_text())
    for args in (["render"], ["apply-config", str(draft)]):
        proc = project.angon(*args, check=False)
        assert proc.returncode == 1 and "hud.short_pr_links must be true or false" in proc.stderr


# ---- contract drift (ADR 0013 section 5, task #0086)

@pytest.fixture
def cproj(tmp_path):
    """api provides `items` (openapi.json), web keeps a copy api.json; in sync on main."""
    cfg = {"repos": [{"name": "svc-api", "alias": "api", "path": "api"}, {"name": "web", "path": "web"}],
           "contracts": {"items": {"type": "openapi", "provider": "api", "source": "openapi.json",
                                   "consumers": [{"repo": "web", "copy": "api.json"}]}}}
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude/angon.config.json").write_text(json.dumps(cfg))
    git_repo(tmp_path / "api", {"openapi.json": "{}\n"})
    git_repo(tmp_path / "web", {"api.json": "{}\n"})
    return tmp_path


def state(root, results):
    check.write_state(root, load_config(root), results)


def test_contract_line_only_on_drift_or_missing(cproj):
    assert hud.render(STDIN, cproj, 100, color=False) == ["Opus · ctx 34%"]  # no state file
    state(cproj, {"items": {"web": "ok"}})
    assert hud.render(STDIN, cproj, 100, color=False) == ["Opus · ctx 34%"]
    state(cproj, {"items": {"web": "pending 0001"}})  # a planned change half merged: no alarm
    assert hud.render(STDIN, cproj, 100, color=False) == ["Opus · ctx 34%"]
    state(cproj, {"items": {"web": "drift", "api2": "missing"}, "other": {"web": "ok"}})
    assert hud.render(STDIN, cproj, 100, color=False) == [
        "Opus · ctx 34%", "contract drift: items → api2 missing, items → web drift"]


def test_contract_line_colours(cproj):
    state(cproj, {"items": {"web": "drift"}})
    assert hud.contract_line(cproj, load_config(cproj)) == (
        "\033[2mcontract drift: \033[0m\033[1;31mitems → web drift\033[0m")


def test_contract_line_hidden_when_the_state_file_is_stale(cproj):
    state(cproj, {"items": {"web": "drift"}})
    (cproj / "web/api.json").write_text("{\"x\": 1}\n")
    run(["git", "-C", str(cproj / "web"), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", "moved"])
    assert hud.contract_line(cproj, load_config(cproj)) is None


def test_contract_line_never_runs_the_check(cproj, monkeypatch):
    monkeypatch.setattr(check, "binding_check", lambda *a, **k: 1 / 0)
    state(cproj, {"items": {"web": "drift"}})
    assert hud.render(STDIN, cproj, 100, color=False)[-1] == "contract drift: items → web drift"


def test_no_contracts_no_line_and_no_state_file(proj):
    state_file = proj / ".claude/angon/state/contracts.json"
    assert hud.contract_line(proj, load_config(proj)) is None
    assert not state_file.exists()


def test_render_touches_the_session_heartbeat(proj):
    """Task #0109: every statusLine call marks its session as active (angon.sessions)."""
    hud.render({**STDIN, "session_id": "sess-1"}, proj, 100, color=False)
    assert (proj / ".claude/angon/state/sessions/sess-1").exists()
    hud.render(STDIN, proj, 100, color=False)  # no session id: nothing written
    assert [p.name for p in (proj / ".claude/angon/state/sessions").iterdir()] == ["sess-1"]
