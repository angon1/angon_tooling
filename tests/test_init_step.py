"""`angon.py init-step` (ADR 0023, task #0149): the mode, the missing keys, the draft it seeds."""
import json
import shutil

from angon import options
from angon.config import wizard
from angon.config.init_step import init_step
from conftest import TOOLING, TWO_REPOS, git_repo

DRAFT = "notes/angon.config.draft.json"
SHOP = TOOLING / "fixtures/shop/angon.config.json"


def keys(step):
    return [f"{i['key']}@{i['repo']}" if "repo" in i else i["key"] for i in step["missing"]]


def write(project, rel, cfg):
    path = project.root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cfg, indent=2))


def test_modes(project):
    mode = lambda: init_step(project.root)["mode"]
    assert mode() == "start"
    git_repo(project.root / "empty-repo")
    assert mode() == "start"
    (project.root / "notes/project_description.md").write_text("x")
    assert mode() == "init"  # a description is read, not re-interviewed (start would)
    git_repo(project.root / "svc", {"main.py": "x = 1\n"})
    (project.root / DRAFT).unlink()
    assert mode() == "adopt"
    wizard.run_wizard(project.root, iter([]).__next__, lambda line: None, preset="recommended")
    draft = json.loads(project.read(DRAFT))
    assert [r["name"] for r in draft["repos"]] == ["svc"]
    assert mode() == "adopt"  # the wizard copied the repo, the facts are not there yet
    draft["repos"][0]["description"] = "Service"
    write(project, DRAFT, draft)
    assert mode() == "init"


def test_a_complete_config_asks_nothing(project):
    (project.root / ".claude").mkdir()
    shutil.copy(SHOP, project.root / ".claude/angon.config.json")
    assert init_step(project.root) == {"config": ".claude/angon.config.json", "mode": "complete", "missing": []}
    assert not project.exists(DRAFT)


def test_an_incomplete_config_seeds_the_draft_as_written(project):
    cfg = project.config(packages=["recommended"], components=[], repos=[dict(r) for r in TWO_REPOS])
    step = init_step(project.root)
    assert step["config"] == DRAFT and step["mode"] == "init" and keys(step) == ["conventions.git", "conventions.work_mode",
                                                                                  "env.access"]
    env = step["missing"][2]
    assert env["question"] and env["why"] and env["default"] == "forbidden" and options.values(env)[0] == "forbidden"
    assert project.read(DRAFT) == json.dumps(cfg, indent=2) + "\n"  # no repos[].git filled in
    (project.root / ".claude/angon.config.json").unlink()
    assert init_step(project.root)["config"] == DRAFT and project.read(DRAFT) == json.dumps(cfg, indent=2) + "\n"


def test_a_config_without_the_work_mode_stays_complete(project):
    """Task #0325: a config written before the question existed works as `roadmap` and is not re-asked."""
    project.config(packages=["recommended"], components=[], repos=[dict(r) for r in TWO_REPOS],
                   conventions={"git": "push"}, env={"access": "forbidden"})
    assert init_step(project.root) == {"config": ".claude/angon.config.json", "mode": "complete", "missing": []}


def test_tickets_asks_for_the_commit_format(project):
    cfg = project.config(packages=["recommended"], components=[], repos=[dict(r) for r in TWO_REPOS],
                         conventions={"git": "push", "work_mode": "tickets"}, env={"access": "forbidden"})
    step = init_step(project.root)
    assert step["mode"] == "init" and keys(step) == ["conventions.commit_format"]
    item = step["missing"][0]
    assert item["ask"] == "init" and "{ticket}" in item["question"] and item["why"]
    cfg["conventions"]["commit_format"] = "JB-{ticket} {short description}"
    write(project, DRAFT, cfg)
    assert init_step(project.root)["mode"] == "complete"
    write(project, DRAFT, {**cfg, "conventions": {"git": "push", "work_mode": "roadmap"}})
    assert init_step(project.root)["mode"] == "complete"  # roadmap: the commit format stays an advanced knob


def test_the_draft_wins_over_the_config(project):
    cfg = project.config(repos=[dict(r) for r in TWO_REPOS], conventions={"git": "push"})
    assert init_step(project.root)["mode"] == "complete"
    write(project, DRAFT, {**cfg, "project_description": ""})
    step = init_step(project.root)
    assert step["config"] == DRAFT and keys(step) == ["project_description"]


def test_nothing_there_writes_the_skeleton(project):
    step = init_step(project.root)
    assert step == {**step, "config": DRAFT, "mode": "start"}
    assert json.loads(project.read(DRAFT)) == wizard.skeleton(project.root, [])
    assert keys(step) == ["language", "packages", "conventions.git", "project_description", "repos"]
    choices = step["missing"][1]["choices"]
    assert choices[0]["value"] == "recommended" and {c["value"] for c in choices} >= {"environment", "databases"}


def test_an_old_schema_stops_with_the_migration(project):
    project.config(schema_version=2)
    out = project.angon("init-step", check=False)
    assert out.returncode == 1 and "schema_version 2" in out.stderr


def test_the_cli_prints_the_step(project):
    assert json.loads(project.angon("init-step").stdout)["mode"] == "start"


def set_key(cfg, key, value):
    *parents, last = key.split(".")
    for p in parents:
        cfg = cfg.setdefault(p, {})
    cfg[last] = value


def test_every_default_gives_the_preset_draft(project, tmp_path):
    """Configure with Claude, answering each choice with its default, ends where --preset recommended starts."""
    wizard.run_wizard(project.root, iter(["", "claude"]).__next__, lambda line: None)
    for _ in range(10):
        asked = [i for i in init_step(project.root)["missing"] if i["ask"] == "wizard"]
        if not asked:
            break
        draft = json.loads(project.read(DRAFT))
        set_key(draft, asked[0]["key"], asked[0]["default"])
        write(project, DRAFT, draft)
    walked = json.loads(project.read(DRAFT))
    preset_dir = tmp_path / "preset"
    preset_dir.mkdir()
    preset = wizard.run_wizard(preset_dir, iter([]).__next__, lambda line: None, preset="recommended")
    choice = ("language", "packages", "conventions", "env")
    assert {k: walked.get(k) for k in choice} == {k: preset.get(k) for k in choice}
