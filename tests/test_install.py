"""install.sh (task #0148): argument split between the wizard and bootstrap, preconditions before any question,
and the same draft for the same --preset."""
import json
import sys

from conftest import TOOLING, Project, run
from make_fixture import make_fixture

DRAFT = "notes/angon.config.draft.json"


def fixture(root):
    make_fixture(root, bare=True)
    (root / "angon_tooling").symlink_to(TOOLING)
    return root


def install(root, *args):
    return run(["bash", str(root / "angon_tooling" / "install.sh"), *args], cwd=root, stdin="", check=False)


def test_same_preset_gives_byte_identical_drafts(tmp_path):
    drafts = []
    for arm in ("a", "b"):
        root = fixture(tmp_path / arm / "shop")
        out = install(root, "--preset", "recommended")
        assert out.returncode == 0, out.stderr
        assert "installed .claude/skills/angon-init" in out.stdout and "next: 1) `claude` here" in out.stdout
        drafts.append((root / DRAFT).read_bytes())
    assert drafts[0] == drafts[1]
    assert json.loads(drafts[0]) == {
        "schema_version": 3, "project_name": "shop", "language": "English", "packages": ["recommended"],
        "components": [], "conventions": {"git": "commit"}, "env": {"access": "forbidden"},
        "repos": [{"name": n, "path": n, "tech": [], "stacks": []} for n in ("api", "web", "worker")]}


def test_installed_skills_stop_before_any_question(tmp_path):
    root = fixture(tmp_path / "shop")
    assert install(root, "--preset", "recommended").returncode == 0
    (root / DRAFT).unlink()
    out = install(root)
    assert out.returncode == 1 and "--force" in out.stderr and "--reconfigure" not in out.stderr
    assert not (root / DRAFT).exists() and "Language" not in out.stdout


def test_rerun_before_init_names_reconfigure_which_works(tmp_path):
    """B4: installed with a draft, config not applied: the error names --reconfigure, and --reconfigure works."""
    root = fixture(tmp_path / "shop")
    assert install(root, "--preset", "recommended").returncode == 0
    out = install(root)
    assert out.returncode == 1 and "--reconfigure" in out.stderr
    out = install(root, "--reconfigure", "--preset", "recommended,statusline")
    assert out.returncode == 0, out.stderr
    assert json.loads((root / DRAFT).read_text())["packages"] == ["recommended", "statusline"]


def test_errors_come_after_the_stdout_lines(tmp_path):
    """B9: stdout is flushed before an error, so the combined output reads in order."""
    root = fixture(tmp_path / "shop")
    out = run(["bash", "-c", f"{root / 'angon_tooling' / 'install.sh'} --preset recomended 2>&1"], cwd=root,
              stdin="", check=False)
    assert out.returncode == 1
    assert out.stdout.index("Found 3 repos") < out.stdout.index("unknown package or preset 'recomended'")


def test_unknown_argument_and_help(tmp_path):
    root = fixture(tmp_path / "shop")
    out = install(root, "--bogus")
    assert out.returncode == 2 and "usage: ./angon_tooling/install.sh" in out.stderr
    out = install(root, "--help")
    assert out.returncode == 0 and "--reconfigure" in out.stdout and "--preset a,b" in out.stdout
    assert not (root / ".claude").exists()


def test_no_terminal_without_preset_stops(tmp_path):
    root = fixture(tmp_path / "shop")
    out = install(root)
    assert out.returncode == 1 and "no terminal: use --preset recommended" in out.stderr
    assert not (root / ".claude/skills").exists()


def test_reconfigure_writes_the_draft_and_skips_bootstrap(tmp_path):
    project = Project(tmp_path)
    project.config(components=[], packages=["recommended"])
    project.angon("render")
    out = install(project.root, "--reconfigure", "--preset", "recommended,statusline")
    assert out.returncode == 0, out.stderr
    assert json.loads(project.read(DRAFT))["packages"] == ["recommended", "statusline"]
    assert "installed" not in out.stdout


def test_a_config_skips_the_questions(tmp_path):
    project = Project(tmp_path)
    project.config()
    out = install(project.root)
    assert out.returncode == 0 and "config exists: no questions" in out.stdout and not project.exists(DRAFT)
    assert project.exists(".claude/skills/angon-init/SKILL.md")


def test_the_readme_uninstall_snippet_leaves_no_hooks_and_no_generated_files(tmp_path):
    readme = (TOOLING / "README.md").read_text()
    snippet = readme.split("## Uninstall", 1)[1].split("```python\n", 1)[1].split("```", 1)[0]
    root = make_fixture(tmp_path / "shop")["project_dir"]
    (root / "api/.git/hooks/pre-push").write_text("#!/bin/sh\necho mine\n")  # a hook of the user's, chained
    (root / "CLAUDE.md").write_text("my rules\n")  # task #0154 B2: backed up by render --adopt, restored
    run([sys.executable, str(TOOLING / "scripts/angon.py"), "--project-dir", str(root), "render", "--adopt"])
    run([sys.executable, str(root / ".claude/angon/bin/tasks.py"), "build-map"], cwd=root)
    views = ["tasks/STATUS.md", "tasks/tasks_map.json", "tasks/ROADMAP.html"]
    assert all((root / v).exists() for v in views)
    manifest = json.loads((root / ".claude/angon/manifest.json").read_text())
    assert "api" in manifest["git_hooks"] and (root / "api/.git/hooks/pre-push.angon-orig").exists()
    run([sys.executable, "-c", snippet], cwd=root)
    left = [f for f in manifest["files"] + views if (root / f).exists()]
    assert left == ["CLAUDE.md"]  # B3: the generated task views go too; B2: the user's CLAUDE.md is back
    assert (root / "CLAUDE.md").read_text() == "my rules\n"
    assert (root / "api/.git/hooks/pre-push").read_text() == "#!/bin/sh\necho mine\n"
    for repo in manifest["git_hooks"]:
        left = [h.name for h in (root / repo / ".git/hooks").iterdir() if not h.name.endswith(".sample")]
        assert left == (["pre-push"] if repo == "api" else []), (repo, left)
