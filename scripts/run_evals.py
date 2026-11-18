#!/usr/bin/env python3
"""Run eval scenarios against the shop fixture with headless Claude Code (`claude -p`), k runs per arm.

    python3 scripts/run_evals.py <scenario> [...] --out DIR [--runs 3] [--arm angon|bare|angon-<overlay>|both]
            [--model M] [--budget 1.0] [--max-total-usd 10] [--timeout 600] [--ws-root DIR] [--dry-run]

A scenario is `evals/<name>.py` (or a path): `PROMPT` and `CHECKS` (functions `check(run) -> bool`), optional
`ARMS`, `ALLOWED_TOOLS`, `BUDGET_USD`, `TIMEOUT_S`, `ANGON_ONLY`, `REPORT_ONLY` (counted, not in `passed`/`score`),
`SETUP` (a function of the workspace, run after the fixture build, before claude).
Arms: `angon` (rendered fixture), `bare` (repos only) and `angon-<name>` for every overlay dir
`fixtures/shop/overlays/<name>/` (rendered with it). Each run rebuilds the fixture in the arm's fixed workspace
(`<ws-root>/<arm>`, trusted once by hand), runs `claude -p` there, scores the checks, then moves the workspace into
`<out>/<scenario>/<arm>/run-<n>/`. Results: `run.json` per run (checks, process measures), `<out>/result.json`.
Manual only: every run costs real model usage. Exit 1 on a runner error (bad scenario, out dir, untrusted workspace,
arm `angon-graphify` without `$ANGON_EVAL_GRAPHIFY`). `--dry-run` builds every scenario x arm in `<out>`, runs the
arm setup, SETUP, the checks on an empty transcript and the arm's map-tool smoke command; no model, no trust check.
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
from datetime import datetime, timezone
from pathlib import Path

TOOLING = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOLING / "scripts"))
sys.path.insert(0, str(TOOLING))  # first: `angon` is the library package, not scripts/angon.py
import make_fixture as mf  # noqa: E402

EVALS = TOOLING / "evals"
sys.path.insert(0, str(EVALS))  # scenarios import shared helpers (evals/_shop.py)
PERMISSION_MODE = "acceptEdits"
FILE_TOOLS = ("Read", "Edit", "Write", "MultiEdit", "NotebookEdit")
GIT_IDENTITY = {"GIT_AUTHOR_NAME": "eval", "GIT_AUTHOR_EMAIL": "eval@example.invalid",
                "GIT_COMMITTER_NAME": "eval", "GIT_COMMITTER_EMAIL": "eval@example.invalid"}
TRUST_HINT = ("trust it once: mkdir -p {ws} && cd {ws} && claude  (accept the trust dialog, then /exit); no dialog\n"
              "means a parent dir is trusted, which `claude -p` does not inherit: pick a --ws-root outside it")

# parent: id of the Agent call (None = main session); ok: its tool_result came back without is_error
# (False when denied, blocked by a hook, failed, or no result was recorded).
ToolCall = namedtuple("ToolCall", "name input id parent ok")


WS_MARKER = ".angon_evals_ws"
GRAPHIFY_VAR = "ANGON_EVAL_GRAPHIFY"  # path to the `graphify` executable for arm angon-graphify (never installed here)
EVAL_BIN = ".eval-bin"  # <workspace>/.eval-bin: map tools of the arm, first on the child PATH
GRAPH = "docs/graph/merged.json"
# the arm's map tool, run once by --dry-run in the built workspace (None: the arm has none)
SMOKE = {"angon-indexed": [sys.executable, ".claude/angon/bin/code_index.py", "query", "items"],
         "angon-graphify": ["graphify", "query", "items", "--graph", GRAPH]}
SEARCH_TOOLS = {"Read": "reads", "Grep": "greps", "Glob": "globs"}
_SEG = r"(?:^|[|;&(]\s*|\b(?:xargs|then|do)\s+)"
BASH_SEARCH = re.compile(_SEG + r"(?:grep|egrep|rg|find|ls|cat|head|tail|sed|awk|tree)\b"
                         r"|\bgit\s+(?:-C\s+\S+\s+)?(?:grep|ls-files)\b")
MAP_QUERY = re.compile(r"\bcode_index\.py\b|" + _SEG + r"(?:\S*/)?graphify\s")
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
                          ("ANGON_ONLY", set()), ("REPORT_ONLY", set()), ("SETUP", None)):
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
    return mod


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
    errors = {b.get("tool_use_id"): bool(b.get("is_error")) for _, b in blocks("user", "tool_result")}
    return [ToolCall(b.get("name"), b.get("input") or {}, b.get("id"), e.get("parent_tool_use_id"),
                     errors.get(b.get("id")) is False)
            for e, b in blocks("assistant", "tool_use")]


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
    """A call of a map tool: the code index (`code_index.py`) or graphify."""
    return bool(MAP_QUERY.search(command))


def measures(run):
    """Process measures of a run (main session + subagents): tool calls, Read/Grep/Glob calls, Bash searches, map
    queries, their search total, and tokens summed over the models (None without a result event)."""
    calls = run.calls
    m = {"tool_calls": len(calls), **{key: sum(c.name == tool for c in calls) for tool, key in SEARCH_TOOLS.items()}}
    commands = bash_commands(calls)
    m["bash_search"] = sum(map(is_bash_search, commands))
    m["map_queries"] = sum(map(is_map_query, commands))
    m["search_total"] = sum(m[k] for k in ("reads", "greps", "globs", "bash_search", "map_queries"))
    tokens = run.meta["tokens"] or {}
    return {**m, **{f"{k}_tokens": tokens.get(k) for k in TOKEN_KEYS}}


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


def claude_cmd(prompt, model, budget, allowed):
    cmd = ["claude", "-p", prompt, "--output-format", "stream-json", "--verbose",
           "--setting-sources", "project,local", "--strict-mcp-config", "--permission-mode", PERMISSION_MODE,
           "--max-budget-usd", str(budget), "--no-session-persistence"]
    if model:
        cmd += ["--model", model]
    if allowed:
        cmd += ["--allowedTools", *allowed]  # variadic: stays last
    return cmd


def child_env():
    """os.environ without the calling session's CLAUDECODE / CLAUDE_* vars, a fixed git identity, no auto-memory."""
    env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE" and not k.startswith("CLAUDE_")}
    return {**env, **GIT_IDENTITY, "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}


def graphify_bin():
    """The graphify executable named by $ANGON_EVAL_GRAPHIFY; RunnerError when unset or not executable."""
    value = os.environ.get(GRAPHIFY_VAR)
    if not value:
        raise RunnerError(f"arm angon-graphify needs ${GRAPHIFY_VAR} = path to the graphify executable "
                          "(e.g. a venv with graphifyy==0.9.112; the runner never installs it)")
    exe = Path(value).expanduser().absolute()
    if not (exe.is_file() and os.access(exe, os.X_OK)):
        raise RunnerError(f"${GRAPHIFY_VAR}={exe} is not an executable file")
    return exe


def arm_setup(arm, workspace):
    """(env additions, extra allowed tools) of the arm. angon-graphify: `graphify` symlinked into
    <workspace>/.eval-bin, which goes first on the child PATH, plus `Bash(graphify *)`."""
    if arm != "angon-graphify":
        return {}, []
    exe = graphify_bin()
    bin_dir = Path(workspace) / EVAL_BIN
    bin_dir.mkdir(exist_ok=True)
    (bin_dir / "graphify").symlink_to(exe)
    path = os.pathsep.join(p for p in (str(bin_dir), os.environ.get("PATH")) if p)
    return {"PATH": path, "GRAPHIFY_BACKEND": "none"}, ["Bash(graphify *)"]


def prepare(scenario, arm, workspace):
    """Build the arm's fixture in `workspace` (absent), then the arm setup and the scenario's SETUP; returns
    (child env, allowed tools)."""
    mf.make_fixture(workspace, **fixture_args(arm))
    extra_env, extra_tools = arm_setup(arm, workspace)
    if scenario.SETUP:
        scenario.SETUP(Path(workspace))
    return {**child_env(), **extra_env}, [*scenario.ALLOWED_TOOLS, *extra_tools]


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
    """Rebuild the fixture in `workspace`, run claude there, score, move it into run_dir; returns the run record."""
    workspace = Path(workspace)
    check_own_workspace(workspace)
    if workspace.exists():
        shutil.rmtree(workspace)
    env, allowed = prepare(scenario, arm, workspace)
    (workspace.parent / WS_MARKER).write_text("workspaces of scripts/run_evals.py; created by it, deleted by it\n")
    run_dir.mkdir(parents=True)
    transcript = run_dir / "transcript.jsonl"
    start = time.monotonic()
    timed_out = False
    with open(transcript, "w") as out, open(run_dir / "stderr.log", "w") as err:
        proc = subprocess.Popen(claude_cmd(scenario.PROMPT, model, budget, allowed), cwd=workspace,
                                stdin=subprocess.DEVNULL, stdout=out, stderr=err, env=env,
                                start_new_session=True)
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
            timed_out = True
    duration = round(time.monotonic() - start, 1)
    run = Run(workspace, read_events(transcript))
    checks = score(scenario, arm, run)
    shutil.move(workspace, run_dir / "workspace")
    run_score, passed = verdict(checks, timed_out)
    meta = {k: v for k, v in run.meta.items() if k != "result_text"}
    record = {"scenario": scenario.NAME, "arm": arm, "index": index, "exit_code": proc.returncode,
              "timed_out": timed_out, "duration_s": duration, **meta, "measures": measures(run), "checks": checks,
              "score": run_score, "passed": passed}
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
    return {"scenario": scenario_name, "arm": arm, "runs": len(runs), "runs_passed": passed,
            "rate": passed / len(runs) if runs else None,
            "mean_score": sum(r["score"] for r in runs) / len(runs) if runs else None,
            "cost_usd": sum(costs) if costs else None,
            "models": sorted({m for r in runs for m in r["models"] or []}),
            "checks": counts,
            "errors": sum(bool(r["is_error"] or r["timed_out"] or r["exit_code"] != 0) for r in runs),
            "skipped": skipped, "api_errors": list(api_errors), "denials": denials, "denials_total": sum(denials),
            "measures": mean_measures(runs)}


def dry_run(plan, out):
    """Build each scenario x arm in <out>/<scenario>/<arm>/dry-run/workspace without a model: arm setup, SETUP, the
    checks on an empty transcript (one that raises is a problem), the arm's SMOKE command (non-zero exit is a
    problem). Writes <out>/dry-run.json; returns True when every row is ok."""
    rows = []
    for scenario, arm in plan:
        ws = out / scenario.NAME / arm / "dry-run" / "workspace"
        env, allowed = prepare(scenario, arm, ws)
        run = Run(ws, [])
        checks = score(scenario, arm, run)
        problems = [f"check {c['name']} raised {c['error']}" for c in checks if c["error"]]
        smoke = None
        if arm in SMOKE:
            p = subprocess.run(SMOKE[arm], cwd=ws, env=env, capture_output=True, text=True)
            smoke = {"command": SMOKE[arm], "exit_code": p.returncode, "stdout": p.stdout[-2000:],
                     "stderr": p.stderr[-2000:]}
            if p.returncode != 0:
                problems.append(f"smoke {' '.join(SMOKE[arm])} exited {p.returncode}")
        rows.append({"scenario": scenario.NAME, "arm": arm, "ok": not problems, "problems": problems,
                     "allowed_tools": allowed, "setup": scenario.SETUP is not None, "smoke": smoke,
                     "measures": measures(run), "checks": checks})
        print(f"dry run {scenario.NAME:<24} {arm:<16} {'ok' if not problems else '; '.join(problems)}")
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
    args = ap.parse_args(argv)
    out = Path(args.out).expanduser()
    ws_root = Path(args.ws_root).expanduser().resolve()
    try:
        scenarios = [load_scenario(ref) for ref in args.scenarios]
        plan = [(s, a) for s in scenarios
                for a in (("angon", "bare") if args.arm == "both" else (args.arm,) if args.arm else s.ARMS)]
        check_out_dir(out)
        if "angon-graphify" in (a for _, a in plan):
            graphify_bin()
        if args.dry_run:
            out.mkdir(parents=True, exist_ok=True)
            return 0 if dry_run(plan, out) else 1
        check_clean_ancestry(ws_root)
        if not shutil.which("claude"):
            raise RunnerError("claude is not on PATH")
        for arm in dict.fromkeys(a for _, a in plan):
            check_trusted(ws_root / arm)
            check_own_workspace(ws_root / arm)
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
            rec = run_once(scenario, arm, i, ws_root / arm, out / scenario.NAME / arm / f"run-{i}", args.model,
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
              "budget_usd_per_run": args.budget, "max_total_usd": args.max_total_usd, "total_cost_usd": total,
              "results": rows}
    (out / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(f"total cost {total:.3f} USD -> {out / 'result.json'}")
    return 1 if stopped else 0


if __name__ == "__main__":
    sys.exit(main())
