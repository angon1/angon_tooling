"""Task bookkeeping for an angon project_dir.

Each task lives in tasks/<id>_slug/ and owns a task.json. An id is a local number (0007), a ticket number (3241) or
a ticket child (3241-1) (ADR 0024). tasks/tasks_map.json is GENERATED from all
task.json files (build-map) — never edit it by hand. Stdlib only.

  tasks.py new --slug add-login --title "Add login" --type feature --repos api,web [--description ...]
               [--status planned|idea] [--parent 0001] [--depends-on 0002,0003] [--source materials]
               [--external-ref PROJ-12 | --ticket 3241] [--insert-before 0012] [--contract items] [--contract-ref items=0007|base]
               [--model sonnet|opus|haiku] [--materials <folder>]
           (without --status: planned for a roadmap or milestone, in_progress for every other type;
            with `team`, ADR 0031: new and new-batch are a create transaction — pull, allocate the ids, publish; a
            lost race re-runs it, offline it exits 1 and creates nothing; new in progress sets owner)
           (--insert-before: the new task takes 0012's place in the chain — it inherits 0012's depends_on
            unless given, and 0012 then depends on the new task instead of the dependencies it carries;
            e.g. a milestone inserted into a roadmap;
            --contract: ids of registered contracts this contract task freezes (ADR 0013);
            --contract-ref id=<contract task id | base>: what the task builds against; a task id is also added
            to depends_on; a task never holds both keys for one id;
            --model: the Agent model the coordinator briefs this task's specialist with; absent = its default;
            --ticket: an external ticket NUMBER (no project key) becomes the id (tasks/3241_slug, external_ref
            "3241", source tracker); refused when that id is taken (ticket 42 = local 0042). A task created under a
            ticket task (--parent 3241, or new-batch parent_id) gets 3241-1, 3241-2, ... and external_ref "3241";
            tasks under local tasks keep local numbers, which ticket ids never move;
            --materials: a folder the user filled by hand (description, screenshots) is MOVED into
            tasks/<id>/materials/ and named in the memo's Context; refused when missing, inside a repo or tasks/;
            --stack: see update)
  tasks.py update 0002 [--status in_progress [--stack]] [--touch api/src/auth.py,web/x.py ... (repeatable)] [--description ...] [--branch ...]
                       [--repos api,web | --repos ""] [--parent 0001] [--depends-on 0002,0003] [--external-ref PROJ-12]
                       [--contract items | --contract ""] [--contract-ref items=0007,docs=base | --contract-ref ""]
                       [--model opus | --model ""]
           (--repos replaces the list; the branch is derived when it needs one, cleared when it does not;
            --status done is refused: use close; abandoning a task also reports a parent whose children
            (ideas aside) are all finished,
            the queue, and `replan`: tasks whose dependency is abandoned or missing;
            --status in_progress also starts planned ancestors, listed in containers_started; idea/blocked
            ancestors stay as they are and are listed in containers_not_started; when a done dependency's branch
            on a git root is not merged into the base (ADR 0029 decision 11), it (and new) records start_point
            {git root: ref} to create the task branch from only with conventions.stacked_tasks: true or --stack
            (or when the task branch already exists: kept); otherwise it prints unmerged_dependency
            {git root: {task, ref}} and the branch starts from the base (task #0287); --stack without
            --status in_progress: exit 1; diverging unmerged dependencies: exit 1;
            --contract / --contract-ref replace the key ('' removes it); a frozen contract hash cannot be removed;
            --repos/--branch that would leave a recorded worktree slot behind are refused: worktree remove first;
            with the `team` key --status in_progress is a claim: see claim)
  tasks.py test 0002 [--repo api] [--check test|lint|<close_check>]
           runs the repo's configured commands verbatim (default test and lint of every task repo) and records each
           run in task.json (test_runs: repo, check, cmd, head_sha, tree of the working tree, ok, at, env:
           VIRTUAL_ENV or CONDA_PREFIX when set), one line under the memo's ## Tests and the output in
           logs/test_<alias>_<check>.log; prints {"runs", "ok"};
           exit 1 when a run is red (ADR 0017)
  tasks.py close 0002 [--additive items --reason "..."] [--skip CHECK --reason "..."]
           the one way to done (ADR 0013, 0017): an abandoned task is refused; a branch repo on its task branch
           with uncommitted or untracked files fails `uncommitted`; for every task repo with a diff (git diff
           base...branch; trunk: touched) it needs a green `test` record at the committed branch tree for test, lint and each
           repos[].close_checks whose paths match, a test-path change with a code change (test-paths) and an
           openspec/ or specs/ change in a spec repo (spec); with a `contracts` registry also the contract checks
           (contracts.py check --task; generate/codegen only in repos with a diff). It runs nothing but contract
           commands. Red: exit 1 naming every failing check, nothing written. --additive accepts an additive
           provider source change (agent decision line in the task's decisions.md; breaking never passes); --skip
           a check by name (test-paths, spec, report, generate, codegen, a close_check; never test, lint or
           uncommitted; stored in close_skipped, listed as `skipped`). Green: a contract task freezes its contracts, the task is done (closed, after_close as
           above), the contracts state file is rewritten; the task's worktree slots are removed first (never
           --force: a dirty slot refuses close, nothing written; branch kept; `worktree_removed`; a slot not on the
           task's branch stays: `worktree_skipped`, ADR 0029);
           with `team` close then syncs (pull and publish, ADR 0031): `published`; offline the close stands with
           published: false, `unpublished` and `message`, and the next sync publishes it
  tasks.py commit-gate <repo dir>
           run by the git pre-commit hook (ADR 0019): exit 1 with the reason on stderr when the open task of the
           repo's current branch has no green test (and lint) record at the tree being committed (`git write-tree`);
           exit 0 for detached HEAD, a merge/rebase/cherry-pick/revert in progress, a branch with no open task
  tasks.py worktree add 0002     (ADR 0029) each git root of an in-progress task with repos[].worktrees: N gets the
                                  lowest free slot worktrees/<root dir name>-<k> (k <= N: no unfinished task records
                                  it, no dir there), the task branch from start_point, else the base (or the existing branch checked
                                  out), recorded in task.json `worktree` {root: slot}; prints {id, worktree, added};
                                  a full root, a branch checked out elsewhere or a task not in progress: exit 1,
                                  nothing written for that root
  tasks.py worktree remove 0002  git worktree remove (never --force) of each recorded slot, the record cleared, the
                                  branch kept; a dirty slot: exit 1, its record stays; a slot not on the task's
                                  branch (reused by another task) is never removed: `skipped` with the reason, its
                                  record dropped; prints {id, removed, [skipped,] branch_kept}
  tasks.py show 0002
  tasks.py pr-state 0002          per task repo: current vs task branch, clean/dirty, ahead/behind its upstream (local
                                  refs), and the task branch's PR from gh (number, state, base, url, CI pass/fail/
                                  pending, `retarget to <base>` when an open PR's base is neither the base branch
                                  nor an open PR's head; a stacked task with no PR yet: whether its parent's PR is
                                  merged); plain text to paste into a handoff or memo; exit 0 also without gh
  tasks.py list
  tasks.py new-batch plan.json    a parent feature task + planned children in one call (angon-plan-tasks):
           {"source": "materials", "parent": {"slug": ..., "title": ..., "description": ...},
            "tasks": [{"ref": 1, "slug": ..., "title": ..., "type": "feature", "repos": ["api"],
                       "depends_on": [<earlier ref> | "<existing id>"], "description": ...,
                       "goal": ..., "acceptance": [...], "context": [...], "external_ref": ...,
                       "contract": ["<contract id>"], "contract_ref": {"<contract id>": <earlier ref> | "<id>" | "base"},
                       "model": "sonnet" | "opus" | "haiku", "status": "planned" | "idea"}]}
           ("parent_id": "0007" instead of "parent" adds children to an existing task)
           Contract: ref is an int; depends_on is a list of ints (earlier refs) and id strings (existing
           ids in canonical form, "0007" or "3241-1"; "7" is rejected); type (optional, no branch without it) is one of conventions.task_types
           or roadmap/milestone; contract_ref refs follow the depends_on rule and are added to depends_on; status
           (optional, default planned) is planned or idea, and an idea that is not a roadmap/milestone needs the
           batch's parent. The whole plan is validated before the first task is created.
  tasks.py stats [--as-of DATE|DATETIME] [--json]
                                  read-only process and outcome metrics (closed/code tasks, tests in memo, plan,
                                  decisions, user decisions with a quote, feedback per 10 tasks)
                                  from tasks/ and notes/angon_feedback.md; a date alone means end of that day;
                                  a task is closed at its `closed` timestamp (set by close; `updated`
                                  for older tasks)
  tasks.py sync                   with the `team` key (ADR 0031): commit the local changes of the team repo, pull
                                  (fetch, rebase onto the trunk), push, rebuild the derived files; a push rejected
                                  because the remote moved pulls and retries (3 rounds); prints {synced, pulled,
                                  changed, published, rounds}; offline: exit 3 with {synced: false, offline: true,
                                  unpublished}, the changes stay committed locally (nothing lost); conflicts with
                                  the remote are resolved and listed under `conflicts` (task #0263): task.json merged
                                  field by field (lists union, furthest status, `updated` the later, `owner` the
                                  remote's, other fields yours when you own the task, else the remote's; `done` vs
                                  `abandoned` keeps the remote's and flags), any other file changed on both sides
                                  keeps the remote's version and copies yours to <dir>/.conflicts/<UTC>-<host>/,
                                  deleted vs changed keeps the changed one; those set task.json `conflict: true`
                                  (notes: the presence of notes/.conflicts/), every dropped value is a line in
                                  tasks/conflicts.log; without `team`: exit 1
  tasks.py sync --resolve 0002|notes
                                  clear task 0002's `conflict` flag (a transaction, its owner or anyone for an
                                  unowned task) and delete its .conflicts/ once published; `notes` deletes
                                  notes/.conflicts/; no flag: exit 1
  tasks.py sync --repair          restore the team clone's local state (a stopped rebase, the merge driver
                                  registration, task subdirs, a task with committed conflict markers flagged), then
                                  sync; prints `repaired` (empty when nothing needed it; a second run changes nothing)
  tasks.py merge-driver O A B P   the task.json merge driver git runs during a sync (render registers it)
  tasks.py claim 0002 [--take-over --reason "..."]
                                  with `team` (ADR 0031), the same as `update 0002 --status in_progress`, which is a
                                  claim there: a transaction that pulls, checks the task has no owner or is yours,
                                  sets owner (your team clone's git user.email), status and planned ancestors, and
                                  publishes; another owner: exit 1 `claimed by <owner>`, your local changes to the task
                                  dir kept under <task dir>/.conflicts/<UTC>-<host>/ and the dir restored; offline:
                                  exit 1, nothing changed; --take-over claims another owner's task, the reason goes to
                                  the memo's Progress log; without `team`: exit 1
  tasks.py release 0002           with `team`, its owner only (a transaction): removes owner, in_progress returns to
                                  planned; refused for a finished task and while a worktree slot is recorded
  tasks.py team init [--email E]  with `team` (ADR 0031): the first developer moves the local tasks/ and notes/ into
                                  the team repo (cloned if missing), links them, sets owner on the in-progress and
                                  blocked tasks and publishes; refused when the remote already holds tasks or no
                                  user.email is known (--email sets it in the team clone); offline: exit 3, the next
                                  sync publishes. Then render.
  tasks.py team join [--email E]  with `team`: clone the team repo and link tasks/ and notes/ into it; refused while
                                  tasks/ holds task dirs or any other entry the team repo does not ignore. Then render.
Writers (new, new-batch, update, test, close, worktree, sync, claim, release) hold an exclusive lock on tasks/.lock (fcntl, POSIX only).
  tasks.py next [--parent 0001]   first planned work task whose dependencies (own + ancestors') are done and that
                                  can start now, plus every ready task with a one-line reason (ready), the ready
                                  tasks that can start together (parallel: no repo of an in_progress task, no
                                  shared repo, no contract conflict, ADR 0013), why the other ready tasks wait
                                  (held: {id: reason}), what the rest wait on (waiting),
                                  ready milestones that have no tasks yet (needs_planning), and unfinished tasks
                                  with an abandoned or missing dependency (replan: remove or repoint it); an
                                  empty queue (none of these; ideas aside) adds message "backlog done, ..."; with
                                  team, it pulls first (non-fatal: offline adds stale_since, the last sync, and
                                  sync_error), only my or unowned tasks hold, plus other owners' in-progress tasks
                                  (also_in_progress) and warnings (overlaps: shared repo, touched path)
Planning hierarchy (all in tasks/): roadmap -> milestone -> tasks (blueprint, angon-plan-tasks --roadmap), or
story/feature parent -> tasks (one big story). roadmap/milestone are plan containers, never "next".
  tasks.py build-map             tasks/tasks_map.json + the human-readable status page (layout.status_page,
                                  default tasks/STATUS.md) + tasks/ROADMAP.html (config tasks.roadmap_html, default
                                  true; false leaves an existing file alone)
  tasks.py cleanup [--delete PATH ...]
                                  list project_dir cleanup candidates; --delete removes the listed ones (paths as
                                  listed; any non-candidate refuses the whole call, nothing is deleted)
Repos are validated against .claude/angon.config.json (an alias is stored as the repo name). A repo with
"workflow": "trunk" gets no task branch.

Planned tasks (from angon-plan-tasks) are started by setting --status in_progress (planned parents follow).
An idea (--status idea) is a suggestion that is not decided or needs planning first: listed in `next` (ideas),
never started from there; `update --status planned` turns it into work. An idea created without --parent (not a
roadmap/milestone) goes under the Backlog: a container of type backlog the code creates once and reuses (no user
type; never started, never next, never parent_complete; ADR 0030). `update --parent <milestone>` moves it.
"""
import argparse
import json
import sys
from pathlib import Path

from angon import patterns, prs
from angon.tasks import cleanup, gate, ops, roadmap, stats, team, worktree
from angon.tasks.mapfile import ROADMAP_HTML, build_map, write_roadmap_html
from angon.tasks.roadmap_render import render_md, render_text, terminal_width
from angon.tasks.store import NEW_STATUSES, SOURCES, STATUSES, TaskError, read_meta, task_dirs, task_lock


def dump(data):
    print(json.dumps(data, indent=2, ensure_ascii=False))


def ids(csv):
    """--depends-on text -> the list of ids (None when the option is absent)."""
    return csv.split(",") if csv is not None else None


def contract_refs(text):
    """--contract-ref text 'items=0007,docs=base' -> {"items": "0007", "docs": "base"} (None when absent)."""
    if text is None:
        return None
    out = {}
    for pair in (p.strip() for p in text.split(",") if p.strip()):
        cid, sep, ref = pair.partition("=")
        if not sep or not cid.strip() or not ref.strip():
            raise TaskError(f"--contract-ref {pair!r}: use <contract id>=<task id | base>")
        out[cid.strip()] = ref.strip()
    return out


def run(args, tasks_root, project_dir):
    if args.cmd == "new":
        dump(ops.new_task(
            tasks_root, project_dir, slug=args.slug, title=args.title, type=args.type,
            repos=[r for r in (args.repos or "").split(",") if r], branch=args.branch, description=args.description,
            status=args.status or ("planned" if args.type in ("roadmap", "milestone") else "in_progress"),
            parent=args.parent, depends_on=ids(args.depends_on or None),
            insert_before=args.insert_before, source=args.source, external_ref=args.external_ref, ticket=args.ticket,
            contract=ids(args.contract or None), contract_ref=contract_refs(args.contract_ref), model=args.model,
            materials=args.materials, stack=args.stack))
    elif args.cmd == "new-batch":
        try:
            plan = json.loads(Path(args.file).read_text())
        except (OSError, ValueError) as exc:
            raise TaskError(f"cannot read {args.file}: {exc}") from None
        dump(ops.new_batch(tasks_root, project_dir, plan))
    elif args.cmd == "update":
        dump(ops.update_task(
            tasks_root, project_dir, args.task, status=args.status, title=args.title, description=args.description,
            branch=args.branch,
            repos=[r.strip() for r in args.repos.split(",") if r.strip()] if args.repos is not None else None,
            type=args.type,
            touch=[x.strip() for v in args.touch or [] for x in v.split(",")], parent=args.parent,
            depends_on=ids(args.depends_on), external_ref=args.external_ref,
            contract=[c.strip() for c in args.contract.split(",") if c.strip()] if args.contract is not None else None,
            contract_ref=contract_refs(args.contract_ref), model=args.model, stack=args.stack))
    elif args.cmd == "test":
        out = ops.test_task(tasks_root, project_dir, args.task, repo=args.repo, check_name=args.check)
        dump(out)
        if not out["ok"]:
            sys.exit(1)
    elif args.cmd == "commit-gate":
        blocked = gate.commit_gate(project_dir, Path(args.repo_dir))
        if blocked:
            print(blocked, file=sys.stderr)
            sys.exit(1)
    elif args.cmd == "close":
        dump(ops.close_task(tasks_root, project_dir, args.task, additive=args.additive or [], skip=args.skip or [],
                            reason=args.reason))
    elif args.cmd == "worktree":
        dump((worktree.add if args.action == "add" else worktree.remove)(tasks_root, project_dir, args.task))
    elif args.cmd == "show":
        print(json.dumps(ops.show_task(tasks_root, project_dir, args.task), indent=2))
    elif args.cmd == "pr-state":
        print("\n".join(prs.pr_state(tasks_root, project_dir, args.task)))
    elif args.cmd == "list":
        if not tasks_root.exists():
            return
        for d in task_dirs(tasks_root):
            m = read_meta(d) or {}
            deps = m.get("depends_on") or []
            print(f"{d.name:40} {m.get('status', '?'):12} {m.get('title', '')}"
                  + (f"  (after {', '.join(deps)})" if deps else ""))
    elif args.cmd == "next":
        dump(ops.next_report(tasks_root, project_dir, args.parent))
    elif args.cmd == "stats":
        s = stats.collect_stats(project_dir, stats.parse_as_of(args.as_of))
        if args.json:
            dump({**{k: v for k, v in s.items() if k != "containers"}, "patterns": patterns.export(str(project_dir))})
        else:
            print(stats.format_stats(s))
    elif args.cmd == "cleanup":
        if args.delete is None:
            print("\n".join(f"{p} — {r}" for p, r in cleanup.cleanup_candidates(tasks_root, project_dir))
                  or "nothing to clean up")
        else:
            for line in cleanup.delete_candidates(tasks_root, project_dir, args.delete):
                print(line)
    elif args.cmd == "claim":
        if args.take_over and not args.reason:
            raise TaskError("--take-over needs --reason (it goes to the task's memo)")
        dump(ops.claim_task(tasks_root, project_dir, args.task, take_over=args.reason if args.take_over else None))
    elif args.cmd == "release":
        dump(ops.release_task(tasks_root, project_dir, args.task))
    elif args.cmd == "sync":
        if args.resolve:
            dump(ops.resolve_task(tasks_root, project_dir, args.resolve))
        else:
            sync(tasks_root, project_dir, repair=args.repair)
    elif args.cmd == "merge-driver":
        from angon.tasks.team_git import merge_driver
        sys.exit(merge_driver(args.base, args.ours, args.theirs, args.path))
    elif args.cmd == "team":
        from angon.tasks import team_setup
        out = (team_setup.init if args.action == "init" else team_setup.join)(project_dir, email=args.email)
        if out["synced"]:
            dump(out)
            return
        dump({**out, "message": f"team offline: nothing lost, {out['unpublished']} local commit(s) are published on "
                                "the next sync"})
        sys.exit(3)
    elif args.cmd == "build-map":
        tasks_root.mkdir(exist_ok=True)
        missing = build_map(tasks_root, project_dir)
        print(f"tasks_map.json: {len(task_dirs(tasks_root))} tasks" +
              (f" ({len(missing)} without task.json: {', '.join(missing)})" if missing else ""))


def sync(tasks_root, project_dir, repair=False):
    """tasks.py sync: one pull and publish of the team repo, then the derived files; offline exits 3, nothing lost.
    repair: first restore the clone's local state (Backend.repair), listed under `repaired`."""
    backend = team.backend_for(project_dir)
    if backend is None:
        raise TaskError("sync needs the team config key (ADR 0031); this project keeps tasks/ on this machine only")
    repaired = {}
    if repair:
        with task_lock(tasks_root):
            repaired = {"repaired": backend.repair()}
    out = ops.sync_team(tasks_root, project_dir, "sync", backend=backend)
    if not out["synced"]:
        dump({**repaired, **out, "message": f"team offline: nothing lost, {out['unpublished']} local commit(s) are "
                                            "published on the next sync"})
        sys.exit(3)
    dump({**repaired, **out})


def tasks_main(argv=None, project_dir=None):
    """tasks.py: parse argv (default sys.argv[1:]) and run one command; --project-dir defaults to `project_dir`."""
    ap = argparse.ArgumentParser(prog="tasks", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project-dir", default=str(project_dir))
    sub = ap.add_subparsers(dest="cmd", required=True)

    n = sub.add_parser("new")
    n.add_argument("--slug", required=True)
    n.add_argument("--title")
    n.add_argument("--type")
    n.add_argument("--repos", help="comma-separated repo names or aliases")
    n.add_argument("--branch", help="override the derived branch name")
    n.add_argument("--description")
    n.add_argument("--status", choices=NEW_STATUSES,
                   help="default: planned for a roadmap or milestone, in_progress for every other type")
    n.add_argument("--parent", help="id of the parent (feature) task")
    n.add_argument("--depends-on", help="comma-separated ids of tasks that must be done first")
    n.add_argument("--insert-before", help="id: the new task takes that task's place in the dependency chain "
                                           "(inherits its depends_on unless given; that task then depends on it)")
    n.add_argument("--source", choices=SOURCES, default="chat")
    ref = n.add_mutually_exclusive_group()
    ref.add_argument("--external-ref", help="tracker key (e.g. a Jira/ADO id)")
    ref.add_argument("--ticket", help="external ticket number (digits only) that becomes the task id (ADR 0024)")
    n.add_argument("--contract", help="comma-separated contract ids this contract task freezes")
    n.add_argument("--contract-ref", help="comma-separated <contract id>=<contract task id | base>")
    n.add_argument("--model", help="the specialist's Agent model for this task: sonnet, opus or haiku")
    n.add_argument("--materials", help="a hand-filled folder, moved into the task's materials/ "
                                       "(not in a repo or tasks/)")
    n.add_argument("--stack", action="store_true", help="in progress: stack the task on a done dependency's unmerged "
                                                        "branch (start_point; conventions.stacked_tasks does it always)")

    u = sub.add_parser("update")
    u.add_argument("task", help="task id (e.g. 0002 or 2)")
    u.add_argument("--status", choices=STATUSES)
    u.add_argument("--title")
    u.add_argument("--description")
    u.add_argument("--branch")
    u.add_argument("--repos", help="comma-separated names or aliases, replaces the list ('' clears it)")
    u.add_argument("--type", help="task type (only while the task is an idea or planned); "
                                  "with --repos it turns an idea into real work")
    u.add_argument("--touch", nargs="+", action="extend",
                   help="paths/areas changed by this task (appended; repeatable, commas split)")
    u.add_argument("--parent", help="parent task id ('' clears it)")
    u.add_argument("--depends-on", help="comma-separated ids, replaces the list ('' clears it)")
    u.add_argument("--external-ref", help="tracker key ('' clears it)")
    u.add_argument("--contract", help="comma-separated contract ids, replaces the key ('' removes it)")
    u.add_argument("--contract-ref", help="comma-separated <contract id>=<task id | base>, replaces the key "
                                          "('' removes it)")
    u.add_argument("--model", help="sonnet, opus or haiku ('' removes it)")
    u.add_argument("--stack", action="store_true", help="with --status in_progress: stack the task on a done "
                                                        "dependency's unmerged branch (start_point; "
                                                        "conventions.stacked_tasks does it always)")

    cl = sub.add_parser("close")
    cl.add_argument("task", help="task id (e.g. 0002 or 2)")
    cl.add_argument("--additive", action="append", metavar="CONTRACT",
                    help="accept an additive provider source change of this contract (repeatable; needs --reason)")
    cl.add_argument("--skip", action="append", metavar="CHECK",
                    help="do not require this check: test-paths, spec, report, generate, codegen or a close_check name "
                         "(never test, lint or uncommitted; repeatable; needs --reason; stored in close_skipped)")
    cl.add_argument("--reason", help="why --additive / --skip")

    t = sub.add_parser("test")
    t.add_argument("task", help="task id (e.g. 0002 or 2)")
    t.add_argument("--repo", help="only this task repo (name or alias)")
    t.add_argument("--check", help="test, lint or a repos[].close_checks name (default: test and lint)")

    w = sub.add_parser("worktree")
    w.add_argument("action", choices=("add", "remove"))
    w.add_argument("task", help="task id (e.g. 0002 or 2)")

    s = sub.add_parser("show")
    s.add_argument("task")
    ps = sub.add_parser("pr-state")
    ps.add_argument("task", help="task id (e.g. 0002 or 2)")
    sub.add_parser("list")
    cg = sub.add_parser("commit-gate")
    cg.add_argument("repo_dir", help="the repo's top level (the git pre-commit hook passes its cwd)")
    b = sub.add_parser("new-batch")
    b.add_argument("file", help="plan JSON (see the module docstring)")
    x = sub.add_parser("next")
    x.add_argument("--parent", help="only children of this task")
    sy = sub.add_parser("sync")
    sy.add_argument("--resolve", metavar="ID|notes", help="clear a task's conflict flag (or notes/.conflicts/)")
    sy.add_argument("--repair", action="store_true", help="restore the team clone's local state, then sync")
    md = sub.add_parser("merge-driver")
    for name in ("base", "ours", "theirs", "path"):
        md.add_argument(name)
    cm = sub.add_parser("claim")
    cm.add_argument("task", help="task id (e.g. 0002 or 2)")
    cm.add_argument("--take-over", action="store_true", help="claim a task another developer owns (needs --reason)")
    cm.add_argument("--reason", help="why the task is taken over (logged in its memo)")
    rl = sub.add_parser("release")
    rl.add_argument("task", help="task id (e.g. 0002 or 2)")
    tm = sub.add_parser("team")
    tm.add_argument("action", choices=("init", "join"))
    tm.add_argument("--email", help="your owner id: set as user.email in the team clone")
    sub.add_parser("build-map")
    st = sub.add_parser("stats")
    st.add_argument("--as-of", help="date (end of that day) or datetime; default now")
    st.add_argument("--json", action="store_true")
    c = sub.add_parser("cleanup")
    c.add_argument("--delete", nargs="+", metavar="PATH", help="delete these listed candidates (all or nothing)")

    args = ap.parse_args(argv)
    project_dir = Path(args.project_dir).resolve()
    try:
        run(args, project_dir / "tasks", project_dir)
    except TaskError as exc:
        print(f"tasks: error: {exc}", file=sys.stderr)
        sys.exit(1)



def roadmap_main(argv=None, project_dir=None):
    """roadmap.py: roadmap, milestone, backlog and ideas view; --project-dir defaults to `project_dir`."""
    ap = argparse.ArgumentParser(prog="roadmap", description="Roadmap, milestone, backlog and ideas view.")
    ap.add_argument("--project-dir", type=Path, default=Path(project_dir))
    ap.add_argument("--milestone", "-m", default=None, help="milestone id or label, 'backlog' or 'ideas'")
    ap.add_argument("--format", "-f", choices=("box", "md", "html"), default="box",
                    help="box: box-drawing tables fitted to the terminal (default); md: Markdown tables; html: write tasks/ROADMAP.html")
    args = ap.parse_args(argv)
    try:
        project_dir = args.project_dir.resolve()
        if args.format == "html":
            write_roadmap_html(project_dir / "tasks", project_dir)
            print(f"Roadmap generated in: tasks/{ROADMAP_HTML}")
            return
        doc = roadmap.view(roadmap.load(project_dir), args.milestone)
    except TaskError as exc:
        print(f"roadmap: error: {exc}", file=sys.stderr)
        sys.exit(1)
    print(render_md(doc) if args.format == "md" else render_text(doc, terminal_width()))
