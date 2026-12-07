"""Release smoke test (task #0183): `scripts/smoke_release.py` installs a real archive as a user would (install,
render, doctor, first task, export, update, uninstall, reinstall). Run here on the tester archive of the `dist`
build; the Docker run (`--docker`) is the owner's, not pytest's."""
import re
import shutil
import sys

from conftest import TOOLING, run
from test_build_release import DEV, TESTER, dist  # noqa: F401  (module fixture: one build of the working tree)

SMOKE = TOOLING / "scripts" / "smoke_release.py"
STEPS = ("sha256", "project", "unpack", "install", "render", "doctor", "files", "git-hooks", "first-task",
         "feedback-export", "package", "update", "uninstall-plan", "uninstall", "reinstall")


def smoke(*args):
    return run([sys.executable, str(SMOKE), *map(str, args)], check=False)


def test_tester_archive_passes_every_step(dist, tmp_path):  # noqa: F811
    res = smoke(dist / TESTER, "--work", tmp_path)
    assert res.returncode == 0, res.stdout + res.stderr
    stem = TESTER.removesuffix(".tar.gz")
    assert re.findall(rf"^PASS {stem} (\S+) \d+\.\d+s$", res.stdout, re.M) == list(STEPS)
    assert f"{stem}: {len(STEPS)}/{len(STEPS)} steps passed" in res.stdout
    assert "install.sh --preset recommended" in (tmp_path / stem / "smoke.log").read_text()
    # angon_install.sh sits next to the archive in dist/: it installs the dev archive over file://
    assert re.search(r"^PASS angon_install.sh installer \d+\.\d+s$", res.stdout, re.M), res.stdout
    assert (tmp_path / "installer/proj/angon_tooling/VERSION").is_file()


def test_a_checksum_mismatch_fails_the_sha256_step_and_the_next_archive_still_runs(dist, tmp_path):  # noqa: F811
    bad = tmp_path / "bad"
    bad.mkdir()
    shutil.copy(dist / DEV, bad / DEV)
    (bad / f"{DEV}.sha256").write_text(f"{'0' * 64}  {DEV}\n")
    shutil.copy(dist / DEV, tmp_path / "missing.tar.gz")  # no .sha256 at all
    res = smoke(bad / DEV, tmp_path / "missing.tar.gz", "--work", tmp_path / "work")
    assert res.returncode == 1
    stem = DEV.removesuffix(".tar.gz")
    log = tmp_path / "work" / stem / "smoke.log"
    assert f"FAIL {stem} sha256 " in res.stdout and f"see {log}" in res.stdout
    assert "FAIL missing sha256 " in res.stdout
    assert f"PASS {stem} project" not in res.stdout
    assert "sha256 mismatch" in log.read_text()
