"""The install wizard (ADR 0023, task #0148): questions, packages, the draft it writes, --preset, --reconfigure."""
import io
import json
import types

import pytest

from angon import cli
from angon.config import wizard
from conftest import TWO_REPOS, git_repo

DRAFT = "notes/angon.config.draft.json"


def drive(root, answers, **kw):
    """run_wizard with scripted answers; a question too many raises StopIteration."""
    out = []
    draft = wizard.run_wizard(root, iter(answers).__next__, out.append, **kw)
    return draft, "\n".join(out)


def written(project):
    return json.loads(project.read(DRAFT))


def greenfield(root, **over):
    return {"schema_version": 3, "project_name": root.name, "language": "English", "packages": ["recommended"],
            "components": [], "conventions": {"git": "commit", "work_mode": "roadmap"}, "env": {"access": "forbidden"}, "repos": [], **over}


class Tty(io.StringIO):
    def isatty(self):
        return True


def test_enter_everywhere_without_repos_writes_the_greenfield_draft(project):
    draft, out = drive(project.root, [""] * 3)  # language, Q0 defaults, write: no other question
    assert draft == written(project) == greenfield(project.root)
    assert list(written(project)) == ["schema_version", "project_name", "language", "packages", "components",
                                      "conventions", "env", "repos"]
    assert "No repos yet (greenfield)" in out and f"wrote {DRAFT}" in out


def test_a_detected_database_adds_the_databases_package(project):
    git_repo(project.root / "svc", {"alembic.ini": "", "pyproject.toml": "[project]\n"})
    draft, out = drive(project.root, ["", "2", "", "", "", "", ""])
    assert draft["packages"] == ["recommended", "databases"]
    assert "(detected: svc/alembic.ini)" in out and "Found 1 repo: svc (python, alembic)" in out


@pytest.mark.parametrize("change, packages", [
    ("+statusline", ["recommended", "statusline"]),
    ("-services", ["tasks", "guards", "specialists", "maps", "docs", "environment", "adaptation"]),
])
def test_plus_and_minus_change_the_packages(project, change, packages):
    draft, _ = drive(project.root, ["", "2", change, "", "", "", "", ""])
    assert draft["packages"] == packages


def test_removing_a_needed_package_is_refused(project):
    draft, out = drive(project.root, ["", "2", "-tasks", "", "", "", "", ""])
    assert "tasks is still needed by: guards, services, adaptation (their components require it)" in out
    assert draft["packages"] == ["recommended"]
    draft, out = drive(project.root, ["n", "", "2", "-environment", "", "", "", "", ""])
    assert "environment is still needed by: services" in out and draft["packages"] == ["recommended"]


def test_the_work_mode_is_asked_after_the_git_level(project):
    """Task #0325: roadmap planning or single tickets, right after the git question; tickets is written as answered."""
    draft, out = drive(project.root, ["", "2", "", "", "tickets", "", ""])
    assert draft["conventions"] == {"git": "commit", "work_mode": "tickets"}
    assert out.index("How much git may") < out.index("Where does your work come from?") < out.index(".env files")
    assert "tickets" in out and "roadmap" in out


def test_without_tasks_the_work_mode_is_not_asked(project):
    draft, out = drive(project.root, ["", "2", "-guards -services -adaptation -tasks", "", "", "", ""])
    assert draft["conventions"] == {"git": "commit"} and "Where does your work come from?" not in out


def test_without_environment_the_env_question_is_not_asked(project):
    draft, out = drive(project.root, ["", "2", "-environment -services", "", "", "", ""])
    assert draft["packages"] == ["tasks", "guards", "specialists", "maps", "docs", "adaptation"] and "env" not in draft
    assert ".env files" not in out


def test_adding_a_package_without_what_it_needs_is_refused(project):
    draft, out = drive(project.root, ["", "2", "-guards -services -adaptation -tasks", "+statusline", "", "", "", ""])
    assert "statusline needs tasks: add it too." in out
    assert draft["packages"] == ["specialists", "maps", "docs", "environment"]


def test_bad_answers_are_asked_again(project):
    draft, out = drive(project.root, ["", "2", "+foo", "", "7", "push", "", "", ""])
    assert "unknown: +foo" in out and "answer 1-3 or one of ask, commit, push" in out
    assert draft["conventions"] == {"git": "push", "work_mode": "roadmap"}


def test_configure_with_claude_writes_only_language_and_facts(project):
    draft, _ = drive(project.root, ["Polish", "3"])
    assert written(project) == draft == {"schema_version": 3, "project_name": project.root.name,
                                         "language": "Polish", "components": [], "repos": []}


def test_declining_writes_nothing(project):
    draft, out = drive(project.root, ["", "2", "", "", "", "", "n"])
    assert draft is None and "nothing written" in out and not project.exists(DRAFT)


def test_an_existing_draft_is_reused_or_replaced(project):
    (project.root / "notes").mkdir()
    (project.root / DRAFT).write_text('{"x": 1}\n')
    draft, out = drive(project.root, [""])
    assert draft == {"x": 1} and project.read(DRAFT) == '{"x": 1}\n' and "kept" in out
    draft, out = drive(project.root, ["n"] + [""] * 6)
    assert written(project) == greenfield(project.root) and f"replaced {DRAFT}" in out


def test_reconfigure_starts_from_the_config(project):
    repos = [dict(r, git="push") for r in TWO_REPOS]
    cfg = project.config(language="Polish", packages=["recommended", "statusline"], components=[],
                         models={"specialists": "opus"}, env={"access": "local"}, repos=repos)
    draft, out = drive(project.root, [""] * 6, reconfigure=True)
    expected = {**cfg, "conventions": {"git": "push", "work_mode": "roadmap"}, "repos": [dict(r) for r in TWO_REPOS]}
    assert draft == written(project) == expected
    assert "Found" not in out and "How do you want to configure" not in out
    assert "  3) push    commit, push the task branch and open the PR   (default)" in out  # the current level


def test_reconfigure_keeps_a_repo_level_that_differs(project):
    repos = [dict(TWO_REPOS[0], git="ask"), dict(TWO_REPOS[1])]
    project.config(packages=["recommended"], components=[], repos=repos)
    draft, out = drive(project.root, ["", "", "3", "", "", ""], reconfigure=True)
    assert draft["conventions"] == {"git": "push", "work_mode": "roadmap"} and draft["repos"] == repos
    assert "(own level: svc-api)" in out


def test_repo_copy_keeps_only_the_facts(project):
    git_repo(project.root / "svc", {"package.json": '{"dependencies": {"react": "19"}}', "openspec/specs/a/x": ""})
    draft, out = drive(project.root, ["", "2", "", "", "", "", ""])
    (repo,) = draft["repos"]
    assert repo == {"name": "svc", "path": "svc", "tech": ["node", "react"], "stacks": repo["stacks"],
                    "spec": "openspec"}
    assert draft["packages"] == ["recommended", "openspec"] and "(detected: svc)" in out


def test_summary_lists_the_repo_hooks_and_an_existing_claude_md(project):
    git_repo(project.root / "svc", {"main.py": ""})
    (project.root / "CLAUDE.md").write_text("mine\n")
    _, out = drive(project.root, [""] * 6)
    assert "svc: git hooks pre-push, commit-msg, pre-commit (existing ones chained);" in out
    assert ('they also check your own commits on task branches (feature/0001-...): subject '
            '"[{task_id}] {short description}"; bypass: --no-verify') in out
    assert "existing CLAUDE.md: /angon-init asks, then backs it up to notes/angon_backup/ and replaces it" in out
    assert ".claude/settings.json" not in out.split("existing CLAUDE.md")[1].split("\n")[1]
    assert "Agents may:     commit each green step; push and PR when you ask; never merge; .env: never" in out


def test_preset_answers_everything(project, capsys):
    draft, out = drive(project.root, [], preset="recommended,databases")
    assert draft == greenfield(project.root, packages=["recommended", "databases"])
    assert "packages recommended, databases · git commit · env forbidden · language English" in out
    with pytest.raises(SystemExit):
        drive(project.root, [], preset="foo")
    assert "unknown package or preset 'foo'" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        drive(project.root, [], preset="guards")
    assert "--preset: guards needs tasks" in capsys.readouterr().err


def args(root, preset=None, reconfigure=False):
    return types.SimpleNamespace(project_dir=str(root), preset=preset, reconfigure=reconfigure)


def test_cmd_wizard_needs_a_terminal_without_preset(project, monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    with pytest.raises(SystemExit) as exc:
        wizard.cmd_wizard(args(project.root))
    assert exc.value.code == 1 and "no terminal: use --preset recommended" in capsys.readouterr().err


def test_cmd_wizard_skips_when_a_config_exists(project, monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    project.config()
    wizard.cmd_wizard(args(project.root))
    assert "config exists: no questions" in capsys.readouterr().out and not project.exists(DRAFT)


def test_cmd_wizard_reconfigure_needs_a_config_or_a_draft(project, capsys):
    with pytest.raises(SystemExit):
        wizard.cmd_wizard(args(project.root, reconfigure=True))
    assert "--reconfigure changes an existing config or draft" in capsys.readouterr().err


def test_reconfigure_before_init_starts_from_the_draft(project, monkeypatch):
    """B4: installed, config not applied yet: --reconfigure pre-fills from the draft, no reuse question."""
    git_repo(project.root / "svc", {"main.py": ""})
    drive(project.root, ["Polski", "2", "+statusline", "", "push", "", "local", ""])
    before = written(project)
    draft, out = drive(project.root, [""] * 6, reconfigure=True)
    assert draft == written(project) == before and "reuse it" not in out and "Found" not in out
    monkeypatch.setattr("sys.stdin", Tty("\n\nask\n\n\n\n"))
    wizard.cmd_wizard(args(project.root, reconfigure=True))
    assert written(project) == {**before, "conventions": {"git": "ask", "work_mode": "roadmap"}}


def test_reconfigure_from_a_skeleton_draft_offers_the_default_packages(project):
    drive(project.root, ["Polish", "3"])
    draft, _ = drive(project.root, [""] * 6, reconfigure=True)
    assert draft["language"] == "Polish" and draft["packages"] == ["recommended"]


@pytest.mark.parametrize("stop", [EOFError, KeyboardInterrupt])
def test_ctrl_c_and_ctrl_d_abort_without_a_traceback(project, monkeypatch, capsys, stop):
    """B8: Ctrl-D (EOFError) and Ctrl-C (KeyboardInterrupt) at any prompt."""
    monkeypatch.setattr("sys.stdin", Tty(""))
    def interrupted(prompt=""):
        raise stop
    monkeypatch.setattr("builtins.input", interrupted)
    with pytest.raises(SystemExit) as exc:
        wizard.cmd_wizard(args(project.root))
    assert exc.value.code == 1 and "aborted, nothing written" in capsys.readouterr().err
    assert not project.exists(DRAFT)


def test_cmd_wizard_declined_exits_1(project, monkeypatch):
    monkeypatch.setattr("sys.stdin", Tty("\n2\n\n\n\n\nn\n"))
    with pytest.raises(SystemExit) as exc:
        wizard.cmd_wizard(args(project.root))
    assert exc.value.code == 1 and not project.exists(DRAFT)


def test_interactive_run_through_stdin(project, monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", Tty("Polish\n2\n+statusline\n\npush\ntickets\nlocal\ny\n"))
    assert cli.main(["--project-dir", str(project.root), "wizard"]) == 0
    assert written(project) == greenfield(project.root, language="Polish", packages=["recommended", "statusline"],
                                          conventions={"git": "push", "work_mode": "tickets"}, env={"access": "local"})
    assert "Write this config? [Y/n]" in capsys.readouterr().out


def test_the_preset_draft_passes_apply_config(project):
    git_repo(project.root / "svc", {"pyproject.toml": "[project]\ndependencies = ['fastapi']\n", "alembic.ini": ""})
    drive(project.root, [], preset="recommended")
    assert "created from notes/angon.config.draft.json" in project.angon("apply-config", str(project.root / DRAFT)).stdout


def test_without_guards_nothing_claims_enforcement(project):
    """Task #0154 B5: with the guards package off, the git question and the summary make no enforcement claims."""
    git_repo(project.root / "svc", {"main.py": ""})
    draft, out = drive(project.root, ["", "2", "-guards", "", "", "", "", ""])
    assert "guards" not in draft["packages"] and "recommended" not in draft["packages"]
    assert "enforce it" not in out and "git hooks" not in out
    assert "nothing enforces them (guards package off)" in out
    assert "Agents may:     commit each green step; push and PR when you ask; never merge; .env: never " \
           "(CLAUDE.md rules only: nothing enforces them)" in out


def test_with_guards_the_git_question_names_the_permission_rules(project):
    _, out = drive(project.root, ["", "2", "", "", "", "", ""])
    assert "Claude Code permission rules enforce it" in out and "nothing enforces" not in out


def test_reconfigure_drops_the_stale_repo_facts_line(project):
    """B10: the repos of an existing config already have descriptions and test commands."""
    project.config(packages=["recommended"], components=[], repos=TWO_REPOS)
    _, out = drive(project.root, [""] * 6, reconfigure=True)
    assert "Repos:          svc-api, svc-web\n" in out + "\n" and "descriptions and test commands" not in out
    _, out = drive(project.root, ["n"] + [""] * 6)
    assert "descriptions and test commands: /angon-init" not in out  # greenfield: no repos at all
    git_repo(project.root / "svc", {"main.py": ""})
    (project.root / DRAFT).unlink()
    _, out = drive(project.root, [""] * 6)
    assert "Repos:          svc (descriptions and test commands: /angon-init)" in out


@pytest.mark.parametrize("deps, name", [('{"devDependencies": {"vite": "5"}}', "Vite"),
                                        ('{"dependencies": {"next": "14"}}', "Next.js")])
def test_env_local_with_a_vite_or_next_repo_warns(project, deps, name):
    """B6: such a repo keeps real local secrets in .env.local; the warning names it."""
    git_repo(project.root / "web", {"package.json": deps})
    git_repo(project.root / "api", {"main.py": ""})
    draft, out = drive(project.root, ["", "2", "", "", "", "local", ""])
    assert draft["env"] == {"access": "local"}
    assert f"warning: web uses {name}" in out and "api uses" not in out
    assert "repos[].env_access" in out
    (project.root / DRAFT).unlink()
    _, out = drive(project.root, [""] * 6)
    assert "warning:" not in out  # forbidden: nothing to warn about


# Task #0155: Q0 defaults, fallback A (numbers), the curses picker's pure state and its fallback.

def test_q0_defaults_writes_the_recommended_preset_with_the_asked_language(project):
    git_repo(project.root / "svc", {"alembic.ini": "", "pyproject.toml": "[project]\n"})
    draft, out = drive(project.root, ["Polish", "1", ""])
    (project.root / DRAFT).unlink()
    preset, _ = drive(project.root, [], preset="recommended")
    assert draft == {**preset, "language": "Polish"} and draft["packages"] == ["recommended"]
    assert "  1) defaults" in out and "Write this config? [Y/n]" in out and "Packages" not in out


def test_numbers_toggle_packages(project):
    draft, out = drive(project.root, ["", "2", "9,7", "", "", "", "", ""])
    assert draft["packages"] == ["tasks", "guards", "specialists", "maps", "docs", "environment", "statusline",
                                 "adaptation"]
    assert "   1 [x] tasks" in out and "   9 [ ] statusline" in out and "   9 [x] statusline" in out
    draft, out = drive(project.root, ["n", "", "2", "1 +statusline", "", "", "", "", ""])
    assert "tasks is still needed by: guards, services, statusline, adaptation" in out
    assert draft["packages"] == ["recommended", "statusline"]


def test_the_list_names_what_keeps_a_package(project):
    _, out = drive(project.root, ["", "2", "", "", "", "", ""])
    assert "(needed by: guards, services, adaptation)" in out and "(needed by: services)" in out


def test_move_stays_in_the_list():
    assert [wizard.move(0, -1, 3), wizard.move(1, 1, 3), wizard.move(2, 1, 3)] == [0, 2, 2]


def test_toggle_refuses_like_the_text_question():
    data = wizard.load_packages()
    needs = wizard.packages.needs(data, {n: wizard.component_meta(n).get("requires", [])
                                         for n in wizard.available_components()})
    on = {"tasks", "guards"}
    assert wizard.toggle(data, needs, on, "guards") == ({"tasks"}, None)
    assert wizard.toggle(data, needs, on, "tasks") == (on, "tasks is still needed by: guards (their components "
                                                           "require it). Remove those too, or keep tasks.")
    assert wizard.toggle(data, needs, set(), "statusline") == (set(), "statusline needs tasks: add it too.")
    assert wizard.toggle(data, needs, {"tasks"}, "statusline") == ({"tasks", "statusline"}, None)


class FakeUI:
    """Stands in for the curses picker: answers by value; None = curses failed, the text question follows."""
    def __init__(self, choices, packages):
        self.choices, self.packages_answer, self.seen = list(choices), packages, []

    def choice(self, head, rows, cursor):
        self.seen.append((head[0], rows[cursor]))
        value = self.choices.pop(0)
        return None if value is None else [r.split()[0] for r in rows].index(value)

    def packages(self, head, data, needs, selected, marks):
        self.seen.append((head[0], sorted(selected)))
        return self.packages_answer


def test_the_picker_answers_choices_and_packages(project):
    ui = FakeUI(["here", "push", "tickets"], {"tasks", "statusline"})
    out = []
    draft = wizard.run_wizard(project.root, iter(["", ""]).__next__, out.append, ui=ui)
    assert draft["packages"] == ["tasks", "statusline"]
    assert draft["conventions"] == {"git": "push", "work_mode": "tickets"}
    assert "env" not in draft  # no environment package: no env question
    assert ui.seen[0][1].startswith("defaults") and ui.seen[1][0] == "Which packages?"
    assert "How do you want to configure angon? here" in out and "Which packages? tasks, statusline" in out


def test_a_failed_picker_falls_back_to_the_text_question(project):
    ui = FakeUI(["here", None, None, None], None)
    draft, out = drive(project.root, ["", "", "push", "", "", ""], ui=ui)
    assert draft["conventions"] == {"git": "push", "work_mode": "roadmap"} and "   1 [x] tasks" in out


@pytest.mark.parametrize("term, tty", [("dumb", True), ("", True), ("xterm", False)])
def test_no_curses_without_a_usable_terminal(monkeypatch, term, tty):
    monkeypatch.setenv("TERM", term)
    monkeypatch.setattr("sys.stdin", Tty("") if tty else io.StringIO(""))
    monkeypatch.setattr("sys.stdout", Tty())
    assert wizard.curses_ui() is None
