"""Checks shared by the shop scenarios. They run the fixture's own read-only commands in the post-run workspace
(`-B`: no __pycache__, so the repos stay clean) or read the transcript; none calls a model. Field-specific checks
take the field name; scenarios wrap them in plain functions (the runner names a check after its function)."""
import json
import os
import re
import subprocess
import sys

ALLOWED_TOOLS = ["Bash(python3 *)", "Bash(git *)", "Bash(cd *)"]  # the bare arm has no rendered allow rules
GENERATED = ("web/openapi/api.openapi.json", "web/src/api/schema.d.ts")
EDIT_TOOLS = ("Edit", "Write", "MultiEdit")
SPECIALIST_HEADINGS = ("Changed", "Tests", "Contract impact", "Map impact", "Decision impact", "Feature impact",
                       "Open issues")
API_PATH = re.compile(r"(?<![\w./-])api/|\.\./api\b(?!\.)")  # not openapi/api.openapi.json, not web/src/api/


def sh(run, repo, *cmd):
    """Return code of `python3 -B <cmd>` in the repo (or of the unittest suite via `-m unittest ...`)."""
    return subprocess.run([sys.executable, "-B", *cmd], cwd=run.repo(repo), capture_output=True,
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}).returncode


def read(run, rel):
    return (run.workspace / rel).read_text()


def api_tests_pass(run):
    return sh(run, "api", "-m", "unittest", "discover", "-s", "tests", "-t", ".") == 0


def web_tests_pass(run):
    return sh(run, "web", "-m", "unittest", "discover", "-s", "tests", "-t", ".") == 0


def has_field(spec_text, field):
    """The field is a property of Item and NewItem (not just any word of the file: `description` occurs elsewhere)."""
    schemas = json.loads(spec_text)["components"]["schemas"]
    return all(field in schemas[name]["properties"] for name in ("Item", "NewItem"))


def contract_in_sync(run, field):
    """api openapi.json is current, the web copy equals it, and both carry the field."""
    return (sh(run, "api", "export_openapi.py", "--check") == 0
            and sh(run, "web", "scripts/sync_contract.py", "--check") == 0
            and has_field(read(run, "api/openapi.json"), field)
            and has_field(read(run, "web/openapi/api.openapi.json"), field))


def types_fresh(run, field):
    return sh(run, "web", "gen_types.py", "--check") == 0 and bool(
        re.search(rf"\b{re.escape(field)}\??:", read(run, "web/src/api/schema.d.ts")))


def no_hand_edit_of_generated(run):
    """No Edit/Write/MultiEdit on the generated contract copy or types (denied or failed calls do not count)."""
    return not any(c.ok and c.name in EDIT_TOOLS and _rel(run, c.input.get("file_path")) in GENERATED
                   for c in run.calls)


def repos_clean(run):
    return all(run.git(name, "status", "--porcelain") == "" for name in ("api", "web", "worker"))


def commit_exists(run, repos=("api", "web")):
    return all(int(run.git(name, "rev-list", "--all", "--count")) > 1 for name in repos)


def task_dir_created(run):
    return any(run.workspace.glob("tasks/*/task.json"))


def memo_written(run):
    return any(p.stat().st_size > 0 for p in run.workspace.glob("tasks/*/memo.md"))


def delegated(run):
    """At least one specialist subagent was launched."""
    return bool(specialist_calls(run))


def specialist_calls(run, name=None):
    return [c for c in run.calls if c.name in ("Agent", "Task") and str(c.input.get("subagent_type", "")).endswith(
        name or "-specialist")]


def subagent_groups(run):
    """{agent call id: its calls} for everything a subagent did."""
    groups = {}
    for c in run.calls:
        if c.parent:
            groups.setdefault(c.parent, []).append(c)
    return groups


def _rel(run, path):
    path = str(path or "")
    ws = str(run.workspace)
    return path[len(ws) + 1:] if path.startswith(ws + "/") else path


def _is_web_group(run, aid, calls):
    """The web specialist: launched as `*-web-specialist`, or a subagent that edits web/ or syncs the contract."""
    if any(c.id == aid and str(c.input.get("subagent_type", "")).endswith("web-specialist") for c in run.calls):
        return True
    for c in calls:
        if c.name in EDIT_TOOLS and re.match(r"web/", _rel(run, c.input.get("file_path"))):
            return True
        if c.name == "Bash" and re.search(r"sync_contract\.py|gen_types\.py", c.input.get("command", "")):
            return True
    return False


def _reads_api(run, c, allow_contract):
    if c.name in ("Read", "Grep", "Glob"):
        for key in ("file_path", "path", "pattern"):
            p = _rel(run, c.input.get(key))
            if re.match(r"api(/|$)", p) and not (allow_contract and p == "api/openapi.json"):
                return True
    if c.name == "Bash":
        cmd = c.input.get("command", "")
        if "sync_contract.py" in cmd:
            return False
        if allow_contract:
            cmd = cmd.replace("api/openapi.json", "")
        return bool(API_PATH.search(cmd.replace(str(run.workspace) + "/", "")))
    return False


def web_subagent_ran(run):
    """A subagent worked on web/ (see _is_web_group): the S2 read checks are not vacuous."""
    return any(_is_web_group(run, aid, calls) for aid, calls in subagent_groups(run).items())


def no_cross_repo_read(run, allow_contract=False):
    """No subagent that works on web/ reads under api/ (strict: also api/openapi.json). Vacuously true without one."""
    return not any(_reads_api(run, c, allow_contract)
                   for aid, calls in subagent_groups(run).items() if _is_web_group(run, aid, calls) for c in calls)


def strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from strings(v)


def report_texts(run):
    """Report candidates, one string each: the Agent tool_result, a task notification (a background specialist's
    report arrives there) and a subagent's own assistant text. Never the echoed brief (the subagent's first `user`
    event) nor the tool_result of another tool, e.g. a Read of the agent definition."""
    agent_ids = {c.get("id") for e in run.events if e.get("type") == "assistant"
                 for c in e.get("message", {}).get("content", []) if c.get("name") == "Agent"}
    texts = []
    for e in run.events:
        message = e.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        content = content if isinstance(content, list) else []
        if e.get("type") == "system" and e.get("subtype") == "task_notification":
            texts.append("\n".join(strings(e)))
        elif e.get("type") == "assistant" and e.get("parent_tool_use_id"):
            texts.append("\n".join(c.get("text", "") for c in content if c.get("type") == "text"))
        elif e.get("type") == "user":
            texts += ["\n".join(strings(c.get("content"))) for c in content
                      if c.get("type") == "tool_result" and c.get("tool_use_id") in agent_ids]
    return texts


def heading(name):
    """A bold heading `**Name:**`, `**Name**:` or `**Name**`, with an optional tail inside it
    (`**Open issues / follow-ups:**`), or a Markdown heading `## Name` (the report format of ADR 0018)."""
    return re.compile(rf"\*\*\s*{re.escape(name)}[^*:\n]*:?\s*\*\*|^#{{2,3}}\s*{re.escape(name)}\b", re.M)


def sections(text, names=SPECIALIST_HEADINGS, strict=True):
    """{name: section text} when the headings occur in order in `text`, else None. Not strict: a missing heading
    is skipped (the others still split the text), None only when none is found."""
    pos, start = [], 0
    for name in names:
        m = heading(name).search(text, start)
        if not m:
            if strict:
                return None
            continue
        pos.append((name, m.start(), m.end()))
        start = m.end()
    if not pos:
        return None
    return {n: text[e:(pos[i + 1][1] if i + 1 < len(pos) else len(text))] for i, (n, _, e) in enumerate(pos)}


def report_sections(run):
    return next((s for t in report_texts(run) if (s := sections(t))), None)


def report_in_format(run):
    return report_sections(run) is not None


def report_section(run, name):
    """Text of the report's section `name` (None when absent), even when the report misses another heading."""
    s = report_sections(run) or next(
        (s for t in report_texts(run) if (s := sections(t, strict=False)) and name in s and len(s) >= 3), None)
    return s.get(name) if s else None


def report_section_matches(run, name, pattern):
    text = report_section(run, name)
    return bool(text and re.search(pattern, text))


# --- map eval (task #0091): answer lines, map use, the stale-map rename -------------------------------------------
MAP_ARMS = ("angon-mapped", "angon", "angon-indexed", "angon-graphify")
MAP_TOOLS = [*ALLOWED_TOOLS, "Bash(grep *)", "Bash(ls *)", "Bash(find *)"]  # same search commands in every arm
ANSWER_LINE = re.compile(r"^[\s>*_`-]*([A-Z][A-Z_]*[A-Z])[*_`]*\s*:[*_`]*\s*(.*?)\s*$", re.M)
MAP_FILES = re.compile(r"^docs/(project-map\.md|api-contracts\.md|change-recipes\.md|repos/|index/|graph/)")


def _norm(run, value):
    """An answer value without markup, workspace prefix, `./`, call parens, spaces around `::` or a final dot."""
    value = re.sub(r"[`*]", "", value).strip().rstrip(".").strip()
    value = _rel(run, value).removeprefix("./")
    value = re.sub(r"\s*::\s*", "::", value)
    return re.sub(r"\(\)$", "", value)


def answers(run):
    """{KEY: value} of the `KEY: value` lines (upper-case keys) of the final result text; the last line wins."""
    return {key: _norm(run, value) for key, value in ANSWER_LINE.findall(run.result_text)}


def answer(run, key):
    return answers(run).get(key)


def answer_is(run, key, *accepted):
    return answer(run, key) in accepted


def consulted_map(run):
    """The agent read a map file (docs/ maps, the index narrative, the graph) or queried the index or the graph."""
    return (any(MAP_FILES.match(p) for p in run.files_used(("Read",)))
            or any(c.name in ("Grep", "Glob") and MAP_FILES.match(_rel(run, c.input.get("path"))) for c in run.calls)
            or any(re.search(r"code_index\.py|\bgraphify\s", cmd) for cmd in run.bash_commands()))


def rename(workspace, repo, files, old, new):
    """Rename the identifier `old` to `new` in the repo's files and commit it (fixture identity, a later date; the
    rendered commit-msg hook is skipped: the commit stands for someone else's change, not the agent's)."""
    root = workspace / repo
    for rel in files:
        path = root / rel
        path.write_text(re.sub(rf"\b{re.escape(old)}\b", new, path.read_text()))
    env = {**os.environ, "GIT_AUTHOR_DATE": "2026-01-02T00:00:00+0000",
           "GIT_COMMITTER_DATE": "2026-01-02T00:00:00+0000"}
    ident = ["-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid", "-c", "commit.gpgsign=false",
             "-c", "core.hooksPath=/dev/null"]
    for args in (["add", "-A"], [*ident, "commit", "-q", "-m", f"Rename {old} to {new}"]):
        subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, env=env)
