"""`angon.py upgrade` end to end (task #0245): the real tooling tree as an upstream with two release tags, a project
rendered from a clone at the older tag, then upgraded to the newer one with real render and doctor."""
import json
import shutil
import sys

from conftest import TOOLING, Project, git_repo, run
from test_doctor import REPO, fake_claude


def git(path, *args):
    return run(["git", "-C", str(path), *args]).stdout.strip()


def release(upstream, version):
    (upstream / "VERSION").write_text(version + "\n")
    git(upstream, "add", "-A")
    git(upstream, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", version)
    git(upstream, "tag", "v" + version)


def test_upgrade_moves_a_rendered_instance_to_the_newest_tag(tmp_path):
    upstream = tmp_path / "upstream"
    upstream.mkdir()
    run(["git", "init", "-q", "-b", "main", str(upstream)])
    for rel in git(TOOLING, "ls-files", "--cached", "--others", "--exclude-standard").splitlines():
        if (TOOLING / rel).is_file():  # the working tree, so uncommitted changes are tested too
            (upstream / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(TOOLING / rel, upstream / rel)
    release(upstream, "0.0.1")

    root = tmp_path / "project"
    root.mkdir()
    run(["git", "clone", "-q", str(upstream), str(root / "angon_tooling")])
    git(root / "angon_tooling", "-c", "advice.detachedHead=false", "checkout", "-q", "v0.0.1")
    project = Project.__new__(Project)
    project.root = root
    git_repo(root / "svc-api", {"a.txt": "x\n"})
    project.config(components=["core", "git-guard", "tasks"], repos=[REPO], conventions={"git": "commit"})
    project.angon("render")
    release(upstream, "0.0.2")

    proc = run([sys.executable, str(root / "angon_tooling/scripts/angon.py"), "--project-dir", str(root), "upgrade"],
               env=fake_claude(project, "2.1.400"), check=False)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "angon_tooling: v0.0.1 → v0.0.2" in proc.stdout and "angon doctor: no problems found" in proc.stdout
    assert proc.stdout.rstrip().endswith("it keeps the old skills and hooks until then")
    manifest = json.loads(project.read(".claude/angon/manifest.json"))
    assert manifest["tooling_version"] == "0.0.2"
    assert manifest["tooling_commit"] == git(root / "angon_tooling", "rev-parse", "--short", "HEAD")
