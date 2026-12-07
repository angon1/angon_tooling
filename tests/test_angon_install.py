"""The one-command installer (task #0314): `scripts/angon_install.sh` against a fake release served over file://
(`ANGON_RELEASE_URL`). The fake archive holds only an `angon_tooling/install.sh` stub that logs its cwd and args."""
import hashlib
import io
import os
import re
import tarfile

from build_release import bake
from conftest import TOOLING, run

SCRIPT = TOOLING / "scripts" / "angon_install.sh"
SETUP_TEMPLATE = TOOLING / "angon" / "config" / "setup_template.sh"
STUB = '#!/usr/bin/env bash\necho "$PWD|$*" > "$(dirname "$0")/../install.log"\n'


def release(root, version="0.9.9", sha=None):
    """<root>/v<version>/angon_tooling-<version>.tar.gz + .sha256 (sha: override the recorded digest)."""
    name = f"angon_tooling-{version}.tar.gz"
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        info = tarfile.TarInfo("angon_tooling/install.sh")
        info.size, info.mode = len(STUB), 0o755
        tar.addfile(info, io.BytesIO(STUB.encode()))
    dest = root / f"v{version}"
    dest.mkdir(parents=True)
    (dest / name).write_bytes(buf.getvalue())
    (dest / f"{name}.sha256").write_text(f"{sha or hashlib.sha256(buf.getvalue()).hexdigest()}  {name}\n")
    return root


def install(cwd, *args, stdin="", release_dir=None, env=None, script=SCRIPT):
    env = {"ANGON_RELEASE_URL": f"file://{release_dir}", **(env or {})}
    cwd.mkdir(parents=True, exist_ok=True)
    return run(["bash", str(script), *map(str, args)], cwd=cwd, stdin=stdin, env=env, check=False)


def fake_bin(path, programs):
    path.mkdir(parents=True)
    for name, body in programs.items():
        (path / name).write_text("#!/bin/sh\n" + body)
        (path / name).chmod(0o755)
    return {"PATH": f"{path}{os.pathsep}{os.environ['PATH']}"}


def test_creates_the_dir_unpacks_runs_install_sh_with_the_rest_and_names_the_next_step(tmp_path):
    rel = release(tmp_path / "rel")
    res = install(tmp_path / "cwd", "new/proj", "--version", "v0.9.9", "--", "--preset", "recommended",
                  release_dir=rel)
    assert res.returncode == 0, res.stderr
    proj = (tmp_path / "cwd/new/proj").resolve()
    assert (proj / "angon_tooling/install.sh").is_file()
    assert (proj / "install.log").read_text() == f"{proj}|--preset recommended\n"
    assert sorted(p.name for p in proj.iterdir()) == ["angon_tooling", "install.log"]
    assert f"cd {proj} && claude" in res.stdout and "/angon-init" in res.stdout.splitlines()[-1]


def test_an_existing_dir_is_used_and_dir_option_works(tmp_path):
    rel = release(tmp_path / "rel")
    (tmp_path / "proj").mkdir()
    (tmp_path / "proj/app").mkdir()
    res = install(tmp_path, "--dir", "proj", "--version", "0.9.9", release_dir=rel)
    assert res.returncode == 0, res.stderr
    assert (tmp_path / "proj/angon_tooling/install.sh").is_file() and (tmp_path / "proj/app").is_dir()
    assert (tmp_path / "proj/install.log").read_text() == f"{tmp_path.resolve() / 'proj'}|\n"


def test_existing_tooling_is_refused_before_any_download(tmp_path):
    (tmp_path / "a/angon_tooling").mkdir(parents=True)
    res = install(tmp_path, "a", "--version", "0.9.9", release_dir=tmp_path / "missing")
    assert res.returncode == 1 and "already has angon_tooling/" in res.stderr and 'README "Updating"' in res.stderr
    assert "cannot download" not in res.stderr
    (tmp_path / "b/angon_tooling/.git").mkdir(parents=True)
    res = install(tmp_path, "b", "--version", "0.9.9", release_dir=tmp_path / "missing")
    assert res.returncode == 1 and "angon.py upgrade" in res.stderr


def test_checksum_mismatch_leaves_nothing(tmp_path):
    rel = release(tmp_path / "rel", sha="0" * 64)
    res = install(tmp_path, "proj", "--version", "0.9.9", release_dir=rel)
    assert res.returncode == 1 and "sha256 mismatch" in res.stderr
    assert list((tmp_path / "proj").iterdir()) == []


def test_a_missing_release_fails_with_its_name(tmp_path):
    res = install(tmp_path, "proj", "--version", "1.2.3", release_dir=release(tmp_path / "rel"))
    assert res.returncode == 1 and "angon_tooling-1.2.3.tar.gz" in res.stderr
    assert list((tmp_path / "proj").iterdir()) == []


def test_the_baked_version_is_the_default_and_unbaked_needs_version(tmp_path):
    res = install(tmp_path, "proj", release_dir=tmp_path)
    assert res.returncode == 1 and "pass --version vX.Y.Z" in res.stderr
    baked = tmp_path / "angon_install.sh"
    baked.write_text(bake(SCRIPT.read_text(), "0.9.9"))
    assert 'ANGON_VERSION="0.9.9"' in baked.read_text()
    res = install(tmp_path / "cwd", "proj", release_dir=release(tmp_path / "rel"), script=baked)
    assert res.returncode == 0, res.stderr
    assert "angon_tooling 0.9.9" in res.stdout


def test_the_dir_is_asked_when_not_given(tmp_path):
    rel = release(tmp_path / "rel")
    res = install(tmp_path / "cwd", "--version", "0.9.9", stdin="mydir\n", release_dir=rel)
    assert res.returncode == 0, res.stderr
    assert (tmp_path / "cwd/mydir/angon_tooling").is_dir()
    res = install(tmp_path / "cwd2", "--version", "0.9.9", stdin="", release_dir=rel)
    assert res.returncode == 1 and "no project dir" in res.stderr


def test_yes_takes_the_default_dir(tmp_path):
    rel = release(tmp_path / "rel")
    empty = tmp_path / "empty"
    empty.mkdir()
    (empty / "angon_install.sh").write_text("# the downloaded script itself does not count\n")
    assert install(empty, "--yes", "--version", "0.9.9", release_dir=rel).returncode == 0
    assert (empty / "angon_tooling").is_dir()
    busy = tmp_path / "busy"
    (busy / "other").mkdir(parents=True)
    assert install(busy, "--yes", "--version", "0.9.9", release_dir=rel).returncode == 0
    assert (busy / "my_project/angon_tooling").is_dir() and not (busy / "angon_tooling").exists()


def test_prerequisites(tmp_path):
    rel = release(tmp_path / "rel")
    env = fake_bin(tmp_path / "old", {"python3": "exit 1\n"})
    res = install(tmp_path, "a", "--version", "0.9.9", release_dir=rel, env=env)
    assert res.returncode == 1 and "python3 >= 3.12 is required" in res.stderr
    assert not (tmp_path / "a").exists()
    env = fake_bin(tmp_path / "noclaude", {"claude": "exit 0\n"})
    res = install(tmp_path, "b", "--version", "0.9.9", release_dir=rel, env=env)
    assert res.returncode == 0 and "claude" not in res.stderr
    path = os.pathsep.join(p for p in os.environ["PATH"].split(os.pathsep) if not os.path.exists(f"{p}/claude"))
    res = install(tmp_path, "c", "--version", "0.9.9", release_dir=rel, env={"PATH": path})
    assert res.returncode == 0 and "warning: the 'claude' CLI is not in PATH" in res.stderr


def test_usage_and_unknown_option(tmp_path):
    res = install(tmp_path, "--help")
    assert res.returncode == 0 and "--version vX.Y.Z" in res.stdout and "-- --preset recommended" in res.stdout
    res = install(tmp_path, "--bogus")
    assert res.returncode == 2 and "unknown option: --bogus" in res.stderr


def block(text):
    m = re.search(r"^# --- fetch_release.*?^# --- end fetch_release ---$", text, re.M | re.S)
    assert m, "no fetch_release block"
    return m.group(0)


def test_the_fetch_release_block_is_the_same_in_the_setup_template():
    assert block(SCRIPT.read_text()) == block(SETUP_TEMPLATE.read_text())


def test_readme_quickstart_starts_with_the_one_liner():
    readme = (TOOLING / "README.md").read_text()
    quick = readme[readme.index("## Quickstart"):readme.index("## project_dir")]
    first = re.search(r"```bash\n(.+)\n", quick).group(1)
    assert first.startswith("curl -fsSLO https://github.com/angon1/angon_tooling/releases/latest/download/"
                            "angon_install.sh && bash angon_install.sh")
