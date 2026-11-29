"""angon.py uninstall / uninstall.sh (task #0176): a plan without --yes; with --yes the generated files, the instance
dir and our git hooks go (a chained hook of the user's is restored), project data stays, install.sh works again."""
import json
import os
import shutil
import sys

from conftest import TOOLING, run
from make_fixture import SOURCE, make_fixture

KEPT = ("tasks", "notes", "docs", "angon_local", ".claude/angon.config.json")
USER_HOOK = "#!/bin/sh\necho mine\n"


def tree(root):
    """{relative path: bytes, or "-> target" for a symlink}; .git internals other than hooks/ are left out."""
    out = {}
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = os.path.relpath(dirpath, root)
        if ".git" in rel_dir.split(os.sep) and not rel_dir.endswith(os.path.join(".git", "hooks")):
            dirnames[:] = [d for d in dirnames if d == "hooks"] if rel_dir.endswith(".git") else []
            continue
        for name in dirnames + filenames:
            path = os.path.join(dirpath, name)
            rel = os.path.normpath(os.path.join(rel_dir, name))
            if os.path.islink(path):
                out[rel] = "-> " + os.readlink(path)
            elif name in filenames:
                out[rel] = open(path, "rb").read()
        dirnames[:] = [d for d in dirnames if not os.path.islink(os.path.join(dirpath, d))]
    return out


def angon(root, *args, check=True):
    return run([sys.executable, str(root / "angon_tooling/scripts/angon.py"), "--project-dir", str(root), *args],
               check=check)


def installed(tmp_path):
    """The bare shop fixture with a pre-push hook of the user's; returns (root, tree before install). Then installed
    as make_fixture does (config, install.sh) and rendered: git hooks in every repo, pre-push chained in api."""
    root = make_fixture(tmp_path / "shop", bare=True)["project_dir"]
    (root / "api/.git/hooks/pre-push").write_text(USER_HOOK)
    (root / "api/.git/hooks/pre-push").chmod(0o755)
    (root / "angon_tooling").symlink_to(TOOLING)
    before = tree(root)
    (root / ".claude").mkdir()
    shutil.copyfile(SOURCE / "angon.config.json", root / ".claude/angon.config.json")
    run(["bash", str(root / "angon_tooling/install.sh")], cwd=root, stdin="")
    angon(root, "render")
    assert (root / "api/.git/hooks/pre-push.angon-orig").exists()
    return root, before


def test_without_yes_nothing_changes_and_every_path_is_listed(tmp_path):
    root, _ = installed(tmp_path)
    manifest = json.loads((root / ".claude/angon/manifest.json").read_text())
    snapshot = tree(root)
    out = angon(root, "uninstall").stdout
    assert tree(root) == snapshot
    assert "nothing changed" in out and "--yes" in out
    for rel in manifest["files"] + ["tasks/STATUS.md", "tasks/tasks_map.json", "tasks/ROADMAP.html"]:
        assert f"  - {rel}\n" in out, rel
    assert "  - .claude/angon/" in out
    assert "  - api/.git/hooks/pre-push (git pre-push hook; original restored)" in out
    assert "  - web/.git/hooks/commit-msg (git commit-msg hook)" in out
    assert out.splitlines()[-1].endswith("rm -rf angon_tooling")


def test_yes_leaves_the_tree_before_install_plus_kept_dirs_and_seeds(tmp_path):
    root, before = installed(tmp_path)
    out = angon(root, "uninstall", "--yes").stdout
    assert out.splitlines()[-1].endswith("rm -rf angon_tooling")
    after = tree(root)
    rest = {rel: data for rel, data in after.items()
            if not any(rel == k or rel.startswith(k + "/") for k in KEPT) and rel != ".claude"}
    assert rest == before
    assert (root / "api/.git/hooks/pre-push").read_text() == USER_HOOK
    assert os.access(root / "api/.git/hooks/pre-push", os.X_OK)
    assert (root / "docs/project-map.md").exists()  # seeded by maps: project-owned
    assert not (root / "tasks/STATUS.md").exists()  # a generated view
    assert sorted(p.name for p in (root / ".claude").iterdir()) == ["angon.config.json"]


def test_install_sh_works_again_afterwards(tmp_path):
    root, _ = installed(tmp_path)
    angon(root, "uninstall", "--yes")
    out = run(["bash", str(root / "angon_tooling/install.sh")], cwd=root, stdin="", check=False)
    assert out.returncode == 0, out.stderr
    assert "config exists: no questions" in out.stdout and "already exists" not in out.stderr
    assert (root / ".claude/skills/angon-init/SKILL.md").exists()
    angon(root, "render")
    assert (root / "api/.git/hooks/pre-push.angon-orig").read_text() == USER_HOOK


def test_adopted_files_are_restored_from_the_newest_backup(tmp_path):
    root = make_fixture(tmp_path / "shop")["project_dir"]
    (root / "CLAUDE.md").write_text("my rules\n")
    angon(root, "render", "--adopt")
    out = angon(root, "uninstall").stdout
    assert "  < CLAUDE.md (from notes/angon_backup/" in out
    assert (root / "CLAUDE.md").read_text() != "my rules\n"
    angon(root, "uninstall", "--yes")
    assert (root / "CLAUDE.md").read_text() == "my rules\n"
    assert (root / "notes/angon_backup").is_dir()


def test_backup_never_overwrites_a_file_that_stays(tmp_path):
    """A backup of a file angon no longer owns (the user recreated it after a component was disabled) is left."""
    root = make_fixture(tmp_path / "shop")["project_dir"]
    backup = root / "notes/angon_backup/20260101_000000/README.md"
    backup.parent.mkdir(parents=True)
    backup.write_text("old\n")
    (root / "README.md").write_text("current\n")
    angon(root, "uninstall", "--yes")
    assert (root / "README.md").read_text() == "current\n"


def test_no_instance_stops(tmp_path):
    root = make_fixture(tmp_path / "shop", bare=True)["project_dir"]
    (root / "angon_tooling").symlink_to(TOOLING)
    out = angon(root, "uninstall", check=False)
    assert out.returncode == 1 and "manifest.json" in out.stderr


def test_uninstall_sh_wraps_the_command(tmp_path):
    root, _ = installed(tmp_path)
    out = run(["bash", str(root / "angon_tooling/uninstall.sh")], cwd=root)
    assert "nothing changed" in out.stdout and (root / ".claude/angon").is_dir()
    out = run(["bash", str(root / "angon_tooling/uninstall.sh"), "--yes"], cwd=root)
    assert not (root / ".claude/angon").exists()
    assert out.stdout.splitlines()[-1].endswith("rm -rf angon_tooling")


def test_readme_documents_uninstall_sh():
    section = (TOOLING / "README.md").read_text().split("## Uninstall", 1)[1].split("\n## ", 1)[0]
    assert "./angon_tooling/uninstall.sh --yes" in section and "rm -rf angon_tooling" in section
