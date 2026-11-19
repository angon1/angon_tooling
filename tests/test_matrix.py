import json
import os
import sys

from conftest import TOOLING, run

MATRIX = TOOLING / "scripts" / "test_matrix.py"

# Stands in for uv: logs its argv, prints a canned pytest summary, fails for the Python named in FAKE_UV_FAIL.
FAKE_UV = f"""#!{sys.executable}
import os, sys
with open(os.environ["FAKE_UV_LOG"], "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\\n")
python = sys.argv[sys.argv.index("--python") + 1]
if python == os.environ.get("FAKE_UV_FAIL"):
    print("F..........\\n1 failed, 11 passed in 0.1s")
    sys.exit(1)
print("............\\n12 passed, 1 xfailed in 0.2s")
"""


def run_matrix(tmp_path, fail=""):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "uv").write_text(FAKE_UV)
    (bin_dir / "uv").chmod(0o755)
    log = tmp_path / "uv.log"
    out = tmp_path / "r.json"
    proc = run([sys.executable, str(MATRIX), "--out", str(out)], cwd=tmp_path, check=False,
               env={"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "FAKE_UV_LOG": str(log),
                    "FAKE_UV_FAIL": fail})
    return proc, json.loads(out.read_text()), log.read_text().splitlines()


def test_matrix_writes_result_for_every_python(tmp_path):
    proc, result, calls = run_matrix(tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert result["version"] == (TOOLING / "VERSION").read_text().strip()
    assert result["commit"] and result["ok"] is True
    assert [r["python"] for r in result["runs"]] == ["3.12", "3.13", "3.14"]
    assert all(r["counts"] == {"passed": 12, "xfailed": 1} and r["exit_code"] == 0 for r in result["runs"])
    assert result["runs"][0]["summary"] == "12 passed, 1 xfailed in 0.2s"
    assert calls == [f"run --no-project --python {v} --with pytest pytest -q tests" for v in ("3.12", "3.13", "3.14")]


def test_matrix_fails_when_one_python_fails(tmp_path):
    proc, result, _ = run_matrix(tmp_path, fail="3.12")
    assert proc.returncode == 1
    assert result["ok"] is False
    failed = result["runs"][0]
    assert failed["python"] == "3.12" and failed["exit_code"] == 1
    assert failed["counts"] == {"failed": 1, "passed": 11}
    assert result["runs"][1]["exit_code"] == 0
