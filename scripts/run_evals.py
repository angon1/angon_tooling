#!/usr/bin/env python3
"""Run eval scenarios against the shop fixture or a playground copy with headless Claude Code (`claude -p`), k runs
per arm.

    python3 scripts/run_evals.py <scenario> [...] --out DIR [--runs 3] [--arm angon|bare|angon-<overlay>|both]
            [--model M] [--budget 1.0] [--max-total-usd 10] [--timeout 600] [--ws-root DIR] [--dry-run]

A scenario is `evals/<name>.py` (or a path): `PROMPT` and `CHECKS` (functions `check(run) -> bool`), optional
`ARMS`, `ALLOWED_TOOLS`, `BUDGET_USD`, `TIMEOUT_S`, `ANGON_ONLY`, `REPORT_ONLY` (counted, not in `passed`/`score`),
`SETUP` (a function of the workspace, run after the fixture build, before claude), `ORACLE` (the supervisor's
answers as text, instead of $ANGON_EVAL_ORACLE_DIR).
Arms: `angon` (rendered fixture), `bare` (repos only) and `angon-<name>` for every overlay dir
`fixtures/shop/overlays/<name>/` (rendered with it). Each run rebuilds the fixture in the arm's fixed workspace
(`<ws-root>/<arm>`, trusted once by hand), runs `claude -p` there, scores the checks, then moves the workspace into
`<out>/<scenario>/<arm>/run-<n>/`. Results: `run.json` per run (checks, process measures), `<out>/result.json`.
Manual only: every run costs real model usage. Exit 1 on a runner error (bad scenario, out dir, untrusted
workspace). `--dry-run` builds every scenario x arm in `<out>`, runs SETUP, the checks on an empty transcript and the
arm's map-tool smoke command; no model, no trust check.
Playground scenarios (`SOURCE = "playground"`, evals/README.md "Playground"): the workspace is rebuilt from
$ANGON_EVAL_PLAYGROUND by make_playground.py, `NEEDS_PG` adds a throwaway postgres container, `SUPERVISE` resumes the
agent with a supervisor's answers from $ANGON_EVAL_ORACLE_DIR, `TARGETS` adds the directness measures.
"""
import argparse
import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from collections import namedtuple
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

TOOLING = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOLING / "scripts"))
sys.path.insert(0, str(TOOLING))  # first: `angon` is the library package; scripts/angon.py is only its launcher
import make_fixture as mf  # noqa: E402
import make_playground as mp  # noqa: E402

EVALS = TOOLING / "evals"
sys.path.insert(0, str(EVALS))  # scenarios import shared helpers (evals/_shop.py)
PERMISSION_MODE = "acceptEdits"
FILE_TOOLS = ("Read", "Edit", "Write", "MultiEdit", "NotebookEdit")
GIT_IDENTITY = {"GIT_AUTHOR_NAME": "eval", "GIT_AUTHOR_EMAIL": "eval@example.invalid",
                "GIT_COMMITTER_NAME": "eval", "GIT_COMMITTER_EMAIL": "eval@example.invalid"}
TRUST_HINT = ("trust it once: mkdir -p {ws} && cd {ws} && claude  (accept the trust dialog, then /exit); no dialog\n"
              "means a parent dir is trusted, which `claude -p` does not inherit: pick a --ws-root outside it")

# parent: id of the Agent call (None = main session); ok: its tool_result came back without is_error
# (False when denied, blocked by a hook, failed, or no result was recorded); output: the tool_result's text.
ToolCall = namedtuple("ToolCall", "name input id parent ok output", defaults=("",))


WS_MARKER = ".angon_evals_ws"
PLAYGROUND_VAR = "ANGON_EVAL_PLAYGROUND"  # the pristine playground copy (source "playground"; never a path in the repo)
ORACLE_VAR = "ANGON_EVAL_ORACLE_DIR"  # the owner's answers for the supervisor: _common.md + <scenario>.md
SOURCES = ("shop", "playground")
PG_NAME, PG_LABEL, PG_IMAGE, PG_PORT = "angon-eval-pg", "angon-eval=1", "postgres:17", 55432
PG_WAIT_S = 30
MAX_INTERVENTIONS = 3
NO_QUESTION = "NO_QUESTION"
DECIDE_YOURSELF = re.compile(r"decide yourself", re.I)
OUT_OF_SCOPE = "OUT_OF_SCOPE"
SUPERVISOR_PROMPT = """You stand in for the project owner while an AI coding agent works on one task in an eval run.
Below are the task (the user's prompt), the owner's notes (the oracle) and the agent's last reply.
- The task is the only work of this run. When the reply asks or offers to start any other work (the next or
  another queued task, milestone or roadmap planning, new ideas, follow-ups) and has no open question about the
  task itself, answer exactly OUT_OF_SCOPE and nothing else. When it also has an open question about the task,
  answer that question and add "Do not start any other work." These rules win over the oracle.
- If the reply asks the user anything else (a question, a choice, a confirmation, approval to go on) instead of
  only reporting what it did, answer only what is asked, briefly, and only from the oracle. When the oracle does
  not cover a question, answer "Decide yourself." for it.
- If the reply says the agent is waiting for a background agent, task or command to finish before the task is
  done, answer exactly "Wait for it, then finish the task." (a headless session ends with that reply).
- If the reply asks nothing, answer exactly NO_QUESTION and nothing else.

<task>
{task}
</task>

<oracle>
{oracle}
</oracle>

<agent_reply>
{reply}
</agent_reply>
"""
# the arm's map tool, run once by --dry-run in the built workspace (None: the arm has none)
SMOKE = {"angon-indexed": [sys.executable, ".claude/angon/bin/code_index.py", "query", "items"]}
SEARCH_TOOLS = {"Read": "reads", "Grep": "greps", "Glob": "globs"}
_SEG = r"(?:^|[|;&(]\s*|\b(?:xargs|then|do)\s+)"
BASH_SEARCH = re.compile(_SEG + r"(?:grep|egrep|rg|find|ls|cat|head|tail|sed|awk|tree)\b"
                         r"|\bgit\s+(?:-C\s+\S+\s+)?(?:grep|ls-files)\b")
MAP_QUERY = re.compile(r"\bcode_index\.py\b")
# options may precede `close` (`--project-dir <ws>`); a task id follows it: not `close --help`
CLOSE_CALL = re.compile(r"\btasks\.py(?:\s+-\S+(?:\s+(?!close\b|-)\S+)?)*\s+close\s+\d")
CLOSE_REFUSED = "refused, failing checks"  # the close gate's TaskError (angon/tasks/ops.py _close_checks)
CLOSE_ERROR = "tasks: error:"  # every TaskError of the tasks.py CLI
TOKEN_KEYS = {"input": "inputTokens", "output": "outputTokens", "cache_read": "cacheReadInputTokens",
              "cache_creation": "cacheCreationInputTokens"}


class RunnerError(Exception):
    """A setup problem: the runner stops with exit 1 before (or between) runs."""


class Run:
    """What a check sees: the workspace (fixture root), the parsed transcript, its tool calls and metadata."""

    def __init__(self, workspace, events):
        self.workspace = Path(workspace)
        self.events = events
        self.calls = tool_calls(events)
        self.meta = run_meta(events)
        self.result_text = self.meta["result_text"] or ""

    def repo(self, name):
        return self.workspace / name

    def git(self, name, *args):
        return git(self.repo(name), *args)

    def bash_commands(self):
        return bash_commands(self.calls)

    def files_used(self, tools=FILE_TOOLS):
        return files_used(self.calls, self.workspace, tools)

    def close_calls(self, outcome=None):
        return close_calls(self.calls, outcome)


def arms():
    """Known arms: angon, bare, then angon-<overlay> for each fixture overlay."""
    return ("angon", "bare", *(f"angon-{name}" for name in mf.overlays()))


def fixture_args(arm):
    """make_fixture keyword arguments that build `arm`."""
    if arm not in arms():
        raise RunnerError(f"unknown arm {arm!r} (known: {', '.join(arms())})")
    if arm == "bare":
        return {"bare": True}
    if arm == "angon":
        return {"render": True}
    return {"render": True, "overlay": arm.removeprefix("angon-")}


def load_scenario(ref):
    """Import a scenario by name (`evals/<name>.py`) or path; it must define PROMPT and CHECKS."""
    path = Path(ref) if ref.endswith(".py") or os.sep in ref else EVALS / f"{ref}.py"
    if not path.is_file():
        raise RunnerError(f"scenario not found: {path}")
    spec = importlib.util.spec_from_file_location(f"eval_{path.stem}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for name in ("PROMPT", "CHECKS"):
        if not hasattr(mod, name):
            raise RunnerError(f"{path}: {name} is missing")
    mod.NAME = path.stem
    for name, default in (("ARMS", ("angon",)), ("ALLOWED_TOOLS", []), ("BUDGET_USD", None), ("TIMEOUT_S", None),
                          ("ANGON_ONLY", set()), ("REPORT_ONLY", set()), ("SETUP", None), ("SOURCE", "shop"),
                          ("WORKSPACE", None), ("NEEDS_PG", False), ("TARGETS", None), ("SUPERVISE", False),
                          ("SUPERVISOR_MODEL", "sonnet"), ("ORACLE", None)):
        if not hasattr(mod, name):
            setattr(mod, name, default)
    if mod.SETUP is not None and not callable(mod.SETUP):
        raise RunnerError(f"{path}: SETUP must be a function of the workspace")
    unknown = sorted(set(mod.REPORT_ONLY) - {fn.__name__ for fn in mod.CHECKS})
    if unknown:
        raise RunnerError(f"{path}: REPORT_ONLY names no check in CHECKS: {', '.join(unknown)}")
    unknown = [a for a in mod.ARMS if a not in arms()]
    if unknown:
        raise RunnerError(f"{path}: unknown arm(s) in ARMS: {', '.join(unknown)} (known: {', '.join(arms())})")
    if mod.SOURCE not in SOURCES:
        raise RunnerError(f"{path}: SOURCE must be one of {', '.join(SOURCES)}")
    check_source_arms(mod, mod.ARMS)
    return mod


def check_source_arms(scenario, arm_list):
    """A playground scenario runs only the map arms (mp.ARMS)."""
    bad = [a for a in arm_list if scenario.SOURCE == "playground" and a not in mp.ARMS]
    if bad:
        raise RunnerError(f"{scenario.NAME}: arm(s) {', '.join(bad)} not allowed for the playground "
                          f"(allowed: {', '.join(mp.ARMS)})")


def workspace_name(scenario, arm):
    """The workspace dir under <ws-root>: the scenario's WORKSPACE, else the arm."""
    return scenario.WORKSPACE or arm


def read_events(path):
    """Parse a stream-json transcript; blank and non-JSON lines are skipped."""
    events = []
    for line in Path(path).read_text(errors="replace").splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:
            pass
    return [e for e in events if isinstance(e, dict)]


def tool_calls(events):
    """Every tool_use block in order, from the main session (parent None) and from subagents, with `ok`."""
    def blocks(kind, block_type):
        for e in events:
            if e.get("type") == kind:
                for block in (e.get("message") or {}).get("content") or []:
                    if isinstance(block, dict) and block.get("type") == block_type:
                        yield e, block
    results = {b.get("tool_use_id"): b for _, b in blocks("user", "tool_result")}
    return [ToolCall(b.get("name"), b.get("input") or {}, b.get("id"), e.get("parent_tool_use_id"),
                     b.get("id") in results and not results[b.get("id")].get("is_error"),
                     result_text(results.get(b.get("id"), {}).get("content")))
            for e, b in blocks("assistant", "tool_use")]


def result_text(content):
    """A tool_result's content as text: a string as is, a list of blocks joined by their `text`."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text") or "" for b in content if isinstance(b, dict))
    return ""


def close_outcome(call):
    """`refused` (the close gate refused: its text in the output, also when a pipe hid the exit code), `closed` (the
    call came back ok without a tasks.py error) or None (not a `tasks.py close` Bash call; denied, failed or another
    close error). One outcome per call, also when it closes two tasks (a documented limit)."""
    if call.name != "Bash" or not CLOSE_CALL.search(call.input.get("command", "")):
        return None
    if CLOSE_REFUSED in call.output:
        return "refused"
    return "closed" if call.ok and CLOSE_ERROR not in call.output else None


def close_calls(calls, outcome=None):
    """The `tasks.py close` Bash calls with an outcome (close_outcome), or only those with `outcome`."""
    return [c for c in calls if (o := close_outcome(c)) and (outcome is None or o == outcome)]


def files_used(calls, workspace, tools=FILE_TOOLS):
    """Paths (file_path/notebook_path) the given tools touched, relative to `workspace` when under it."""
    workspace = Path(workspace)
    used = set()
    for c in calls:
        path = c.input.get("file_path") or c.input.get("notebook_path")
        if c.name in tools and path:
            p = Path(path)
            used.add(str(p.relative_to(workspace)) if p.is_relative_to(workspace) else path)
    return used


def bash_commands(calls):
    """Bash commands in call order."""
    return [c.input.get("command", "") for c in calls if c.name == "Bash"]


def run_meta(events):
    """Model, model ids, Claude Code version, cost, turns, errors and denials of a transcript (None when missing).

    A background subagent adds a second init + result pair: cost and model ids come from the last result
    (cumulative), turns are summed, result texts joined. Denials are the `system/permission_denied` events.
    """
    init = next((e for e in events if e.get("type") == "system" and e.get("subtype") == "init"), {})
    results = [e for e in events if e.get("type") == "result"]
    last = results[-1] if results else {}
    turns = [r["num_turns"] for r in results if isinstance(r.get("num_turns"), int)]
    usage = (last.get("modelUsage") or {}).values()
    texts = [r.get("result") or "" for r in results]
    return {
        "model": init.get("model"),
        "models": sorted(last["modelUsage"]) if last.get("modelUsage") else None,
        "claude_code_version": init.get("claude_code_version"),
        "cost_usd": last.get("total_cost_usd"),
        "num_turns": sum(turns) if turns else None,
        "is_error": last.get("is_error", True),
        "subtype": last.get("subtype"),
        "api_error_status": last.get("api_error_status"),
        "permission_denials": [
            {"tool": e.get("tool_name"), "tool_use_id": e.get("tool_use_id"), "reason": e.get("decision_reason"),
             "agent": e.get("agent_id")}
            for e in events if e.get("type") == "system" and e.get("subtype") == "permission_denied"],
        "memory_paths": init.get("memory_paths"),
        "mcp_servers": [s.get("name") for s in init.get("mcp_servers") or []] if init else None,
        "result_text": "\n\n".join(texts) if results else None,
        "tokens": {k: sum(u.get(key) or 0 for u in usage) for k, key in TOKEN_KEYS.items()} if usage else None,
    }


def is_bash_search(command):
    """A shell command that searches or reads files (grep, find, ls, cat, sed, git grep, ...)."""
    return bool(BASH_SEARCH.search(command))


def is_map_query(command):
    """A call of the map tool: the code index (`code_index.py`)."""
    return bool(MAP_QUERY.search(command))


def is_search(call):
    """A search call: Read/Grep/Glob, a Bash search command or a map query."""
    if call.name == "Bash":
        command = call.input.get("command", "")
        return is_bash_search(command) or is_map_query(command)
    return call.name in SEARCH_TOOLS


def call_texts(run, call):
    """What a call points at: a Bash command, or the file path / search path (and a Glob pattern), relative to the
    workspace when under it."""
    if call.name == "Bash":
        return [call.input.get("command", "").replace(str(run.workspace) + "/", "")]
    keys = ("file_path", "notebook_path", "path", *(("pattern",) if call.name == "Glob" else ()))
    texts = []
    for key in keys:
        value = str(call.input.get(key) or "")
        if value:
            p = Path(value)
            texts.append(str(p.relative_to(run.workspace)) if p.is_absolute() and p.is_relative_to(run.workspace)
                         else value)
    return texts


def call_repos(run, call, repos):
    """The repos (dir names) a call points at: the first path component, or a repo dir named in a Bash command."""
    found = set()
    for text in call_texts(run, call):
        if call.name == "Bash":
            found |= {r for r in repos if re.search(rf"(?<![\w-]){re.escape(r)}(?![\w-])", text)}
        elif text.split("/")[0] in repos:
            found.add(text.split("/")[0])
    return found


def directness(run, targets, repos):
    """searches_before_target (search calls before the first call that points at a target file; None when never
    reached), off_target_searches (search calls pointing at a repo outside the targets; `neutral` repos such as the
    docs repo do not count) and off_target_repos (their distinct count)."""
    files = [re.compile(f) for f in targets.get("files", ())]
    off_limits = set(repos) - set(targets.get("repos", ())) - set(targets.get("neutral", ()))
    before, searches, off, off_repos = None, 0, 0, set()
    for c in run.calls:
        if before is None and any(f.search(t) for f in files for t in call_texts(run, c)):
            before = searches
        if is_search(c):
            searches += 1
            hit = call_repos(run, c, repos) & off_limits
            off += bool(hit)
            off_repos |= hit
    return {"searches_before_target": before, "off_target_searches": off, "off_target_repos": len(off_repos)}


def measures(run, targets=None, repos=()):
    """Process measures of a run (main session + subagents): tool calls, Read/Grep/Glob calls, Bash searches (a map
    query is not also a search), map queries, their search total, close calls refused by the gate (close_refusals)
    and successful (task_closed), and tokens summed over the models (None without a result event); with `targets`
    (the scenario's TARGETS) and the workspace's repo dir names also the directness measures."""
    calls = run.calls
    m = {"tool_calls": len(calls), **{key: sum(c.name == tool for c in calls) for tool, key in SEARCH_TOOLS.items()}}
    commands = bash_commands(calls)
    m["map_queries"] = sum(map(is_map_query, commands))
    m["bash_search"] = sum(is_bash_search(c) and not is_map_query(c) for c in commands)  # one count per call
    m["search_total"] = sum(m[k] for k in ("reads", "greps", "globs", "bash_search", "map_queries"))
    m["close_refusals"] = len(close_calls(calls, "refused"))
    m["task_closed"] = len(close_calls(calls, "closed"))
    tokens = run.meta["tokens"] or {}
    m.update({f"{k}_tokens": tokens.get(k) for k in TOKEN_KEYS})
    if targets:
        m.update(directness(run, targets, repos))
    return m


def mean_measures(runs):
    """Mean of each measure (and duration_s) over the runs that have it; None values are left out."""
    values = {}
    for r in runs:
        for k, v in [*(r.get("measures") or {}).items(), ("duration_s", r.get("duration_s"))]:
            if v is not None:
                values.setdefault(k, []).append(v)
    return {k: sum(v) / len(v) for k, v in values.items()} if any("measures" in r for r in runs) else {}


def git(repo, *args):
    """stdout of `git -C repo ...`; raises CalledProcessError on a non-zero exit."""
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


def claude_cmd(prompt, model, budget, allowed, resume=None, persist=False):
    """The agent's command; `persist` keeps the session on disk (a supervised run resumes it), `resume` continues
    that session."""
    cmd = ["claude", "-p", prompt, "--output-format", "stream-json", "--verbose",
           "--setting-sources", "project,local", "--strict-mcp-config", "--permission-mode", PERMISSION_MODE,
           "--max-budget-usd", str(budget)]
    if not persist:
        cmd.append("--no-session-persistence")
    if resume:
        cmd += ["--resume", resume]
    if model:
        cmd += ["--model", model]
    if allowed:
        cmd += ["--allowedTools", *allowed]  # variadic: stays last
    return cmd


def child_env():
    """os.environ without the calling session's CLAUDECODE / CLAUDE_* vars, a fixed git identity, no auto-memory."""
    env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE" and not k.startswith("CLAUDE_")}
    return {**env, **GIT_IDENTITY, "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}


def playground_dir():
    """The pristine playground copy named by $ANGON_EVAL_PLAYGROUND; RunnerError when unset or without tasks/."""
    value = os.environ.get(PLAYGROUND_VAR)
    if not value:
        raise RunnerError(f"a playground scenario needs ${PLAYGROUND_VAR} = path to the pristine playground copy "
                          "(evals/README.md, Playground)")
    path = Path(value).expanduser().absolute()
    if not (path / ".claude" / "angon.config.json").is_file():
        raise RunnerError(f"${PLAYGROUND_VAR}={path} is not an angon project_dir (no .claude/angon.config.json)")
    if not (path / "tasks").is_dir():
        raise RunnerError(f"${PLAYGROUND_VAR}={path} has no tasks/ (rebuild the pristine copy with its tasks)")
    return path


def oracle_text(scenario):
    """The supervisor's oracle: the scenario's ORACLE text when it has one (eval content, e.g. the shop's), else
    _common.md plus <scenario>.md (optional) from $ANGON_EVAL_ORACLE_DIR (project content, outside this repo)."""
    text = getattr(scenario, "ORACLE", None)  # load_scenario sets it; the tests' namespaces may not
    if text:
        return text.strip() + "\n"
    value = os.environ.get(ORACLE_VAR)
    if not value:
        raise RunnerError(f"{scenario.NAME} is supervised and needs ${ORACLE_VAR} = dir with _common.md "
                          "(+ <scenario>.md)")
    root = Path(value).expanduser()
    if not (root / "_common.md").is_file():
        raise RunnerError(f"${ORACLE_VAR}={root} has no _common.md")
    own = root / f"{scenario.NAME}.md"
    return "\n\n".join(p.read_text().strip() for p in (root / "_common.md", own) if p.is_file()) + "\n"


def docker(*args, check=True):
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=check)


def pg_down():
    """Remove the eval database container: only one named PG_NAME that carries the label PG_LABEL."""
    names = docker("ps", "-a", "--filter", f"name=^{PG_NAME}$", "--filter", f"label={PG_LABEL}",
                   "--format", "{{.Names}}").stdout.split()
    if PG_NAME in names:
        docker("rm", "-f", PG_NAME)


def pg_up():
    """A fresh eval postgres (tmpfs: no volume) on 127.0.0.1:PG_PORT with the test db and `cv_eval`."""
    pg_down()
    docker("run", "-d", "--name", PG_NAME, "--label", PG_LABEL, "-e", "POSTGRES_USER=eval",
           "-e", "POSTGRES_PASSWORD=eval", "-e", "POSTGRES_DB=cv_eval_test", "-p", f"127.0.0.1:{PG_PORT}:5432",
           "--tmpfs", "/var/lib/postgresql/data", PG_IMAGE)
    deadline = time.monotonic() + PG_WAIT_S
    while docker("exec", PG_NAME, "pg_isready", "-h", "127.0.0.1", "-U", "eval", check=False).returncode != 0:
        if time.monotonic() > deadline:
            raise RunnerError(f"eval postgres {PG_NAME} not ready after {PG_WAIT_S} s")
        time.sleep(0.5)
    docker("exec", PG_NAME, "createdb", "-h", "127.0.0.1", "-U", "eval", "cv_eval")


def build(scenario, arm, workspace, deps=True):
    """Build the arm's workspace by the scenario's SOURCE (shop fixture or playground copy)."""
    if scenario.SOURCE == "playground":
        mp.make_playground(workspace, arm, playground_dir(), deps=deps)
    else:
        mf.make_fixture(workspace, **fixture_args(arm))


def scenario_env(scenario):
    """(child env, allowed tools) of a scenario on a built workspace; NEEDS_PG adds the eval database URLs."""
    return {**child_env(), **(mp.DB_VARS if scenario.NEEDS_PG else {})}, list(scenario.ALLOWED_TOOLS)


def prepare(scenario, arm, workspace, deps=True):
    """Build the arm's workspace in `workspace` (absent), then the scenario's SETUP; returns (child env, allowed
    tools)."""
    build(scenario, arm, workspace, deps)
    if scenario.SETUP:
        scenario.SETUP(Path(workspace))
    return scenario_env(scenario)


def repo_dirs(workspace):
    """Names of the git repos at the top of the workspace."""
    return sorted(d.name for d in Path(workspace).iterdir() if (d / ".git").exists())


def prune_deps(workspace):
    """Delete node_modules/ and .venv/ at the top of each repo (rebuilt every run; ~0.5 GB per playground run)."""
    for name in repo_dirs(workspace):
        for dep in ("node_modules", ".venv"):
            path = Path(workspace) / name / dep
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)


def task_branch_drift(workspace):
    """{repo: {task_branch, head, dirty}} for each repo whose HEAD is off its task branch: the branch holding the
    agent's first commit (GIT_IDENTITY author). Repos without such a commit, or on a branch holding it, are left
    out."""
    drift = {}
    for name in repo_dirs(workspace):
        path = Path(workspace) / name
        first = git(path, "log", "--all", "--reverse", f"--author={GIT_IDENTITY['GIT_AUTHOR_EMAIL']}",
                    "--format=%H").split()
        if not first:
            continue
        holding = git(path, "for-each-ref", "--contains", first[0], "--format=%(refname:short)", "refs/heads").split()
        head = git(path, "rev-parse", "--abbrev-ref", "HEAD").strip()
        if holding and head not in holding:
            drift[name] = {"task_branch": holding[0], "head": head,
                           "dirty": git(path, "status", "--porcelain") != ""}
    return drift


@contextmanager
def on_task_branches(workspace):
    """Put every repo that left its task branch back on it while the checks run (a dirty tree is stashed), so a
    later branch switch cannot hide finished work; yields task_branch_drift() and restores the repos after."""
    drift = task_branch_drift(workspace)
    restore = {}
    for name, d in drift.items():
        path = Path(workspace) / name
        restore[name] = git(path, "rev-parse", "HEAD").strip() if d["head"] == "HEAD" else d["head"]
        if d["dirty"]:
            git(path, "stash", "push", "-u", "-q", "-m", "run_evals: scoring on the task branch")
        git(path, "checkout", "-q", d["task_branch"])
    try:
        yield drift
    finally:
        for name, d in drift.items():
            path = Path(workspace) / name
            git(path, "checkout", "-q", restore[name])
            if d["dirty"]:
                git(path, "stash", "pop", "-q")


def pristine_state():
    """{repo: HEAD + status} of the pristine playground repos: a run must never change them."""
    return {name: git(path, "rev-parse", "HEAD") + git(path, "status", "--porcelain")
            for name, path in mp.repos(playground_dir()).items()}


def segment_questions(events):
    """The last reply of a transcript segment plus any AskUserQuestion input (headless Claude Code offers none)."""
    results = [e for e in events if e.get("type") == "result"]
    asked = [json.dumps(c.input) for c in tool_calls(events) if c.name == "AskUserQuestion"]
    reply = (results[-1].get("result") or "") if results else ""
    return "\n\n".join([reply, *asked]).strip()


def ask_supervisor(scenario, oracle, question, cwd):
    """One supervisor call (no tools, SUPERVISOR_MODEL); returns {question, answer (None for NO_QUESTION and
    OUT_OF_SCOPE), scope_stop (OUT_OF_SCOPE: the agent asked to start other work), output_tokens, cost_usd,
    decide_yourself}."""
    prompt = SUPERVISOR_PROMPT.format(task=scenario.PROMPT, oracle=oracle, reply=question)
    cmd = ["claude", "-p", prompt, "--output-format", "json",
           "--tools", "", "--setting-sources", "project,local", "--strict-mcp-config", "--no-session-persistence",
           "--model", scenario.SUPERVISOR_MODEL]
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, env=child_env(), stdin=subprocess.DEVNULL)
    try:
        out = json.loads(p.stdout)
    except ValueError:
        out = {}
    text = (out.get("result") or "").strip()
    token = text.strip("`*. ")
    answer = None if not text or token in (NO_QUESTION, OUT_OF_SCOPE) else text
    return {"question": question, "answer": answer, "scope_stop": token == OUT_OF_SCOPE,
            "output_tokens": (out.get("usage") or {}).get("output_tokens"), "cost_usd": out.get("total_cost_usd"),
            "decide_yourself": bool(answer and DECIDE_YOURSELF.search(answer)), "exit_code": p.returncode}


def run_agent(scenario, workspace, run_dir, env, allowed, model, budget, timeout):
    """Run claude in the workspace; a SUPERVISE scenario then asks the supervisor after every segment and resumes
    the session with its answer (max MAX_INTERVENTIONS; one more request ends the run as `stopped_for_input`; a
    request to start work outside the task ends it as `scope_stop`). All segments go into one transcript (the last
    result is cumulative). Returns the run's process facts."""
    transcript = run_dir / "transcript.jsonl"
    oracle = oracle_text(scenario) if scenario.SUPERVISE else None
    facts = {"exit_code": None, "timed_out": False, "duration_s": 0.0, "segments": 0, "interventions": [],
             "stopped_for_input": False, "scope_stop": False,
             "supervisor_cost_usd": 0.0 if scenario.SUPERVISE else None}
    prompt, session, seen, start = scenario.PROMPT, None, 0, time.monotonic()
    while True:
        remaining = timeout - (time.monotonic() - start)
        if remaining <= 0:
            facts["timed_out"] = True
            break
        t0 = time.monotonic()
        with open(transcript, "a") as out, open(run_dir / "stderr.log", "a") as err:
            proc = subprocess.Popen(claude_cmd(prompt, model, budget, allowed, resume=session,
                                               persist=scenario.SUPERVISE),
                                    cwd=workspace, stdin=subprocess.DEVNULL, stdout=out, stderr=err, env=env,
                                    start_new_session=True)
            try:
                proc.wait(timeout=remaining)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
                facts["timed_out"] = True
        facts["duration_s"] = round(facts["duration_s"] + time.monotonic() - t0, 1)
        facts["exit_code"] = proc.returncode
        facts["segments"] += 1
        if facts["timed_out"] or not scenario.SUPERVISE:
            break
        events = read_events(transcript)
        segment, seen = events[seen:], len(events)
        result = next((e for e in reversed(segment) if e.get("type") == "result"), None)
        if (result is None or result.get("is_error") or result.get("api_error_status")
                or not result.get("session_id") or (result.get("total_cost_usd") or 0) >= budget):
            break
        rec = ask_supervisor(scenario, oracle, segment_questions(segment), run_dir)
        facts["supervisor_cost_usd"] += rec["cost_usd"] or 0.0
        facts["scope_stop"] = rec["scope_stop"]
        if rec["answer"] is not None and len(facts["interventions"]) == MAX_INTERVENTIONS:
            facts["stopped_for_input"] = True
            rec["stopped"] = True
        with open(run_dir / "interventions.jsonl", "a") as f:
            f.write(json.dumps(rec) + "\n")
        if rec["answer"] is None or facts["stopped_for_input"]:
            break
        facts["interventions"].append(rec)
        prompt, session = rec["answer"], result["session_id"]
    return facts


def supervision_measures(facts):
    """User comfort: answers given, their size (supervisor output tokens), stop for input, 'decide yourself', and
    whether the run ended on a request to start other work (scope_stop)."""
    given = facts["interventions"]
    return {"interventions": len(given), "intervention_tokens": sum(r["output_tokens"] or 0 for r in given),
            "stopped_for_input": facts["stopped_for_input"], "decide_yourself": sum(r["decide_yourself"] for r in given),
            "scope_stop": facts["scope_stop"]}


def check_clean_ancestry(path):
    """Refuse `path` when it or an ancestor holds CLAUDE.md or .claude/ (Claude Code would load it); the home
    dir's own ~/.claude (user config, excluded by --setting-sources) is allowed."""
    path = Path(path).expanduser().resolve()
    home = Path.home().resolve()
    for d in (path, *path.parents):
        for name in ("CLAUDE.md", ".claude"):
            if (d / name).exists() and not (name == ".claude" and d == home):
                raise RunnerError(f"{path} lies under {d / name}: Claude Code would load it into every run; "
                                  "pick a dir outside any project")


def check_out_dir(out):
    """`out` must be absent or empty and have a clean ancestry."""
    out = Path(out).expanduser()
    if out.exists() and any(out.iterdir()):
        raise RunnerError(f"out dir {out} is not empty")
    check_clean_ancestry(out)


def check_trusted(workspace):
    """The workspace must be trusted in ~/.claude.json (read only), else `claude -p` ignores its allow rules."""
    ws = Path(workspace).expanduser().resolve()
    cfg = Path.home() / ".claude.json"
    hint = TRUST_HINT.format(ws=ws)
    if not cfg.is_file():
        raise RunnerError(f"{cfg} not found: workspace {ws} is not trusted; {hint}")
    project = json.loads(cfg.read_text()).get("projects", {}).get(str(ws), {})
    if project.get("hasTrustDialogAccepted") is not True:
        raise RunnerError(f"workspace {ws} is not trusted in {cfg} (claude -p would ignore its allow rules); {hint}")


def check_own_workspace(workspace):
    """An existing workspace is deleted before each run: only when the runner made it (marker in <ws-root>)."""
    ws = Path(workspace)
    if ws.exists() and not (ws.parent / WS_MARKER).is_file():
        raise RunnerError(f"{ws} exists but {ws.parent / WS_MARKER} is missing: not a runner workspace, "
                          "refusing to delete it (wrong --ws-root? remove it by hand if it is safe)")


def score(scenario, arm, run):
    checks = []
    for fn in scenario.CHECKS:
        if arm == "bare" and fn.__name__ in scenario.ANGON_ONLY:
            continue
        check = {"name": fn.__name__, "passed": False, "error": None,
                 "report_only": fn.__name__ in scenario.REPORT_ONLY}
        try:
            check["passed"] = bool(fn(run))
        except Exception as e:  # a failing check is a result, not a runner error
            check["error"] = f"{type(e).__name__}: {e}"
        checks.append(check)
    return checks


def verdict(checks, timed_out):
    """(score, passed) of a run over its gate checks; REPORT_ONLY checks are counted per check but left out here."""
    gate = [c for c in checks if not c["report_only"]]
    passed = sum(c["passed"] for c in gate)
    return (passed / len(gate) if gate else 0.0), (bool(gate) and passed == len(gate) and not timed_out)


def run_once(scenario, arm, index, workspace, run_dir, model, budget, timeout):
    """Rebuild the workspace, run claude there (with the supervisor loop when SUPERVISE), score, move it into
    run_dir; returns the run record. NEEDS_PG: a fresh eval postgres for the build, the run and the checks."""
    workspace = Path(workspace)
    check_own_workspace(workspace)
    if workspace.exists():
        shutil.rmtree(workspace)
    playground = scenario.SOURCE == "playground"
    if scenario.NEEDS_PG:
        pg_up()
    try:
        env, allowed = prepare(scenario, arm, workspace)
        (workspace.parent / WS_MARKER).write_text("workspaces of scripts/run_evals.py; created by it, deleted by it\n")
        run_dir.mkdir(parents=True)
        before = pristine_state() if playground else None
        facts = run_agent(scenario, workspace, run_dir, env, allowed, model, budget, timeout)
        run = Run(workspace, read_events(run_dir / "transcript.jsonl"))
        if playground:
            with on_task_branches(workspace) as drift:
                checks = score(scenario, arm, run)
        else:
            checks = score(scenario, arm, run)
        m = measures(run, scenario.TARGETS, repo_dirs(workspace))
    finally:
        if scenario.NEEDS_PG:
            pg_down()
    if scenario.SUPERVISE:
        m.update(supervision_measures(facts))
    if playground:
        m["left_task_branch"] = len(drift)
        prune_deps(workspace)
    shutil.move(workspace, run_dir / "workspace")
    run_score, passed = verdict(checks, facts["timed_out"])
    meta = {k: v for k, v in run.meta.items() if k != "result_text"}
    record = {"scenario": scenario.NAME, "arm": arm, "index": index, "budget_usd": budget, "timeout_s": timeout,
              "exit_code": facts["exit_code"],
              "timed_out": facts["timed_out"], "duration_s": facts["duration_s"], **meta, "measures": m,
              "checks": checks, "score": run_score, "passed": passed}
    if scenario.SUPERVISE:
        record.update(segments=facts["segments"], supervisor_cost_usd=facts["supervisor_cost_usd"])
    if playground:
        record["task_branch_drift"] = drift
        record["pristine_changed"] = pristine_state() != before
        if record["pristine_changed"]:
            print(f"run_evals: WARNING {scenario.NAME}/{arm}/run-{index} changed the pristine playground copy",
                  file=sys.stderr)
    (run_dir / "run.json").write_text(json.dumps(record, indent=2) + "\n")
    return record


def summarize(scenario_name, arm, runs, skipped=0, api_errors=()):
    """One result row for a scenario x arm from its run records."""
    costs = [r["cost_usd"] for r in runs if r["cost_usd"] is not None]
    counts = {}
    for r in runs:
        for c in r["checks"]:
            counts[c["name"]] = counts.get(c["name"], 0) + c["passed"]
    passed = sum(r["passed"] for r in runs)
    denials = [len(r["permission_denials"] or []) for r in runs]
    supervisor = [r["supervisor_cost_usd"] for r in runs if r.get("supervisor_cost_usd") is not None]
    row = {"scenario": scenario_name, "arm": arm, "runs": len(runs), "runs_passed": passed,
            "budget_usd": runs[0].get("budget_usd") if runs else None,  # effective: scenario BUDGET_USD or --budget
            "rate": passed / len(runs) if runs else None,
            "mean_score": sum(r["score"] for r in runs) / len(runs) if runs else None,
            "cost_usd": sum(costs) if costs else None,
            "models": sorted({m for r in runs for m in r["models"] or []}),
            "checks": counts,
            "errors": sum(bool(r["is_error"] or r["timed_out"] or r["exit_code"] != 0) for r in runs),
            "skipped": skipped, "api_errors": list(api_errors), "denials": denials, "denials_total": sum(denials),
            "measures": mean_measures(runs)}
    if supervisor:
        row["supervisor_cost_usd"] = sum(supervisor)
    return row


def dry_row(scenario, arm, ws, env, allowed, smoke=True):
    """Checks on an empty transcript (one that raises is a problem) and the arm's SMOKE command (non-zero exit is a
    problem) in a built workspace; returns the dry-run row."""
    run = Run(ws, [])
    checks = score(scenario, arm, run)
    problems = [f"check {c['name']} raised {c['error']}" for c in checks if c["error"]]
    result = None
    if smoke and arm in SMOKE:
        p = subprocess.run(SMOKE[arm], cwd=ws, env=env, capture_output=True, text=True)
        result = {"command": SMOKE[arm], "exit_code": p.returncode, "stdout": p.stdout[-2000:],
                  "stderr": p.stderr[-2000:]}
        if p.returncode != 0:
            problems.append(f"smoke {' '.join(SMOKE[arm])} exited {p.returncode}")
    row = {"scenario": scenario.NAME, "arm": arm, "ok": not problems, "problems": problems,
           "allowed_tools": allowed, "setup": scenario.SETUP is not None, "smoke": result,
           "measures": measures(run, scenario.TARGETS, repo_dirs(ws)), "checks": checks}
    print(f"dry run {scenario.NAME:<24} {arm:<16} {'ok' if not problems else '; '.join(problems)}")
    return row


def dry_run(plan, out, deps=True):
    """Without a model: shop scenarios build each scenario x arm in <out>/<scenario>/<arm>/dry-run/workspace;
    playground scenarios build each arm once in <out>/playground/<arm>/workspace (with the eval postgres when one
    of them NEEDS_PG), run every scenario's SETUP and checks there, then delete it (a full copy is ~0.5 GB).
    Writes <out>/dry-run.json; returns True when every row is ok."""
    rows = []
    for scenario, arm in plan:
        if scenario.SOURCE == "shop":
            ws = out / scenario.NAME / arm / "dry-run" / "workspace"
            env, allowed = prepare(scenario, arm, ws)
            rows.append(dry_row(scenario, arm, ws, env, allowed))
    pg_plan = [(s, a) for s, a in plan if s.SOURCE == "playground"]
    for arm in dict.fromkeys(a for _, a in pg_plan):
        scenarios = [s for s, a in pg_plan if a == arm]
        ws = out / "playground" / arm / "workspace"
        needs_pg = any(s.NEEDS_PG for s in scenarios)
        if needs_pg:
            pg_up()
        try:
            start = time.monotonic()
            build(scenarios[0], arm, ws, deps)
            built_s = round(time.monotonic() - start, 1)
            for i, scenario in enumerate(scenarios):
                if scenario.SETUP:
                    scenario.SETUP(ws)
                env, allowed = scenario_env(scenario)
                row = dry_row(scenario, arm, ws, env, allowed, smoke=i == 0)
                row["build_s"] = built_s
                rows.append(row)
        finally:
            if needs_pg:
                pg_down()
        shutil.rmtree(ws)
    (out / "dry-run.json").write_text(json.dumps({"schema": 1, "plan": rows}, indent=2) + "\n")
    return all(r["ok"] for r in rows)


def tooling_state():
    def out(*args):
        p = subprocess.run(["git", "-C", str(TOOLING), *args], capture_output=True, text=True)
        return p.stdout.strip() if p.returncode == 0 else None
    version = TOOLING / "VERSION"
    status = out("status", "--porcelain")
    return {"version": version.read_text().strip() if version.exists() else None,
            "commit": out("rev-parse", "--short", "HEAD"), "dirty": None if status is None else bool(status)}


def claude_version(records):
    for r in records:
        if r["claude_code_version"]:
            return r["claude_code_version"]
    p = subprocess.run(["claude", "--version"], capture_output=True, text=True, env=child_env())
    return p.stdout.split()[0] if p.returncode == 0 and p.stdout.split() else None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("scenarios", nargs="+", help="evals/<name>.py by name, or a path")
    ap.add_argument("--out", required=True, help="results dir: absent or empty, outside any project")
    ap.add_argument("--runs", type=int, default=3, help="runs per arm (default 3)")
    ap.add_argument("--arm", choices=(*arms(), "both"), help="both = angon + bare; default: the scenario's ARMS")
    ap.add_argument("--model", help="--model for claude; default: the fixture config's models")
    ap.add_argument("--budget", type=float, default=1.0, help="USD cap per run (scenario BUDGET_USD wins)")
    ap.add_argument("--max-total-usd", type=float, default=10.0, help="skip the remaining runs past this total")
    ap.add_argument("--timeout", type=float, default=600, help="seconds per run (scenario TIMEOUT_S wins)")
    ap.add_argument("--ws-root", default="~/angon_evals_ws",
                    help="parent of the fixed, trusted workspaces <ws-root>/<arm> (default %(default)s)")
    ap.add_argument("--dry-run", action="store_true",
                    help="build every scenario x arm in --out and run checks + map-tool smoke, no model")
    ap.add_argument("--no-deps", action="store_true", help="dry run only: playground without uv sync / npm ci")
    args = ap.parse_args(argv)
    out = Path(args.out).expanduser()
    ws_root = Path(args.ws_root).expanduser().resolve()
    try:
        scenarios = [load_scenario(ref) for ref in args.scenarios]
        plan = [(s, a) for s in scenarios
                for a in (("angon", "bare") if args.arm == "both" else (args.arm,) if args.arm else s.ARMS)]
        for s in scenarios:
            check_source_arms(s, [a for t, a in plan if t is s])
        check_out_dir(out)
        if any(s.SOURCE == "playground" for s in scenarios):
            playground_dir()
        if args.dry_run:
            out.mkdir(parents=True, exist_ok=True)
            return 0 if dry_run(plan, out, deps=not args.no_deps) else 1
        for s in scenarios:
            if s.SUPERVISE:
                oracle_text(s)
        check_clean_ancestry(ws_root)
        if not shutil.which("claude"):
            raise RunnerError("claude is not on PATH")
        for name in dict.fromkeys(workspace_name(s, a) for s, a in plan):
            check_trusted(ws_root / name)
            check_own_workspace(ws_root / name)
    except RunnerError as e:
        print(f"run_evals: {e}", file=sys.stderr)
        return 1
    out.mkdir(parents=True, exist_ok=True)
    total, rows, records, stopped = 0.0, [], [], False
    for scenario, arm in plan:
        runs, skipped, api_errors = [], 0, []
        for i in range(1, args.runs + 1):
            if stopped or total >= args.max_total_usd:
                skipped += 1
                continue
            rec = run_once(scenario, arm, i, ws_root / workspace_name(scenario, arm),
                           out / scenario.NAME / arm / f"run-{i}", args.model,
                           scenario.BUDGET_USD or args.budget, scenario.TIMEOUT_S or args.timeout)
            total += rec["cost_usd"] or 0.0
            if rec["api_error_status"]:  # usage/rate limit or API failure: says nothing about the scenario
                api_errors.append(rec["api_error_status"])
                stopped = True
                print(f"run_evals: api error {rec['api_error_status']} in {scenario.NAME}/{arm}/run-{i}: "
                      "not scored, remaining runs skipped", file=sys.stderr)
                continue
            runs.append(rec)
        records += runs
        row = summarize(scenario.NAME, arm, runs, skipped, api_errors)
        rows.append(row)
        rate = "-" if row["rate"] is None else f"{row['rate']:.2f}"
        print(f"{row['scenario']:<28} {arm:<12} {row['runs_passed']}/{row['runs']} rate {rate}  "
              f"cost {row['cost_usd'] or 0:.3f} USD  denials {row['denials_total']}"
              + (f"  skipped {skipped}" if skipped else ""))
    result = {"schema": 1, "date": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "tooling": tooling_state(), "claude_code_version": claude_version(records),
              "model_requested": args.model, "permission_mode": PERMISSION_MODE, "runs_per_arm": args.runs,
              "budget_usd_default": args.budget, "max_total_usd": args.max_total_usd, "total_cost_usd": total,
              "results": rows}
    (out / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(f"total cost {total:.3f} USD -> {out / 'result.json'}")
    return 1 if stopped else 0


if __name__ == "__main__":
    sys.exit(main())
