"""M12 mode matrix, Layer A (task #0270): every work mode end to end, solo and in a team of two machines, on real git
with the installed hooks, local bare origins and the tasks.py CLI (no claude, no gh).

Modes: M1 a monorepo (git root `mono`, parts api and web, `worktrees: 2`), M2 multirepo with one agent per repo (api,
web, no worktrees, contract `items` api -> web), M3 multirepo with worktrees (api `worktrees: 2`, web without).
A scenario fixture per mode runs the flow once and records what it saw; each check of the test plan
(tasks/0270_m12_mode_matrix_e2e/test_plan.md) is one test over that record, so the matrix reads off the test ids.
A check that does not apply to a mode is skipped as "n.a.". The PR step checks the branch on the local origin."""
import contextlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import Project, git_repo, run
from team_fixture import bare
from test_contracts_check import SPEC
from test_worktrees_e2e import commit, git, out, repo, report, tasks_json

COMPONENTS = ["core", "tasks", "git-guard", "permissions", "specialists", "session-status"]
CONTRACTS = {"items": {"type": "openapi", "provider": "api", "source": "openapi.json",
                       "consumers": [{"repo": "web", "copy": "api.json"}]}}
SYNCED = "Team: synced just now (0 unpublished)"

MODES = {
    "M1": SimpleNamespace(
        origins={"mono": {"apps/api/src/a.py": "a\n", "apps/api/tests/test_a.py": "",
                          "apps/web/src/w.py": "w\n", "apps/web/tests/test_w.py": ""}},
        repos=[repo("mono-api", "api", "mono/apps/api", worktrees=2),
               repo("mono-web", "web", "mono/apps/web", worktrees=2)],
        root={"api": "mono", "web": "mono"}, prefix={"api": "apps/api/", "web": "apps/web/"},
        worktrees={"api", "web"}, second="web", probe="web", kind="part", contracts=None,
        held="git root mono full (2 worktrees: 0001 picked, 0002 picked)"),
    "M2": SimpleNamespace(
        origins={"api": {"src/a.py": "a\n", "tests/test_a.py": "", "openapi.json": SPEC},
                 "web": {"src/w.py": "w\n", "tests/test_w.py": "", "api.json": SPEC}},
        repos=[repo("api", "api", "api"), repo("web", "web", "web")],
        root={"api": "api", "web": "web"}, prefix={"api": "", "web": ""},
        worktrees=set(), second="web", probe="web", kind="repo", contracts=CONTRACTS,
        held="shares repo api with 0001"),
    "M3": SimpleNamespace(
        origins={"api": {"src/a.py": "a\n", "tests/test_a.py": ""},
                 "web": {"src/w.py": "w\n", "tests/test_w.py": ""}},
        repos=[repo("api", "api", "api", worktrees=2), repo("web", "web", "web")],
        root={"api": "api", "web": "web"}, prefix={"api": "", "web": ""},
        worktrees={"api"}, second="api", probe="api", kind="repo", contracts=None,
        held="git root api full (2 worktrees: 0001 picked, 0002 picked)"),
}
FILE = {"api": ("src/a.py", "tests/test_a.py"), "web": ("src/w.py", "tests/test_w.py")}


# ---------------------------------------------------------------- helpers

def origins(root, mode):
    """{git root: bare origin} seeded with the mode's files."""
    out_ = {}
    for name, files in mode.origins.items():
        seed = git_repo(root / "seeds" / name, files)
        out_[name] = root / "origins" / f"{name}.git"
        run(["git", "clone", "-q", "--bare", str(seed), str(out_[name])])
    return out_


def machine(root, mode, remotes):
    """A project_dir with clones of every origin, rendered solo (no `team` key)."""
    root.mkdir(parents=True)
    p = Project(root)
    for name, origin in remotes.items():
        run(["git", "clone", "-q", str(origin), str(root / name)])
    configure(p, mode)
    p.angon("render")
    return p


def configure(p, mode, team=None):
    p.config(components=COMPONENTS, conventions={"base_branch": "main"}, repos=[dict(r) for r in mode.repos],
             **({"contracts": mode.contracts} if mode.contracts else {}),
             **({"team": {"backend": "git", "remote": str(team)}} if team else {}))


def plan(p, slug, alias, *extra):
    return tasks_json(p, "new", "--slug", slug, "--type", "feature", "--status", "planned", "--repos", alias,
                      *extra)["id"]


def begin(p, mode, tid, alias):
    """Start a task as the new-task skill does: claim it, then a worktree slot, or the branch in the repo itself
    (from its recorded start point). Returns (task.json, the dir the work happens in)."""
    p.tasks("update", tid, "--status", "in_progress")
    if alias in mode.worktrees:
        p.tasks("worktree", "add", tid)
    meta = tasks_json(p, "show", tid)
    if meta.get("worktree"):
        return meta, p.root / next(iter(meta["worktree"].values()))
    wd = p.root / mode.root[alias]
    git(wd, "checkout", "-qb", meta["branch"], (meta.get("start_point") or {}).get(mode.root[alias], "main"))
    return meta, wd


def deliver(p, mode, tid, alias, meta, wd, remotes):
    """Change, commit (blocked before `tasks.py test`), push to the origin, hand back a report."""
    for rel in FILE[alias]:
        (wd / mode.prefix[alias] / rel).write_text(f"{tid}\n")
    git(wd, "add", "-A")
    blocked = commit(wd, tid)
    p.tasks("test", tid)
    ok = commit(wd, tid)
    head = out(wd, "rev-parse", "HEAD")
    pushed = git(wd, "push", "-q", "-u", "origin", meta["branch"], check=False)
    origin = run(["git", "--git-dir", str(remotes[mode.root[alias]]), "rev-parse", "--verify", "-q",
                  f"refs/heads/{meta['branch']}"], check=False).stdout.strip()
    report(p, tid, alias)
    return SimpleNamespace(blocked=blocked, ok=ok, head=head, pushed=pushed, origin=origin, branch=meta["branch"],
                           wd=wd, base=out(p.root / mode.root[alias], "branch", "--show-current"))


def status(p, tid):
    return tasks_json(p, "show", tid)["status"]


def team_line(p):
    text = p.hook("session_status.py", {"source": "startup"}).stdout
    return next((line for line in text.splitlines() if line.startswith("Team:")), text)


@contextlib.contextmanager
def offline(remote):
    away = remote.with_name(remote.name + ".away")
    remote.rename(away)
    try:
        yield
    finally:
        away.rename(remote)


def applies(o, *modes):
    if o.mode not in modes:
        pytest.skip("n.a.")


# ---------------------------------------------------------------- solo scenario

@pytest.fixture(scope="module", params=list(MODES))
def solo(request, tmp_path_factory):
    """0001 api, 0002 on the mode's second repo/part, 0003 api after 0001, 0004 api; 0001 and 0002 run, close,
    then 0003 starts."""
    mode, o = MODES[request.param], SimpleNamespace(mode=request.param)
    root = tmp_path_factory.mktemp(f"solo_{request.param}")
    remotes = origins(root, mode)
    p = machine(root / "S", mode, remotes)
    o.ids = [plan(p, "a", "api"), plan(p, "b", mode.second), plan(p, "c", "api", "--depends-on", "0001"),
             plan(p, "d", "api")]
    o.next0 = tasks_json(p, "next")
    o.work = {}
    for tid, alias in (("0001", "api"), ("0002", mode.second)):
        meta, wd = begin(p, mode, tid, alias)
        o.work[tid] = SimpleNamespace(meta=meta, wd=wd, alias=alias, on=out(wd, "branch", "--show-current"))
    for tid, w in o.work.items():
        w.done = deliver(p, mode, tid, w.alias, w.meta, w.wd, remotes)
    o.closed = {tid: tasks_json(p, "close", tid) for tid in o.work}
    o.slot_left = {tid: w.wd.exists() for tid, w in o.work.items()}
    o.branch_kept = {tid: git(p.root / mode.root[w.alias], "rev-parse", "--verify", "-q",
                              f"refs/heads/{w.meta['branch']}", check=False).returncode == 0
                     for tid, w in o.work.items()}
    o.next1 = tasks_json(p, "next")
    o.child, wd = begin(p, mode, "0003", "api")
    o.child_ancestor = git(wd, "merge-base", "--is-ancestor", o.work["0001"].done.head, "HEAD",
                           check=False).returncode == 0
    o.p, o.m = p, mode
    return o


def test_solo_1_plan(solo):
    assert solo.ids == ["0001", "0002", "0003", "0004"]
    assert [r["id"] for r in solo.next0["ready"]] == ["0001", "0002", "0004"]
    assert solo.next0["waiting"] == {"0003": ["0001"]}


def test_solo_2_next_parallel_set(solo):
    assert solo.next0["parallel"] == ["0001", "0002"]
    assert solo.next0["held"] == {"0004": solo.m.held}


def test_solo_3_start_slot_or_branch(solo):
    for tid, w in solo.work.items():
        assert w.on == w.meta["branch"], tid
        root = solo.m.root[w.alias]
        if w.alias in solo.m.worktrees:
            assert w.wd.parent.name == "worktrees" and w.wd.name.startswith(f"{root}-"), w.wd
            assert w.done.base == "main", tid  # the base checkout never moves
        else:
            assert "worktree" not in w.meta and w.wd == solo.p.root / root
    slots = sorted(w.wd.name for w in solo.work.values() if w.alias in solo.m.worktrees)
    assert slots == {"M1": ["mono-1", "mono-2"], "M2": [], "M3": ["api-1", "api-2"]}[solo.mode]


def test_solo_3_commit_gate(solo):
    for tid, w in solo.work.items():
        assert w.done.blocked.returncode != 0 and "angon pre-commit: blocked" in w.done.blocked.stderr, tid
        assert w.done.ok.returncode == 0, (tid, w.done.ok.stderr)


def test_solo_3_pr_step_branch_on_origin(solo):
    for tid, w in solo.work.items():
        assert w.done.pushed.returncode == 0, (tid, w.done.pushed.stderr)
        assert w.done.origin == w.done.head, tid


def test_solo_4_close(solo):
    for tid, w in solo.work.items():
        closed = solo.closed[tid]
        assert closed["status"] == "done", tid
        if w.alias in solo.m.worktrees:
            assert closed["worktree_removed"] == [{"root": solo.m.root[w.alias],
                                                   "slot": f"worktrees/{w.wd.name}"}], tid
            assert not solo.slot_left[tid], tid
        else:
            assert not closed.get("worktree_removed"), tid
        assert solo.branch_kept[tid], tid


def test_solo_4_dependent_stacks_on_unmerged_branch(solo):
    assert "0003" in solo.next1["parallel"]
    assert solo.child["start_point"] == {"api" if solo.mode != "M1" else "mono": solo.work["0001"].meta["branch"]}
    assert solo.child_ancestor


# ---------------------------------------------------------------- team scenario

@pytest.fixture(scope="module", params=list(MODES))
def team(request, tmp_path_factory):
    """A plans 0001 api, 0002 api, 0003 on the probe repo/part and starts 0001 solo, then `team init`; B `team join`s.
    M2: A also holds contract task 0004 (items, api) in progress. B starts 0002 on the same repo/part; both touch
    one path; both deliver; A closes online, B offline; worktree modes: a take-over of a task with a slot."""
    mode, o = MODES[request.param], SimpleNamespace(mode=request.param)
    root = tmp_path_factory.mktemp(f"team_{request.param}")
    remotes = origins(root, mode)
    remote = bare(root)
    a, b = machine(root / "A", mode, remotes), machine(root / "B", mode, remotes)
    for slug, alias in (("a", "api"), ("b", "api"), ("c", mode.probe)):
        plan(a, slug, alias)
    meta_a, wd_a = begin(a, mode, "0001", "api")  # existing work before the team exists
    configure(a, mode, remote)
    o.init = tasks_json(a, "team", "init", "--email", "a@x")
    a.angon("render")
    configure(b, mode, remote)
    o.join = tasks_json(b, "team", "join", "--email", "b@x")
    b.angon("render")
    o.links = {m: Path(p.root / "tasks").resolve() == (p.root / "team/tasks").resolve() for m, p in
               (("A", a), ("B", b))}
    if mode.contracts:
        plan(a, "k", "api", "--contract", "items")
        a.tasks("update", "0004", "--status", "in_progress")
    o.b_next = tasks_json(b, "next")
    meta_b, wd_b = begin(b, mode, "0002", "api")
    o.owner_b = meta_b.get("owner")
    o.wd_b = wd_b
    o.path = f"{mode.root['api']}/{mode.prefix['api']}src/a.py"
    a.tasks("update", "0001", "--touch", o.path)
    b.tasks("update", "0002", "--touch", o.path)
    for p in (a, b, a):
        p.tasks("sync")
    o.a_next, o.b_next2 = tasks_json(a, "next"), tasks_json(b, "next")
    o.b_writes_a = b.tasks("update", "0001", "--title", "t", check=False)
    memo = lambda tid: str(next((b.root / "tasks").glob(f"{tid}_*")) / "memo.md")
    guard = lambda tid: b.hook("owner_guard.py", {"tool_name": "Edit", "cwd": str(b.root),
                                                  "tool_input": {"file_path": memo(tid)}})
    o.guard_other, o.guard_own = guard("0001"), guard("0002")
    o.done_a = deliver(a, mode, "0001", "api", meta_a, wd_a, remotes)
    o.done_b = deliver(b, mode, "0002", "api", meta_b, wd_b, remotes)
    o.close_a = tasks_json(a, "close", "0001")
    b.tasks("sync")
    o.b_slot_after_a_close = (wd_b.exists(), tasks_json(b, "show", "0002").get("worktree"))
    with offline(remote):
        proc = b.tasks("close", "0002", check=False)
        o.close_b = json.loads(proc.stdout) if proc.stdout.strip() else {"rc": proc.returncode,
                                                                         "stderr": proc.stderr}
        o.line_b_offline = team_line(b)
    o.line_b = team_line(b)
    o.line_a = team_line(a)
    o.done_on = {m: {tid: status(p, tid) for tid in ("0001", "0002")} for m, p in (("A", a), ("B", b))}
    if mode.worktrees:
        o.tid = plan(a, "t", "api")
        meta_t, _ = begin(a, mode, o.tid, "api")
        o.slot_t = meta_t.get("worktree")
        o.release = a.tasks("release", o.tid, check=False)
        a.tasks("sync")
        b.tasks("sync")  # claim does not pull: B sees A's new task after a sync point
        o.take = b.tasks("claim", o.tid, "--take-over", "--reason", "a is away", check=False)
        o.take_meta = tasks_json(b, "show", o.tid)
    o.m = mode
    return o


def test_team_0_bootstrap_init_and_join(team):
    assert team.init["owner_set"] == ["0001"] and team.init["synced"] is True
    assert team.join["synced"] is True and team.join["tasks"] == 3
    assert team.links == {"A": True, "B": True}


def test_team_5_no_hold_on_the_same_repo_or_part(team):
    q = team.b_next
    assert "0002" in q["parallel"] and "0002" not in q["held"]
    assert [x["id"] for x in q["also_in_progress"]] == (["0001", "0004"] if team.mode == "M2" else ["0001"])
    assert {x["owner"] for x in q["also_in_progress"]} == {"a"}
    assert f"0002 shares {team.m.kind} api with 0001 (a, in progress)" in q["overlaps"]
    assert team.owner_b == "b@x"


def test_team_5_also_in_progress_and_overlaps_on_both(team):
    assert [x["id"] for x in team.a_next["also_in_progress"]] == ["0002"]
    assert [x["id"] for x in team.b_next2["also_in_progress"]] == (["0001", "0004"] if team.mode == "M2"
                                                                    else ["0001"])
    assert f"0001 and 0002 (b) both touch {team.path}" in team.a_next["overlaps"]
    assert f"0002 and 0001 (a) both touch {team.path}" in team.b_next2["overlaps"]


def test_team_6_library_refuses_the_other_owners_task(team):
    proc = team.b_writes_a
    assert proc.returncode == 1 and "owned by a (a@x)" in proc.stderr


def test_team_6_owner_guard_blocks_the_other_owners_dir(team):
    assert team.guard_other.returncode == 2 and "owner-guard: blocked" in team.guard_other.stderr
    assert team.guard_own.returncode == 0, team.guard_own.stderr


def test_team_6_other_owners_slots_never_count(team):
    applies(team, "M1", "M3")
    assert "0003" in team.b_next["parallel"]  # with A's slot counted the root would be full
    assert not [why for why in team.b_next["held"].values() if "0001" in why]
    assert not [why for why in team.a_next["held"].values() if "0002" in why]


@pytest.mark.xfail(strict=True, reason="bug: worktree.free_slot counts other owners' slot records (B gets slot -2)")
def test_team_6_other_owners_slots_never_count_in_slot_choice(team):
    applies(team, "M1", "M3")
    assert team.wd_b.name == f"{team.m.root['api']}-1"  # A's slot 1 is a dir on A's machine, not on B's


def test_team_m2_contract_conflict_holds_across_owners(team):
    applies(team, "M2")
    assert team.b_next["held"] == {"0003": "contract items with 0004 (no shared frozen ref)"}


def test_team_3_pr_step_branches_on_origin(team):
    for done in (team.done_a, team.done_b):
        assert done.blocked.returncode != 0 and done.ok.returncode == 0
        assert done.pushed.returncode == 0 and done.origin == done.head, done.pushed.stderr


def test_team_7_close_publishes_and_offline_close_publishes_later(team):
    assert team.close_a["status"] == "done" and team.close_a["published"] is True
    assert team.close_b["status"] == "done" and team.close_b["published"] is False, team.close_b
    assert team.close_b["unpublished"] >= 1
    assert "unpublished" in team.line_b_offline and "offline" in team.line_b_offline
    assert team.line_b == SYNCED


def test_team_7_both_done_on_both_machines(team):
    assert team.done_on == {"A": {"0001": "done", "0002": "done"}, "B": {"0001": "done", "0002": "done"}}


def test_team_7_session_status_team_lines(team):
    assert team.line_a == SYNCED and team.line_b == SYNCED


def test_team_close_removes_only_the_own_slot(team):
    applies(team, "M1", "M3")
    root, slot_b = team.m.root["api"], f"worktrees/{team.wd_b.name}"
    assert team.close_a["worktree_removed"] == [{"root": root, "slot": f"worktrees/{root}-1"}]
    assert team.b_slot_after_a_close == (True, {root: slot_b})
    assert team.close_b["worktree_removed"] == [{"root": root, "slot": slot_b}]


def test_team_release_refused_while_a_slot_is_recorded(team):
    applies(team, "M1", "M3")
    assert team.slot_t
    assert team.release.returncode == 1 and "worktree remove" in team.release.stderr


def test_team_take_over_drops_the_old_worktree(team):
    applies(team, "M1", "M3")
    assert team.take.returncode == 0, team.take.stderr
    assert team.take_meta["owner"] == "b@x" and "worktree" not in team.take_meta

