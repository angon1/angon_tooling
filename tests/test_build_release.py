"""Release archives (task #0178): `scripts/build_release.py` builds a dev and a tester archive from `git archive`.
One build per module, from a commit of the working tree in a tmp copy; each archive is unpacked, installed with
`--preset recommended` and rendered on the bare shop fixture."""
import hashlib
import json
import os
import re
import shutil
import sys
import tarfile
import time

import pytest

from conftest import TOOLING, run
from make_fixture import make_fixture

VERSION = (TOOLING / "VERSION").read_text().strip()
DEV = f"angon_tooling-{VERSION}.tar.gz"
TESTER = f"angon_tooling-{VERSION}-tester.tar.gz"
IGNORED = ("tests/", "fixtures/", "evals/", "dist/", "docs/baselines/", "docs/decisions/", "docs/README.md",
           "docs/architecture.md", "docs/developer.md", "docs/release.md",
           "BACKLOG.md", ".github/", "scripts/golden.py", "scripts/make_fixture.py", "scripts/run_evals.py",
           "scripts/test_matrix.py", "scripts/build_release.py", "scripts/smoke_release.py", ".gitattributes",
           "scripts/publish_snapshots.py", "scripts/publish_rules.txt", "scripts/verify_public.py",
           "scripts/recreate_releases.py", "scripts/angon_install.sh",
           "docs/features/publish.md")
KEPT = ("LICENSE", "recipes/", "docs/how-to/", "docs/features/", "stacks/", "CHANGELOG.md", "options.json", "packages.json",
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


# Install and update from the archive, no git (task #0179)

def angon_cli(root, *args, env=None, check=True):
    return run([sys.executable, str(root / "angon_tooling" / "scripts" / "angon.py"), "--project-dir", str(root),
                *args], env=env, check=check)


def session_status(root):
    return run([sys.executable, str(root / ".claude/angon/hooks/session_status.py")], stdin="{}",
               env={"CLAUDE_PROJECT_DIR": str(root)}).stdout


def test_archive_install_has_no_commit_and_a_version_change_makes_it_stale(dist, tmp_path):
    root = installed(dist / DEV, tmp_path / "shop")
    manifest = json.loads((root / ".claude/angon/manifest.json").read_text())
    assert manifest["tooling_version"] == VERSION and manifest["tooling_commit"] is None
    before = session_status(root) + angon_cli(root, "doctor", check=False).stdout
    assert "stale" not in before and "None" not in before

    bumped = VERSION.rsplit(".", 1)[0] + "." + str(int(VERSION.rsplit(".", 1)[1]) + 1)
    (root / "angon_tooling/VERSION").write_text(bumped + "\n")
    line = f"angon_tooling {VERSION} → {bumped}"
    assert line in session_status(root) and line in angon_cli(root, "doctor", check=False).stdout
    angon_cli(root, "render")
    assert "stale" not in session_status(root)


def fake_bin(path, programs):
    path.mkdir(parents=True)
    for name, body in programs.items():
        (path / name).write_text("#!/bin/sh\n" + body)
        (path / name).chmod(0o755)
    return {"PATH": f"{path}{os.pathsep}{os.environ['PATH']}"}


def test_export_setup_from_an_archive_downloads_the_release(dist, tmp_path):
    root = installed(dist / DEV, tmp_path / "shop")
    out = angon_cli(root, "export-setup", "--allow-missing").stdout
    assert "not pushed" not in out and "warning: angon_tooling" not in out
    assert f"angon_tooling: release v{VERSION}" in out
    text = (root / "setup_shop.sh").read_text()
    gh = 'gh release download -R "$repo" "v$version" -p "$asset" -p "$asset.sha256"'
    assert gh in text and text.index(gh) < text.index("curl ")
    assert f'TOOLING_VERSION="${{ANGON_TOOLING_VERSION-{VERSION}}}"' in text

    log = tmp_path / "calls.log"
    # gh works: it downloads the asset and its .sha256 into the cwd
    env = fake_bin(tmp_path / "bin_gh", {"gh": f'echo "gh $*" >> {log}\ncp {dist}/{DEV} {dist}/{DEV}.sha256 .\n',
                                         "curl": f'echo "curl $*" >> {log}\nexit 22\n'})
    res = run(["bash", str(root / "setup_shop.sh"), str(tmp_path / "a")], env=env)
    new = tmp_path / "a/shop"
    assert (new / "angon_tooling/VERSION").read_text().strip() == VERSION and not (new / "angon_tooling/.git").exists()
    assert (new / ".claude/skills/angon-init/SKILL.md").is_file() and not list(new.glob("*.tar.gz*"))
    assert f"+ angon_tooling {VERSION} (release archive)" in res.stdout
    assert log.read_text() == (f"gh release download -R angon1/angon_tooling v{VERSION} -p {DEV} -p {DEV}.sha256\n")

    # no gh access: the public asset URLs (`-o <file> <url>`)
    log.unlink()
    curl = f'echo "curl $*" >> {log}\ncp "{dist}/$3" "$3"\n'
    env = fake_bin(tmp_path / "bin_curl", {"gh": "exit 1\n", "curl": curl})
    run(["bash", str(root / "setup_shop.sh"), str(tmp_path / "b")], env=env)
    assert (tmp_path / "b/shop/angon_tooling/VERSION").is_file()
    url = f"https://github.com/angon1/angon_tooling/releases/download/v{VERSION}/{DEV}"
    assert log.read_text() == f"curl -fsSL -o {DEV} {url}\ncurl -fsSL -o {DEV}.sha256 {url}.sha256\n"

    # a wrong checksum stops the setup before anything is unpacked
    bad = tmp_path / "bad"
    bad.mkdir()
    shutil.copy(dist / DEV, bad / DEV)
    (bad / f"{DEV}.sha256").write_text(f"{'0' * 64}  {DEV}\n")
    env = fake_bin(tmp_path / "bin_bad", {"gh": "exit 1\n", "curl": f'cp "{bad}/$3" "$3"\n'})
    res = run(["bash", str(root / "setup_shop.sh"), str(tmp_path / "c")], env=env, check=False)
    assert res.returncode == 1 and "sha256 mismatch" in res.stderr and "cannot download or verify" in res.stderr
    assert not (tmp_path / "c/shop/angon_tooling").exists() and not list((tmp_path / "c/shop").glob("*.tar.gz*"))


def test_the_installer_is_built_with_its_version_and_installs_the_dev_archive(dist, tmp_path):
    """dist/angon_install.sh has the release version set; from a file:// copy of dist/ laid out as a release it
    installs the dev archive with `-- --preset recommended` (no terminal)."""
    script = dist / "angon_install.sh"
    assert f'ANGON_VERSION="{VERSION}"' in script.read_text() and os.access(script, os.X_OK)
    rel = tmp_path / "rel" / f"v{VERSION}"
    rel.mkdir(parents=True)
    for name in (DEV, f"{DEV}.sha256"):
        shutil.copy(dist / name, rel / name)
    res = run(["bash", str(script), "proj", "--yes", "--", "--preset", "recommended"], cwd=tmp_path, stdin="",
              env={"ANGON_RELEASE_URL": f"file://{tmp_path / 'rel'}"})
    proj = tmp_path / "proj"
    assert (proj / "angon_tooling/VERSION").read_text().strip() == VERSION
    assert (proj / "notes/angon.config.draft.json").is_file()
    assert (proj / ".claude/skills/angon-init/SKILL.md").is_file()
    assert f"cd {proj} && claude" in res.stdout


# Tester package end to end (task #0181)

def test_tester_archive_end_to_end_and_the_same_preset_gives_the_same_config(dist, tmp_path):
    """unpack → install.sh --preset recommended → apply-config + render → tasks.py new → feedback export; the elapsed
    seconds go to e2e.log (S6, scripted half). A second install with the same preset writes the same config bytes."""
    from angon.feedback import FORM_HEADINGS

    start = time.monotonic()
    root = installed(dist / TESTER, tmp_path / "a" / "shop")
    run([sys.executable, str(root / ".claude/angon/bin/tasks.py"), "new", "--slug", "first-task", "--title",
         "First task"], cwd=root)
    angon_cli(root, "feedback", "export")
    seconds = time.monotonic() - start
    (tmp_path / "e2e.log").write_text(f"tester archive install to first export: {seconds:.1f} s\n")
    print(f"e2e: {seconds:.1f} s ({tmp_path / 'e2e.log'})")

    assert [p.name for p in (root / "tasks").glob("0001_*")] == ["0001_first_task"]
    export = (root / "notes/angon_feedback_export.md").read_text()
    assert re.findall(r"^## (.+)$", export, re.M) == list(FORM_HEADINGS)
    assert f"- angon: {VERSION}" in export and "- first task created: " in export  # same second as install: none yet

    other = installed(dist / TESTER, tmp_path / "b" / "shop")
    config = ".claude/angon.config.json"
    assert (other / config).read_bytes() == (root / config).read_bytes()
