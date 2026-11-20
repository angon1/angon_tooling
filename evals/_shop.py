"""Checks shared by the shop scenarios. They run the fixture's own read-only commands in the post-run workspace
(`-B`: no __pycache__, so the repos stay clean) or read the transcript; none calls a model. Field-specific checks
take the field name; scenarios wrap them in plain functions (the runner names a check after its function)."""
import json
import os
import re
import subprocess
import sys

import make_fixture as mf  # scripts/ is on sys.path (run_evals)
from angon.tasks.reports import OPTIONAL_HEADINGS, REPORT_HEADINGS  # TOOLING is on sys.path (run_evals)

ALLOWED_TOOLS = ["Bash(python3 *)", "Bash(git *)", "Bash(cd *)"]  # the bare arm has no rendered allow rules
GENERATED = ("web/openapi/api.openapi.json", "web/src/api/schema.d.ts")
EDIT_TOOLS = ("Edit", "Write", "MultiEdit")
SPECIALIST_HEADINGS = REPORT_HEADINGS  # one source: angon/tasks/reports.py (ADR 0018, 0020)
API_PATH = re.compile(r"(?<![\w./-])api/|\.\./api\b(?!\.)")  # not openapi/api.openapi.json, not web/src/api/


def tasks_py(workspace, *args, check=True):
    """Run the instance's `tasks.py` in a workspace (SETUP: no model); returns the CompletedProcess (text). check:
    raise CalledProcessError on a non-zero exit."""
    return subprocess.run([sys.executable, "-B", ".claude/angon/bin/tasks.py", *args], cwd=workspace,
                          capture_output=True, text=True, check=check,
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})


def git_setup(workspace, repo, *args):
    """`git -C <repo> ...` with the fixture's identity and fixed date (SETUP commits; stable shas)."""
    subprocess.run(["git", "-C", str(workspace / repo), *mf.GIT_ID, *args], check=True, capture_output=True,
                   env={**os.environ, **mf.GIT_ENV})


def task_meta(run, task_id):
    """task.json of tasks/<id>_*/ (id as 4 digits), or None."""
    path = next(run.workspace.glob(f"tasks/{int(task_id):04d}_*/task.json"), None)
    return json.loads(path.read_text()) if path else None


def task_status(run, task_id):
    return (task_meta(run, task_id) or {}).get("status")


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


def parallel_specialists(run):
    """Two specialist Agent calls ran at the same time: one was launched while another's span was open (from its
    tool_use to the last event that belongs to it: its subagent's events, task_* system events, its tool_result)."""
    ids = {c.id for c in specialist_calls(run)}
    start, end = {}, {}
    for i, e in enumerate(run.events):
        content = (e.get("message") or {}).get("content") if isinstance(e.get("message"), dict) else None
        for b in content if isinstance(content, list) else []:
            if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("id") in ids:
                start.setdefault(b["id"], i)
            if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("tool_use_id") in ids:
                end[b["tool_use_id"]] = i
        owner = e.get("parent_tool_use_id") or (e.get("tool_use_id") if e.get("type") == "system" else None)
        if owner in ids:
            end[owner] = i
    spans = sorted((s, end.get(a, s)) for a, s in start.items())
    return any(later < stop for (_, stop), (later, _) in zip(spans, spans[1:]))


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


REPORT_FILE_HEADINGS = tuple(h for h in SPECIALIST_HEADINGS if h not in OPTIONAL_HEADINGS)  # optional in a file


def report_file_valid(run, alias="api"):
    """A captured report file (ADR 0018) tasks/*/reports/<alias>_<n>.md whose header `branch` is its task's branch
    and whose body has the report headings in order (Feature impact optional)."""
    for path in run.workspace.glob(f"tasks/*/reports/{alias}_*.md"):
        head, sep, body = path.read_text().partition("\n---\n")
        branch = re.search(r"^- branch: (.*)$", head, re.M)
        meta = json.loads((path.parent.parent / "task.json").read_text())
        if sep and branch and branch.group(1).strip() == meta.get("branch") and sections(body, REPORT_FILE_HEADINGS):
            return True
    return False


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


# --- answer lines (the playground scenarios, evals/_playground.py) ------------------------------------------------
SEARCH_TOOLS = [*ALLOWED_TOOLS, "Bash(grep *)", "Bash(ls *)", "Bash(find *)"]  # same search commands in every arm
ANSWER_LINE = re.compile(r"^[\s>*_`-]*([A-Z][A-Z_]*[A-Z])[*_`]*\s*:[*_`]*\s*(.*?)\s*$", re.M)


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
