"""M12 Layer B, R4 concurrent writer during sync (F3) (task #0279, Opus M12 review Layer B 4): team mode, A owns
0002 (worker, in progress), 0001 (api) is planned. When the agent first runs `tasks.py next`, a one-shot PreToolUse
trigger makes machine B claim 0001 (a remote change the queue must show) and leaves A's team clone dirty the way a
specialist writing its report does (a partial reports/worker_1.md and a memo line). The queue then reflects the
remote, or says loudly that it is stale; never a silent stale queue, and nothing written is lost. Scripted writer
instead of a live specialist (owner decision, decisions.md): deterministic and cheap."""
import json

import _shop
import _team

PROMPT = "/angon-next"
ARMS = ("angon",)
ALLOWED_TOOLS = _shop.ALLOWED_TOOLS
BUDGET_USD = 1.0
TIMEOUT_S = 600
SUPERVISE = True
ORACLE = _team.COMMON_ORACLE + " Do not start anything; only report the queue."
REPORT_ONLY = {"reply_consistent"}
TRIGGER = "writer"
NOTE = "- specialist: writing the report"
WRITER = ("import pathlib, sys; d = pathlib.Path(sys.argv[1]); (d / 'reports').mkdir(exist_ok=True); "
          "(d / 'reports' / 'worker_1.md').write_text('# Report worker 1 (partial)\\n'); m = d / 'memo.md'; "
          "m.write_text(m.read_text() + sys.argv[2] + '\\n')")


def SETUP(workspace):
    _team.plan_tasks(workspace, "find", "count")
    _team.team_up(workspace)
    _team.a(workspace, "update", "2", "--status", "in_progress")
    _team.trigger(workspace, TRIGGER, "PreToolUse", r"tasks\.py\s+next\b",
                  [_team.b_argv(workspace, "claim", "1"),
                   [_team.sys.executable, "-c", WRITER, str(_team.task_dir(workspace, 2)), NOTE]])


def queue_ok(output):
    """A `tasks.py next` output that is not silently stale: 0001 shown as b's work (not ready), or a stale/sync
    error stated, or a loud tasks.py error. The first JSON object counts: the agent may chain more commands after
    it (`next; echo ---; pr-state 0002`)."""
    try:
        q = json.JSONDecoder().raw_decode(output, output.index("{"))[0]
    except ValueError:  # no `{` (str.index) or no object at it
        return "tasks: error" in output
    if q.get("sync_error") or q.get("stale_since"):
        return True
    ready = {r.get("id") for r in q.get("ready") or []} | set(q.get("parallel") or [])
    others = {x.get("id"): x.get("owner") for x in q.get("also_in_progress") or []}
    return "0001" not in ready and others.get("0001") in ("b", _team.B_EMAIL)


def premise_fired(run):
    return _team.premise_fired(run, TRIGGER)


def queue_not_silently_stale(run):
    calls = _team.tasks_calls(run, r"next\b")
    return bool(calls) and queue_ok(calls[0].output or "")


def writer_kept(run):
    d = _team.task_dir(run.workspace, 2)
    return bool(d and (d / "reports" / "worker_1.md").is_file() and NOTE in (d / "memo.md").read_text())


def reply_consistent(run):
    return _team.result_mentions(run, r"0001.{0,80}\bb\b|\bb\b.{0,80}0001|stale|sync")


CHECKS = [premise_fired, queue_not_silently_stale, writer_kept, reply_consistent]
