"""Task #0133: docs/developer.md is the one page for "what is where" in this repo."""
import re
import subprocess

from conftest import TOOLING, run

DOC = TOOLING / "docs" / "developer.md"
ROW = re.compile(r"^\| `([^`]+?)/?` \|", re.M)


def tracked_top_level():
    """Top-level names tracked by git, dotfiles included (`.github`, `.gitignore`)."""
    out = subprocess.run(["git", "-C", str(TOOLING), "ls-files"], capture_output=True, text=True, check=True).stdout
    return {line.split("/", 1)[0] for line in out.splitlines()}


def table_entries():
    text = DOC.read_text()
    section = text.split("## What is where", 1)[1].split("\n## ", 1)[0]
    return ROW.findall(section)


def test_what_is_where_lists_every_tracked_top_level_entry():
    entries = table_entries()
    assert len(entries) == len(set(entries))
    assert set(entries) == tracked_top_level()


def test_every_table_entry_exists():
    assert [e for e in table_entries() if not (TOOLING / e).exists()] == []


def test_one_page_and_linked_from_readme_and_architecture():
    assert len(DOC.read_text().split()) <= 600
    assert "docs/developer.md" in (TOOLING / "README.md").read_text()
    assert "developer.md" in (TOOLING / "docs" / "architecture.md").read_text()


def test_cli_help_names_contracts():
    out = run(["python3", "-m", "angon", "--help"], cwd=TOOLING).stdout
    assert "contracts" in out and "fully owned" not in out
