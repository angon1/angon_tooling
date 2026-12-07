#!/usr/bin/env python3
"""Build the two release archives of a ref from `git archive` (export-ignored paths left out, top dir angon_tooling/).

Usage: python3 scripts/build_release.py [--ref REF]   (default HEAD; the real release: --ref v<version>)
Writes, each with a `<name>.sha256` (sha256sum format), into dist/ (gitignored):
  angon_tooling-<VERSION>.tar.gz          the dev archive: the git archive as it is (the source is the publication form)
  angon_tooling-<VERSION>-tester.tar.gz   the tester archive: preset `recommended` also gets package `feedback`
                                          (automatic feedback entries), and TESTER.md is added
and the one-command installer `angon_install.sh` (scripts/angon_install.sh of the ref, its version set; no .sha256).
"""
import argparse
import gzip
import hashlib
import io
import json
import os
import subprocess
import tarfile
from pathlib import Path

ROOT = Path(os.path.abspath(__file__)).parent.parent
TOP = "angon_tooling/"
INSTALLER = "scripts/angon_install.sh"
VERSION_LINE = 'ANGON_VERSION=""'


def git(*args):
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, check=True).stdout


def tester_tar(tar_bytes, packages, tester_md):
    """The git archive tar with the tester packages.json and TESTER.md (same mtime as packages.json)."""
    out = io.BytesIO()
    with tarfile.open(fileobj=io.BytesIO(tar_bytes)) as src, \
            tarfile.open(fileobj=out, mode="w", format=tarfile.PAX_FORMAT, pax_headers=src.pax_headers) as dst:
        for member in src:
            data = src.extractfile(member) if member.isfile() else None
            if member.name == TOP + "packages.json":
                data = io.BytesIO(packages)
                member.size = len(packages)
                extra = tarfile.TarInfo(TOP + "TESTER.md")
                extra.size, extra.mtime, extra.mode = len(tester_md), member.mtime, 0o644
            dst.addfile(member, data)
        dst.addfile(extra, io.BytesIO(tester_md))
    return out.getvalue()


def tester_packages(raw):
    data = json.loads(raw)
    data["presets"]["recommended"]["packages"].append("feedback")
    return (json.dumps(data, indent=2) + "\n").encode()


def bake(text, version):
    """The installer source with its release version set (the one `ANGON_VERSION=""` line)."""
    if text.count(VERSION_LINE) != 1:
        raise SystemExit(f"{INSTALLER}: needs exactly one {VERSION_LINE} line")
    return text.replace(VERSION_LINE, f'ANGON_VERSION="{version}"')


def write(path, tar_bytes):
    """Gzip with a fixed header (mtime 0, no name), so a ref always gives the same bytes; then the .sha256."""
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0, filename="") as gz:
        gz.write(tar_bytes)
    path.write_bytes(buf.getvalue())
    path.with_name(path.name + ".sha256").write_text(f"{hashlib.sha256(buf.getvalue()).hexdigest()}  {path.name}\n")
    print(f"wrote {path.relative_to(ROOT)} (+ .sha256)")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--ref", default="HEAD")
    ref = ap.parse_args().ref
    version = git("show", f"{ref}:VERSION").decode().strip()
    tar_bytes = git("archive", "--format=tar", f"--prefix={TOP}", ref)
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    write(dist / f"angon_tooling-{version}.tar.gz", tar_bytes)
    tester = tester_tar(tar_bytes, tester_packages(git("show", f"{ref}:packages.json")), git("show", f"{ref}:TESTER.md"))
    write(dist / f"angon_tooling-{version}-tester.tar.gz", tester)
    if INSTALLER in git("ls-tree", "--name-only", ref, "scripts/").decode().split():  # older tags have none
        installer = dist / "angon_install.sh"
        installer.write_text(bake(git("show", f"{ref}:{INSTALLER}").decode(), version))
        installer.chmod(0o755)
        print(f"wrote {installer.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
