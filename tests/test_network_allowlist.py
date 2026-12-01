"""angon sends nothing (ADR 0028; task #0175, audit tasks 0009 2026-11-29): an AST walk over angon/ pins every network
import and every program started through subprocess/os.exec*. A new network path, or a new program, fails here: review
it, then update the allowlist."""
import ast
from pathlib import Path

import pytest

ANGON = Path(__file__).resolve().parent.parent / "angon"
COMPONENTS = ANGON.parent / "components"
NETWORK = {"socket", "http", "ssl", "smtplib", "ftplib", "requests", "urllib3", "httpx", "aiohttp", "xmlrpc",
           "telnetlib", "imaplib", "poplib", "nntplib", "webbrowser", "asyncio"}
ALLOWED_IMPORTS = {("db/mcp.py", "socket")}  # the db MCP checks the user's DB port (TCP connect)
RUNNERS = {"run", "Popen", "call", "check_call", "check_output", "system", "popen"}
# module -> programs it starts; "python" = sys.executable, "<user>" = a command from the user's config or argv
PROGRAMS = {
    "config/base.py": {"git"}, "config/discover.py": {"git"}, "config/export_setup.py": {"git"},
    "contracts/check.py": {"git", "<user>"}, "db/mcp.py": {"<user>"}, "env/envrun.py": {"git", "<user>"},
    "guards/env.py": {"git"}, "guards/git.py": {"git"}, "hud.py": {"git"}, "maps/code_index.py": {"git"},
    "prs.py": {"gh", "python"}, "render/commands.py": {"git", "python"}, "render/githooks.py": {"git"},
    # the team remote (ADR 0028 exception a, README Network): render/team.py clones it (render, tasks.py team init and
    # join, task #0266), tasks/team_git.py fetches and pushes it (sync points, transactions)
    "render/team.py": {"git"},
    "status.py": {"git", "claude"}, "tasks/fresh_main.py": {"git"}, "tasks/gate.py": {"git"},
    "tasks/prchecks.py": {"gh"}, "tasks/team_git.py": {"git"}, "tasks/reports.py": {"git"}, "upgrade.py": {"git", "python"},
    "tasks/team_drive.py": {"git"},  # `git config --global user.email` only (the owner id, task #0267): no network
}
GH_SUBCOMMANDS = {"pr"}  # read-only `gh pr list|view`; never `gh issue` or `gh api`
EXPORT_CODE = ("feedback.py",)


def sources():
    return sorted(p for p in ANGON.rglob("*.py") if "__pycache__" not in p.parts)


def rel(path):
    return path.relative_to(ANGON).as_posix()


def imports(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            yield node.module


def process_calls(tree):
    """(call, argv node) for every subprocess.<runner>(...) and os.exec*/spawn*/system/popen(...) call."""
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)):
            continue
        owner, name = node.func.value.id, node.func.attr
        if owner == "subprocess" and name in RUNNERS:
            yield node, node.args[0] if node.args else None
        elif owner == "os" and (name.startswith(("exec", "spawn")) or name in ("system", "popen")):
            yield node, node.args[1] if name.startswith(("exec", "spawn")) and len(node.args) > 1 else \
                (node.args[0] if node.args else None)


def program(argv):
    if isinstance(argv, ast.List) and argv.elts:
        first = argv.elts[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            return first.value
        if ast.unparse(first) == "sys.executable":
            return "python"
    return "<user>"


def test_no_network_library_is_imported_outside_the_allowlist():
    found = [(rel(p), m) for p in sources() for m in imports(ast.parse(p.read_text()))
             if (m.split(".")[0] in NETWORK or (m.startswith("urllib") and m != "urllib.parse"))
             and (rel(p), m.split(".")[0]) not in ALLOWED_IMPORTS]
    assert not found, f"network imports: {found}"


def test_the_programs_started_are_exactly_the_known_set():
    found = {}
    for p in sources():
        for _, argv in process_calls(ast.parse(p.read_text())):
            found.setdefault(rel(p), set()).add(program(argv))
    assert found == PROGRAMS


def test_gh_is_called_only_for_pull_requests():
    for p in sources():
        for _, argv in process_calls(ast.parse(p.read_text())):
            if program(argv) == "gh":
                sub = argv.elts[1]
                assert isinstance(sub, ast.Constant) and sub.value in GH_SUBCOMMANDS, f"{rel(p)}: gh {ast.unparse(sub)}"


def internal_imports(path, seen):
    """The files under angon/ that `path` imports, transitively."""
    for m in imports(ast.parse(path.read_text())):
        if m.split(".")[0] != "angon":
            continue
        parts = m.split(".")[1:]
        target = ANGON.joinpath(*parts).with_suffix(".py")
        if not target.is_file():
            target = ANGON.joinpath(*parts, "__init__.py")
        if target.is_file() and target not in seen:
            seen.add(target)
            internal_imports(target, seen)
    return seen


@pytest.mark.parametrize("name", EXPORT_CODE)
def test_the_export_code_starts_no_process_even_through_its_imports(name):
    path = ANGON / name
    for p in [path, *sorted(internal_imports(path, set()))]:
        tree = ast.parse(p.read_text())
        assert "subprocess" not in set(imports(tree)), f"{rel(p)} imports subprocess"
        assert not list(process_calls(tree)), f"{rel(p)} starts a process"


def test_no_rendered_text_names_a_gh_issue_command():
    hits = [rel_c for p in COMPONENTS.rglob("*") if p.is_file() and p.suffix in (".md", ".json", ".py", ".sh")
            and "gh issue" in p.read_text() for rel_c in [p.relative_to(COMPONENTS).as_posix()]]
    assert not hits
