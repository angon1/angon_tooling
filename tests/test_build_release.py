"""Release archives (task #0178): `scripts/build_release.py` builds a dev and a tester archive from `git archive`.
One build per module, from a commit of the working tree in a tmp copy; each archive is unpacked, installed with
`--preset recommended` and rendered on the bare shop fixture."""
import hashlib
import json
import re
import shutil
import sys
import tarfile

import pytest

from conftest import TOOLING, run
from make_fixture import make_fixture

VERSION = (TOOLING / "VERSION").read_text().strip()
DEV = f"angon_tooling-{VERSION}.tar.gz"
TESTER = f"angon_tooling-{VERSION}-tester.tar.gz"
IGNORED = ("tests/", "fixtures/", "evals/", "dist/", "docs/baselines/", "docs/decisions/", "docs/README.md",
           "docs/architecture.md", "docs/developer.md",
           "BACKLOG.md", ".github/", "scripts/golden.py", "scripts/make_fixture.py", "scripts/run_evals.py",
           "scripts/test_matrix.py", "scripts/build_release.py", ".gitattributes")
KEPT = ("recipes/", "docs/how-to/", "docs/features/", "stacks/", "CHANGELOG.md", "options.json", "packages.json",
        "install.sh", "uninstall.sh", "scripts/angon.py", "angon/", "components/")
REF = re.compile(r"angon_tooling/([\w./-]*[\w/])")


@pytest.fixture(scope="module")
def dist(tmp_path_factory):
    """Commit the working tree (tracked and new files) into a tmp repo and run its build script there."""
    src = tmp_path_factory.mktemp("src")
    files = run(["git", "-C", str(TOOLING), "ls-files", "-co", "--exclude-standard"]).stdout.split("\n")
    for rel in filter(None, files):
        if (TOOLING / rel).is_file():
            (src / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(TOOLING / rel, src / rel)
    run(["git", "init", "-q", str(src)])
    run(["git", "-C", str(src), "add", "-A"])
    run(["git", "-C", str(src), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "build"])
    out = run([sys.executable, str(src / "scripts" / "build_release.py")], cwd=src).stdout
    assert DEV in out and TESTER in out
    return src / "dist"


def names(archive):
    with tarfile.open(archive) as tar:
        return tar.getnames()


def unpack(archive, root):
    with tarfile.open(archive) as tar:
        tar.extractall(root, filter="data")
    return root / "angon_tooling"


def installed(archive, root):
    """Bare shop fixture + the unpacked archive, `install.sh --preset recommended`, apply-config, render."""
    make_fixture(root, bare=True)
    unpack(archive, root)
    run(["bash", str(root / "angon_tooling" / "install.sh"), "--preset", "recommended"], cwd=root, stdin="")
    angon = [sys.executable, str(root / "angon_tooling" / "scripts" / "angon.py"), "--project-dir", str(root)]
    run([*angon, "apply-config", str(root / "notes/angon.config.draft.json")])
    run([*angon, "render"])
    return root


@pytest.fixture(scope="module")
def dev(dist, tmp_path_factory):
    return installed(dist / DEV, tmp_path_factory.mktemp("dev") / "shop")


@pytest.fixture(scope="module")
def tester(dist, tmp_path_factory):
    return installed(dist / TESTER, tmp_path_factory.mktemp("tester") / "shop")


def referenced(root):
    """Every `angon_tooling/<path>` named in a rendered file (the library copy included: patterns.py)."""
    refs = set()
    for path in root.rglob("*"):
        rel = path.relative_to(root).parts
        if rel[0] == "angon_tooling" or {".git", "__pycache__"} & set(rel) or not path.is_file():
            continue
        refs.update(REF.findall(path.read_text(errors="ignore")))
    return refs


def missing(root, tooling):
    return sorted(r for r in referenced(root) if not (tooling / r).exists())


@pytest.mark.parametrize("name", [DEV, TESTER])
def test_archive_checksum_and_top_dir(dist, name):
    digest = hashlib.sha256((dist / name).read_bytes()).hexdigest()
    assert (dist / f"{name}.sha256").read_text() == f"{digest}  {name}\n"
    assert all(n == "angon_tooling" or n.startswith("angon_tooling/") for n in names(dist / name))


@pytest.mark.parametrize("name", [DEV, TESTER])
def test_dev_only_paths_ignored_and_user_paths_kept(dist, name):
    rels = [n.removeprefix("angon_tooling/") for n in names(dist / name)]
    assert [r for r in rels for i in IGNORED if r == i.rstrip("/") or r.startswith(i)] == []
    assert [k for k in KEPT if not any(r == k.rstrip("/") or r.startswith(k) for r in rels)] == []


def test_only_the_tester_archive_has_tester_md(dist):
    assert "angon_tooling/TESTER.md" not in names(dist / DEV)
    assert "angon_tooling/TESTER.md" in names(dist / TESTER)


def components(root):
    return json.loads((root / ".claude/angon/manifest.json").read_text())["components"]


def test_dev_recommended_has_the_skill_but_no_automatic_feedback(dev):
    assert "feedback" not in components(dev)
    assert "## Tooling feedback" not in (dev / "CLAUDE.md").read_text()
    assert (dev / ".claude/skills/angon-feedback/SKILL.md").is_file()


def test_tester_recommended_collects_feedback_automatically(tester):
    assert "feedback" in components(tester)
    assert "## Tooling feedback" in (tester / "CLAUDE.md").read_text()
    assert (tester / ".claude/skills/angon-feedback/SKILL.md").is_file()
    assert (tester / "angon_tooling/TESTER.md").is_file()


@pytest.mark.parametrize("pack", ["dev", "tester"])
def test_every_path_rendered_files_name_is_in_the_archive(pack, request):
    root = request.getfixturevalue(pack)
    refs = referenced(root)
    assert {"scripts/angon.py", "install.sh", "recipes/mcp-skill/README.md"} <= refs
    assert missing(root, root / "angon_tooling") == []


def test_a_missing_recipes_dir_fails_the_check(dist, dev, tmp_path):
    tooling = unpack(dist / DEV, tmp_path)
    shutil.rmtree(tooling / "recipes")
    assert missing(dev, tooling) == ["recipes/command-skill/README.md", "recipes/mcp-skill/README.md"]


def test_dev_packages_json_is_the_source_file(dist):
    """The dev archive's packages.json is the source file byte for byte (the source is the publication form)."""
    with tarfile.open(dist / DEV) as tar:
        assert tar.extractfile("angon_tooling/packages.json").read() == (TOOLING / "packages.json").read_bytes()


def test_readme_links_resolve_in_the_archive_and_dev_files_point_to_the_source_repo(dist, tmp_path):
    readme = (unpack(dist / DEV, tmp_path) / "README.md").read_text()
    links = re.findall(r"\]\(([^)#:]+)", readme)
    assert links and [link for link in links if not (tmp_path / "angon_tooling" / link).exists()] == []
    for line in readme.splitlines():
        if "BACKLOG.md" in line or "developer.md" in line or "test_matrix.py" in line:
            assert "source repo" in line, line
