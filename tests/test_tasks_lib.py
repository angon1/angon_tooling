"""Unit tests of the angon.tasks library, by import (no render); the CLI is covered by test_tasks.py and the
behavior golden (test_tasks_golden.py)."""
import json
import threading

import pytest

from angon.tasks import graph, mapfile, ops, store
from angon.tasks.store import TaskError
from conftest import TOOLING


def meta(tid, status="planned", parent=None, deps=(), repos=(), typ="feature", title=None):
    return {"id": tid, "slug": f"t{tid}", "title": title or f"T{tid}", "type": typ, "status": status,
            "repos": list(repos), "parent": parent, "depends_on": list(deps), "touched": []}


def metas(*items):
    return {m["id"]: m for m in items}


@pytest.fixture
def project(tmp_path):
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude/angon.config.json").write_text(json.dumps({"repos": [
        {"name": "svc-api", "alias": "api"}, {"name": "svc-web", "alias": "web"},
        {"name": "svc-docs", "alias": "docs", "workflow": "trunk"}]}))
    return tmp_path


def test_queue_ready_waiting_parallel_and_lanes():
    m = metas(meta("0001", "done", repos=["svc-api"]),
              meta("0002", deps=["0001"], repos=["svc-api"]),
              meta("0003", repos=["svc-api"]),
              meta("0004", repos=["svc-web"]),
              meta("0005"), meta("0006"),
              meta("0007", deps=["0003"]))
    q = graph.queue(m, cfg={"repos": [{"name": "svc-api", "alias": "api"}]})
    assert q["first"] == "0003"  # 0007 waits on it
    assert [t["id"] for t in q["ready"]] == ["0003", "0002", "0004", "0005", "0006"]
    assert q["ready"][1]["why"] == "dependencies done (0001); repos api"
    assert q["parallel"] == ["0003", "0004", "0005"]  # one api lane, one web lane, one coordinator lane
    assert q["waiting"] == {"0007": ["0003"]}


def test_queue_ranks_ready_by_transitive_unblocks_then_id():
    m = metas(meta("0001"), meta("0002"),                  # leaves
              meta("0003"), meta("0004", deps=["0003"]),   # 0003 unblocks 0004 and, through it, 0005
              meta("0005", deps=["0004"]),
              meta("0006"), meta("0007", deps=["0006"]),   # 0006 unblocks one
              meta("0008"), meta("0009", "done", deps=["0008"]), meta("0010", "idea", deps=["0008"]))
    q = graph.queue(m)
    assert [t["id"] for t in q["ready"]] == ["0003", "0006", "0001", "0002", "0008"]
    assert q["first"] == "0003" and q["parallel"] == ["0003"]  # coordinator slot: the top-ranked task
    assert q["ready"][0]["why"] == "no dependencies; no repo (coordinator work); unblocks 2"
    assert q["ready"][2]["why"] == "no dependencies; no repo (coordinator work)"  # leaf: no count
    assert graph.unblocks(m) == {"0003": 2, "0004": 1, "0006": 1}  # done and idea dependents do not count


def test_unblocks_credits_work_inside_a_milestone_others_wait_on():
    """Opus M11 review R3 (task #0250): M2 and M3 depend on M1, M4 on nothing; the ready task of M1 is credited
    with the open work of M2 and M3, the one of M4 with nothing."""
    m = metas(meta("0001", typ="roadmap"),
              meta("0010", typ="milestone", parent="0001"), meta("0011", parent="0010"),
              meta("0020", typ="milestone", parent="0001", deps=["0010"]), meta("0021", parent="0020"),
              meta("0022", "idea", parent="0020"),
              meta("0030", typ="milestone", parent="0001", deps=["0010"]), meta("0031", parent="0030"),
              meta("0040", typ="milestone", parent="0001"), meta("0041", parent="0040"))
    q = graph.queue(m)
    assert [t["id"] for t in q["ready"]] == ["0011", "0041"]
    assert q["ready"][0]["why"] == "no dependencies; no repo (coordinator work); unblocks 2"
    assert graph.unblocks(m)["0011"] == 2 and "0041" not in graph.unblocks(m)


def test_unblocks_does_not_count_containers_as_waiters():
    """A task under a milestone that depends on X counts once for X, not twice (task and milestone)."""
    m = metas(meta("0001"),
              meta("0010", typ="milestone", deps=["0001"]), meta("0011", parent="0010"),
              meta("0020", deps=["0001"]), meta("0021", parent="0020"))  # 0020: a feature parent
    assert graph.unblocks(m)["0001"] == 2  # 0011 and 0021, not 0010 or 0020


def test_unblocks_counts_an_empty_milestone_waiting_on_a_task_as_one_waiter():
    """Field test 0290 F2 (task #0293): right after roadmap planning M2 (depends on M1) has no tasks yet; it stands
    for unplanned work, so the ready task of M1 outranks the lower-id ready task of M3."""
    m = metas(meta("0001", typ="roadmap"),
              meta("0002", typ="milestone", parent="0001"), meta("0006", parent="0002"),
              meta("0003", typ="milestone", parent="0001", deps=["0002"]),
              meta("0004", typ="milestone", parent="0001"), meta("0005", parent="0004"))
    q = graph.queue(m)
    assert q["first"] == "0006" and [t["id"] for t in q["ready"]] == ["0006", "0005"]
    assert q["ready"][0]["why"] == "no dependencies; no repo (coordinator work); unblocks 1"
    assert graph.unblocks(m) == {"0002": 1, "0006": 1}  # 0003 counts once; the roadmap with open work does not


def test_queue_replan_ideas_needs_planning_and_scope():
    m = metas(meta("0001", "abandoned"),
              meta("0002", deps=["0001"]), meta("0003", deps=["0099"]), meta("0004", "done", deps=["0099"]),
              meta("0005", "idea"),
              meta("0010", typ="roadmap"), meta("0011", typ="milestone", parent="0010"),
              meta("0012", typ="milestone", parent="0010", deps=["0011"]),
              meta("0013", parent="0011"))
    q = graph.queue(m)
    assert q["replan"] == {"0002": ["0001"], "0003": ["0099"]}
    assert q["ideas"] == [{"id": "0005", "title": "T0005"}]
    assert q["needs_planning"] == []  # 0011 has a task, 0012 waits on 0011
    assert [t["id"] for t in q["ready"]] == ["0013"]
    assert [t["id"] for t in graph.queue(m, scope="0011")["ready"]] == ["0013"]
    assert graph.queue(m, scope="0012")["ready"] == []


def test_queue_milestone_with_only_idea_children_needs_planning():
    m = metas(meta("0001", typ="roadmap", status="in_progress"),
              meta("0002", "done", typ="milestone", parent="0001"),
              meta("0003", typ="milestone", parent="0001", deps=["0002"]),
              meta("0004", "idea", parent="0003"), meta("0005", "idea", parent="0003"))
    q = graph.queue(m)
    assert q["needs_planning"] == [{"id": "0003", "title": "T0003"}]
    assert q["first"] is None and q["ready"] == []


def test_queue_milestone_with_unmet_dependencies_waits():
    m = metas(meta("0001", typ="roadmap", status="in_progress"),
              meta("0002", typ="milestone", parent="0001"), meta("0003", parent="0002"),
              meta("0004", typ="milestone", parent="0001", deps=["0002"]),
              meta("0005", typ="milestone", parent="0001", deps=["0002"]), meta("0006", parent="0005"))
    q = graph.queue(m)
    assert q["waiting"] == {"0004": ["0002"], "0005": ["0002"], "0006": ["0002"]}
    assert [t["id"] for t in q["ready"]] == ["0003"] and q["needs_planning"] == []
    m["0003"]["status"] = m["0002"]["status"] = "done"
    q = graph.queue(m)
    assert q["needs_planning"] == [{"id": "0004", "title": "T0004"}] and q["waiting"] == {}
    assert [t["id"] for t in q["ready"]] == ["0006"]


def test_task_with_only_idea_children_is_ready_work():
    m = metas(meta("0001"), meta("0002", "idea", parent="0001"))
    assert [t["id"] for t in graph.queue(m)["ready"]] == ["0001"]


def test_roadmap_after_and_queue_share_one_ready_set():
    from angon.tasks.roadmap import Roadmap
    m = metas(meta("0001", typ="roadmap", status="in_progress"),
              meta("0002", "in_progress", typ="milestone", parent="0001"),
              meta("0003", parent="0002"),                      # ready
              meta("0004", parent="0002", deps=["0003"]),       # waiting
              meta("0005", parent="0002"), meta("0006", parent="0005"),  # 0005 is a story: container, 0006 ready
              meta("0007", parent="0002", deps=["0099"]),       # replan (missing dependency)
              meta("0008", typ="milestone", parent="0001"),     # needs planning
              meta("0009", "idea", parent="0008"),
              meta("0010", typ="milestone", parent="0001", deps=["0002"]),  # waits on 0002
              meta("0011", parent="0010"),                      # inherits the wait
              meta("0012"), meta("0013", "idea", parent="0012"))  # backlog task with an idea under it: ready
    rm = Roadmap(m, {})
    from_roadmap = sorted(tid for tid, t in rm.tasks.items() if rm.after(t) == "ready")
    q = graph.queue(m)
    assert from_roadmap == [t["id"] for t in q["ready"]] == ["0003", "0006", "0012"]
    assert rm.after(rm.tasks["0004"]) == "0003" and rm.after(rm.tasks["0011"]) == "0002"
    assert rm.after(rm.tasks["0005"]) == "—" and rm.after(rm.tasks["0008"]) == "—"


def test_ancestors_and_inherited_pending_deps():
    m = metas(meta("0001", typ="roadmap"), meta("0002", "planned", typ="milestone", parent="0001", deps=["0005"]),
              meta("0003", parent="0002"), meta("0005", "in_progress"))
    assert graph.ancestors(m, "0003") == ["0002", "0001"]
    assert graph.pending_deps(m, "0003") == ["0005"]


@pytest.mark.parametrize("task_id, parent, deps, error", [
    ("0001", "0001", [], "its own parent or dependency"),
    ("0001", None, ["0001"], "its own parent or dependency"),
    ("0001", "0003", [], "parent cycle"),
    ("0001", None, ["0002"], "dependency cycle"),
])
def test_check_links_refuses_cycles(task_id, parent, deps, error):
    m = metas(meta("0001"), meta("0002", deps=["0003"]), meta("0003", parent="0001", deps=["0001"]))
    with pytest.raises(TaskError, match=error):
        graph.check_links(m, task_id, parent, deps)


def test_after_close_ignores_idea_children():
    m = metas(meta("0001", "in_progress", typ="milestone"), meta("0002", "done", parent="0001"),
              meta("0003", "idea", parent="0001"))
    out = graph.after_close(m, {}, m["0002"])
    assert out["parent_complete"] == {"id": "0001", "title": "T0001", "type": "milestone"}
    assert set(out) == {"parent_complete", "ready", "parallel", "held", "needs_planning", "replan"}


def test_backlog_container_is_silent_and_never_parent_complete():
    m = metas(meta("0001", typ="backlog"), meta("0002", "idea", parent="0001"), meta("0003", "done", parent="0001"))
    assert graph.readiness(m, "0001") == ("container", [])
    assert graph.after_close(m, {}, m["0003"])["parent_complete"] is None
    q = graph.queue(m)
    assert q["ideas"] == [{"id": "0002", "title": "T0002"}] and q["needs_planning"] == [] and q["ready"] == []


def test_status_line_counts_ideas_under_the_backlog(project):
    from angon import status
    root = project / "tasks"
    ops.new_task(root, project, slug="a", status="idea")
    ops.new_task(root, project, slug="b", status="idea")
    assert store.all_meta(root)["0001"]["type"] == "backlog"
    assert "Ideas (not planned yet): 2" in status.queue_summary(str(project)).splitlines()


def test_status_page_marks_orphans_and_cycles():
    tmap = {"0001_a": {**meta("0001", parent="0009", deps=["0008"])},
            "0002_b": {**meta("0002", parent="0003")}, "0003_c": {**meta("0003", parent="0002")}}
    page = mapfile.status_page(tmap, {})
    assert "after 0008 (missing)" in page and "parent 0009 missing" in page
    assert "## Broken links (parent cycle)" in page.split("**0001**")[1]


def test_small_helpers():
    assert store.task_id_of("7") == "0007" and store.task_id_of("0012_slug") == "0012"
    with pytest.raises(TaskError, match="invalid task id"):
        store.task_id_of("x")
    assert store.slugify("Add Login!") == "add_login"
    with pytest.raises(TaskError, match="cannot derive a slug"):
        store.slugify("--")
    cfg = {"repos": [{"name": "svc-docs", "workflow": "trunk"}, {"name": "svc-api"}]}
    assert store.derive_branch({"type": "feature", "id": "0001", "slug": "a_b", "repos": ["svc-docs"]}, cfg) is None
    assert store.derive_branch({"type": "feature", "id": "0001", "slug": "a_b", "repos": ["svc-api"]}, cfg) \
        == "feature/0001-a-b"
    with pytest.raises(TaskError, match="unknown repo"):
        store.normalize_repos(cfg, ["nope"])
    with pytest.raises(TaskError, match="unknown type"):
        store.check_type({}, "nonsense")


def test_write_meta_sets_updated_and_leaves_no_temp_file(tmp_path):
    store.write_meta(tmp_path, {"id": "0001"})
    assert store.read_meta(tmp_path)["updated"] and [p.name for p in tmp_path.iterdir()] == ["task.json"]


def test_new_task_and_show_and_next(project):
    root = project / "tasks"
    out = ops.new_task(root, project, slug="Add Login", type="feature", repos=["api"], status="planned")
    assert out["task_dir"] == "tasks/0001_add_login" and out["branch"] == "feature/0001-add-login"
    assert out["repos"] == ["svc-api"]
    assert ops.show_task(root, project, "1")["title"] == "Add Login"
    assert ops.next_report(root, project)["next"]["id"] == "0001"
    assert json.loads((root / "tasks_map.json").read_text())["0001_add_login"]["status"] == "planned"


def test_update_task_closes_and_reports(project):
    root = project / "tasks"
    ops.new_task(root, project, slug="ms", type="milestone", status="planned")
    ops.new_task(root, project, slug="a", status="planned", parent="1")
    started = ops.update_task(root, project, "2", status="in_progress")
    assert started["containers_started"] == ["0001"]
    ops.update_task(root, project, "2", touch=["x.py", "x.py"])
    done = ops.close_task(root, project, "2")
    assert done["closed"] and done["touched"] == ["x.py"]
    assert done["after_close"]["parent_complete"]["id"] == "0001"
    with pytest.raises(TaskError, match="not found"):
        ops.update_task(root, project, "9")


def test_new_batch_validates_whole_plan_before_creating(project):
    root = project / "tasks"
    plan = {"parent": {"slug": "p"}, "tasks": [{"ref": 1, "slug": "a"}, {"ref": 2, "slug": "b", "depends_on": [1]},
                                              {"ref": 3, "slug": "c", "type": "nonsense"}]}
    with pytest.raises(TaskError, match=r"tasks\[2\]: unknown type"):
        ops.new_batch(root, project, plan)
    assert not [p for p in root.iterdir() if p.is_dir() and p.name[:4].isdigit()]


def test_new_batch_creates_and_rewrites_refs(project):
    root = project / "tasks"
    out = ops.new_batch(root, project, {"parent": {"slug": "p"}, "tasks": [
        {"ref": 1, "slug": "a"}, {"ref": 2, "slug": "b", "depends_on": [1], "description": "after #1"}]})
    assert out["parent"] == "0001" and [t["id"] for t in out["tasks"]] == ["0002", "0003"]
    assert ops.show_task(root, project, "3")["description"] == "after #0002"


def test_write_ops_take_the_lock_parallel_touch_loses_nothing(project):
    root = project / "tasks"
    ops.new_task(root, project, slug="x")
    threads = [threading.Thread(target=ops.update_task, args=(root, project, "1"), kwargs={"touch": [f"p{i}"]})
               for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(ops.show_task(root, project, "1")["touched"]) == [f"p{i}" for i in range(8)]


CONTRACTS = {"items": {"type": "openapi", "provider": "api", "source": "openapi.json",
                       "consumers": [{"repo": "web", "copy": "openapi/items.json"}]}}


@pytest.fixture
def cproject(project):
    cfg = json.loads((project / ".claude/angon.config.json").read_text())
    (project / ".claude/angon.config.json").write_text(json.dumps({**cfg, "contracts": CONTRACTS}))
    return project


def test_contract_keys_stored_and_ref_adds_depends_on(cproject):
    root = cproject / "tasks"
    ops.new_task(root, cproject, slug="other", status="planned")
    c = ops.new_task(root, cproject, slug="items-contract", type="feature", repos=["api"], status="planned",
                     contract=["items"])
    assert c["contract"] == {"items": None}
    impl = ops.new_task(root, cproject, slug="web-items", repos=["web"], status="planned", depends_on=["1"],
                        contract_ref={"items": "2"})
    assert impl["contract_ref"] == {"items": "0002"} and impl["depends_on"] == ["0001", "0002"]
    assert ops.show_task(root, cproject, "3")["contract_ref"] == {"items": "0002"}
    plain = ops.new_task(root, cproject, slug="plain", status="planned")
    assert "contract" not in plain and "contract_ref" not in plain  # optional keys: absent unless set
    up = ops.update_task(root, cproject, "4", contract_ref={"items": "0002"})
    assert up["depends_on"] == ["0002"] and up["contract_ref"] == {"items": "0002"}
    assert "contract_ref" not in ops.update_task(root, cproject, "4", contract_ref={})


@pytest.mark.parametrize("kwargs, error", [
    ({"contract": ["nope"]}, "unknown contract 'nope'"),
    ({"contract_ref": {"nope": "base"}}, "unknown contract 'nope'"),
    ({"contract_ref": {"items": "1"}}, "task 0001 has no contract.items"),
    ({"contract_ref": {"items": "0099"}}, "task 0099 not found"),
    ({"contract_ref": {"items": "later"}}, "invalid task id"),
    ({"contract": ["items"], "contract_ref": {"items": "base"}}, "both contract.items and contract_ref.items"),
])
def test_contract_keys_validation_creates_nothing(cproject, kwargs, error):
    root = cproject / "tasks"
    ops.new_task(root, cproject, slug="plain", status="planned")
    with pytest.raises(TaskError, match=error):
        ops.new_task(root, cproject, slug="bad", status="planned", **kwargs)
    assert len(store.task_dirs(root)) == 1


def test_update_contract_keeps_and_protects_frozen_hash(cproject):
    root = cproject / "tasks"
    ops.new_task(root, cproject, slug="c", repos=["api"], status="planned", contract=["items"])
    d = store.find_task(root, "1")
    store.write_meta(d, {**store.read_meta(d), "contract": {"items": "ab" * 32}})
    assert ops.update_task(root, cproject, "1", contract=["items"])["contract"] == {"items": "ab" * 32}
    with pytest.raises(TaskError, match="frozen"):
        ops.update_task(root, cproject, "1", contract=[])
    with pytest.raises(TaskError, match="both"):
        ops.update_task(root, cproject, "1", contract_ref={"items": "base"})


def test_new_batch_contract_refs(cproject):
    root = cproject / "tasks"
    ops.new_task(root, cproject, slug="old-contract", repos=["api"], status="planned", contract=["items"])
    out = ops.new_batch(root, cproject, {"tasks": [
        {"ref": 1, "slug": "contract", "type": "feature", "repos": ["api"], "contract": ["items"]},
        {"ref": 2, "slug": "web", "type": "feature", "repos": ["web"], "contract_ref": {"items": 1}},
        {"ref": 3, "slug": "web2", "type": "feature", "repos": ["web"], "contract_ref": {"items": "0001"}},
        {"ref": 4, "slug": "web3", "type": "feature", "repos": ["web"], "contract_ref": {"items": "base"}}]})
    assert [t["depends_on"] for t in out["tasks"]] == [[], ["0002"], ["0001"], []]
    metas = store.all_meta(root)
    assert metas["0002"]["contract"] == {"items": None}
    assert [metas[t]["contract_ref"] for t in ("0003", "0004", "0005")] == [{"items": "0002"}, {"items": "0001"},
                                                                          {"items": "base"}]


@pytest.mark.parametrize("tasks, error", [
    ([{"ref": 1, "slug": "a", "contract_ref": {"items": 2}},
      {"ref": 2, "slug": "b", "contract": ["items"]}], "earlier task"),
    ([{"ref": 1, "slug": "a"}, {"ref": 2, "slug": "b", "contract_ref": {"items": 1}}], "no contract.items"),
    ([{"ref": 1, "slug": "a", "contract": "items"}], "'contract' must be a list"),
    ([{"ref": 1, "slug": "a", "contract_ref": {"items": "7"}}], "contract_ref"),
])
def test_new_batch_contract_validation(cproject, tasks, error):
    root = cproject / "tasks"
    with pytest.raises(TaskError, match=error):
        ops.new_batch(root, cproject, {"tasks": tasks})
    assert not root.exists() or store.task_dirs(root) == []


# ---------------------------------------------------------------- next gate (ADR 0013 section 3, task #0083)

SHOP = json.loads((TOOLING / "fixtures/shop/angon.config.json").read_text())  # items: api provides, web consumes


def test_gate_provider_and_consumer_not_paired_without_a_done_contract_task():
    m = metas(meta("0010", "in_progress", repos=["api"]) | {"contract": {"items": None}},
              meta("0001", repos=["worker"]),
              meta("0002", repos=["web"]) | {"contract_ref": {"items": "0010"}},  # waits on 0010 via depends_on
              meta("0003", repos=["api"]), meta("0004", repos=["web"]))
    m["0002"]["depends_on"] = ["0010"]
    q = graph.queue(m, cfg=SHOP)
    assert [t["id"] for t in q["ready"]] == ["0001", "0003", "0004"]
    assert q["parallel"] == ["0001"] and q["first"] == "0001"
    assert q["held"] == {"0003": "repo api busy (0010 in progress)",
                         "0004": "contract items with 0010 (no shared frozen ref)"}
    m["0010"].update(status="done", contract={"items": "ab12"})
    q = graph.queue(m, cfg=SHOP)
    assert q["parallel"] == ["0001", "0002"]  # 0002 builds on the frozen copy; 0003 has no ref: never paired
    assert q["held"] == {"0003": "contract items with 0002 (no shared frozen ref)",
                         "0004": "shares repo web with 0002"}
    m["0003"]["contract_ref"] = {"items": "0010"}
    assert graph.queue(m, cfg=SHOP)["parallel"] == ["0001", "0002", "0003"]


@pytest.mark.parametrize("ref_api, ref_web, paired", [
    ("0010", "0010", True), ("base", "base", True), ("0010", "base", False), (None, "0010", False),
    ("0011", "0011", False),  # contract task not done: nothing frozen
])
def test_gate_pairs_only_on_a_shared_frozen_or_base_ref(ref_api, ref_web, paired):
    m = metas(meta("0010", "done", repos=["api"]) | {"contract": {"items": "ab12"}},
              meta("0011", "abandoned", repos=["api"]) | {"contract": {"items": None}},
              meta("0001", repos=["api"]), meta("0002", repos=["web"]))
    for tid, ref in (("0001", ref_api), ("0002", ref_web)):
        if ref:
            m[tid]["contract_ref"] = {"items": ref}
    q = graph.queue(m, cfg=SHOP)
    assert q["first"] == "0001"
    assert q["parallel"] == (["0001", "0002"] if paired else ["0001"])
    assert q["held"] == ({} if paired else {"0002": "contract items with 0001 (no shared frozen ref)"})


def test_gate_api_and_worker_pair_two_consumers_pair_and_one_task_spans_both():
    cfg = {**SHOP, "repos": SHOP["repos"] + [{"name": "admin"}],
           "contracts": {"items": {**SHOP["contracts"]["items"],
                                   "consumers": SHOP["contracts"]["items"]["consumers"] + [{"repo": "admin", "copy": "a.json"}]}}}
    m = metas(meta("0001", repos=["api"]), meta("0002", repos=["worker"]))
    assert graph.queue(m, cfg=cfg)["parallel"] == ["0001", "0002"]
    m = metas(meta("0001", repos=["web"]), meta("0002", repos=["admin"]), meta("0003", repos=["worker"]))
    assert graph.queue(m, cfg=cfg)["parallel"] == ["0001", "0002", "0003"]
    m = metas(meta("0001", repos=["api", "web"]), meta("0002", repos=["worker"]))
    q = graph.queue(m, cfg=cfg)
    assert q["parallel"] == ["0001", "0002"] and q["held"] == {}


def test_gate_ordinary_api_and_web_tasks_pair():
    m = metas(meta("0001", repos=["api"]), meta("0002", repos=["web"]))  # no contract_ref: both on base
    q = graph.queue(m, cfg=SHOP)
    assert q["parallel"] == ["0001", "0002"] and q["held"] == {}


def test_gate_contract_conflict_with_an_in_progress_task():
    m = metas(meta("0001", "in_progress", repos=["api"]) | {"contract": {"items": None}}, meta("0002", repos=["web"]),
              meta("0003", repos=["worker"]))
    q = graph.queue(m, cfg=SHOP)
    assert q["first"] == "0003" and q["parallel"] == ["0003"]
    assert q["held"] == {"0002": "contract items with 0001 (no shared frozen ref)"}


def test_busy_repos_without_contracts():
    m = metas(meta("0001", typ="roadmap", status="in_progress"),
              meta("0002", "in_progress", typ="milestone", parent="0001"),
              meta("0003", "in_progress", parent="0002", repos=["svc-api"]),
              meta("0004", parent="0002", repos=["svc-api", "svc-web"]),
              meta("0005", parent="0002", repos=["svc-web"]),
              meta("0006", parent="0002", repos=["svc-web"]),
              meta("0007"), meta("0008"),
              meta("0009", "in_progress"))  # no repo: the coordinator slot is never busy
    q = graph.queue(m, cfg={"repos": [{"name": "svc-api", "alias": "api"}, {"name": "svc-web", "alias": "web"}]})
    assert [t["id"] for t in q["ready"]] == ["0004", "0005", "0006", "0007", "0008"]
    assert q["first"] == "0005" and q["parallel"] == ["0005", "0007"]
    assert q["held"] == {"0004": "repo api busy (0003 in progress)", "0006": "shares repo web with 0005",
                         "0008": "coordinator slot taken by 0007"}
    assert graph.queue(m, scope="0001")["parallel"] == ["0005"]  # busy repos ignore the scope
    assert graph.after_close(m, {}, m["0003"])["held"]["0004"] == "repo svc-api busy (0003 in progress)"


WT = {"repos": [{"name": "svc-api", "alias": "api", "worktrees": 2}, {"name": "svc-web", "alias": "web"}]}


def test_worktree_repo_runs_n_tasks_and_holds_the_next():
    m = metas(meta("0001", repos=["svc-api"]), meta("0002", repos=["svc-api"]), meta("0003", repos=["svc-api"]))
    q = graph.queue(m, cfg=WT)
    assert q["parallel"] == ["0001", "0002"]
    assert q["held"] == {"0003": "git root svc-api full (2 worktrees: 0001 picked, 0002 picked)"}
    m["0001"]["status"] = "in_progress"
    q = graph.queue(m, cfg=WT)
    assert q["parallel"] == ["0002"]
    assert q["held"] == {"0003": "git root svc-api full (2 worktrees: 0001 in progress, 0002 picked)"}
    m["0002"]["status"] = "in_progress"
    q = graph.queue(m, cfg=WT)
    assert q["parallel"] == [] and q["held"] == {"0003": "git root svc-api full (2 worktrees: 0001 in progress, "
                                                         "0002 in progress)"}


def test_repo_without_worktrees_queues_as_today():
    m = metas(meta("0001", repos=["svc-api"]), meta("0002", repos=["svc-api"]), meta("0003", repos=["svc-api"]))
    q = graph.queue(m, cfg={"repos": [{"name": "svc-api", "alias": "api"}]})
    assert q["parallel"] == ["0001"]
    assert q["held"] == {"0002": "shares repo api with 0001", "0003": "shares repo api with 0001"}
    m = metas(meta("0001", "in_progress", repos=["svc-web"]), meta("0002", repos=["svc-web"]),
              meta("0003", repos=["svc-api", "svc-web"]), meta("0004", repos=["svc-api"]))
    q = graph.queue(m, cfg=WT)
    assert q["parallel"] == ["0004"]
    assert q["held"] == {"0002": "repo web busy (0001 in progress)", "0003": "repo web busy (0001 in progress)"}


def test_worktree_root_counts_monorepo_parts_together():
    cfg = {"repos": [{"name": "web", "git_root": "mono", "worktrees": 2}, {"name": "api", "git_root": "mono",
                                                                            "worktrees": 2}]}
    m = metas(meta("0001", repos=["web"]), meta("0002", repos=["api"]), meta("0003", repos=["web"]))
    q = graph.queue(m, cfg=cfg)
    assert q["parallel"] == ["0001", "0002"]
    assert q["held"] == {"0003": "git root mono full (2 worktrees: 0001 picked, 0002 picked)"}
    cfg = {"repos": [{"name": n, "git_root": "mono", "worktrees": 2} for n in ("web", "api", "docs")]}
    m = metas(meta("0001", "in_progress", repos=["web"]), meta("0004", repos=["api", "docs"]),
              meta("0005", repos=["web", "api"]))
    q = graph.queue(m, cfg=cfg)
    assert q["parallel"] == ["0004"]  # two parts of one root: one slot; the cap is checked before the part
    assert q["held"] == {"0005": "git root mono full (2 worktrees: 0001 in progress, 0004 picked)"}


MONO3 = {"repos": [{"name": n, "git_root": "mono", "worktrees": 3} for n in ("web", "api")]}


def test_a_part_of_a_worktree_root_takes_one_task_at_a_time():
    """Task #0246: parts of a monorepo worktree root run in parallel, one task per part."""
    m = metas(meta("0001", repos=["web"]), meta("0002", repos=["api"]), meta("0003", repos=["web"]))
    q = graph.queue(m, cfg=MONO3)
    assert q["parallel"] == ["0001", "0002"] and q["held"] == {"0003": "shares part web with 0001"}
    m["0001"]["status"] = "in_progress"
    q = graph.queue(m, cfg=MONO3)
    assert q["parallel"] == ["0002"] and q["held"] == {"0003": "part web busy (0001 in progress)"}


@pytest.mark.parametrize("status, slot, held", [
    ("blocked", True, {"0002": "part web busy (0001 blocked)"}), ("blocked", False, {}), ("done", True, {})])
def test_a_blocked_task_with_a_slot_holds_its_part(status, slot, held):
    holder = {**meta("0001", status, repos=["web"]), **({"worktree": {"mono": "worktrees/mono-1"}} if slot else {})}
    q = graph.queue(metas(holder, meta("0002", repos=["web"])), cfg=MONO3)
    assert q["held"] == held and q["parallel"] == ([] if held else ["0002"])


def test_worktree_root_keeps_contract_conflicts():
    cfg = {**SHOP, "repos": [{**r, "worktrees": 2} if r["name"] == "api" else r for r in SHOP["repos"]]}
    m = metas(meta("0010", "in_progress", repos=["api"]) | {"contract": {"items": None}},
              meta("0003", repos=["api"]), meta("0004", repos=["web"]))
    q = graph.queue(m, cfg=cfg)
    assert q["parallel"] == ["0003"]  # a slot is free on api; 0003 does not touch the contract
    assert q["held"] == {"0004": "contract items with 0010 (no shared frozen ref)"}


def test_gate_invalid_registry_is_a_task_error():
    with pytest.raises(TaskError, match="contracts: the registry is invalid"):
        graph.queue(metas(meta("0001", repos=["api"])), cfg={**SHOP, "contracts": {"items": {"type": "x"}}})


@pytest.mark.parametrize("status", ["blocked", "done", "abandoned"])
def test_a_recorded_slot_of_a_task_not_in_progress_counts_against_the_cap(status):
    """Task #0237: a slot stays taken until `worktree remove`, so `next` never offers a task `worktree add` refuses."""
    cfg = {"repos": [{"name": "api", "path": "api", "worktrees": 2}]}
    holder = {**meta("0001", status, repos=["api"]), "worktree": {"api": "worktrees/api-1"}}
    m = metas(holder, meta("0002", "in_progress", repos=["api"]), meta("0003", repos=["api"]))
    q = graph.queue(m, cfg=cfg)
    assert q["parallel"] == [] and q["held"] == {
        "0003": f"git root api full (2 worktrees: 0002 in progress, 0001 {status} (holds worktrees/api-1))"}
    del holder["worktree"]
    assert graph.queue(m, cfg=cfg)["parallel"] == ["0003"]


@pytest.mark.parametrize("status", ["done", "abandoned"])
def test_a_finished_task_slot_counts_only_while_its_dir_exists(tmp_path, status):
    """Task #0251: the cap uses free_slot's rule; a finished task's slot whose dir was deleted by hand is free."""
    cfg = {"repos": [{"name": "api", "path": "api", "worktrees": 2}]}
    holder = {**meta("0001", status, repos=["api"]), "worktree": {"api": "worktrees/api-1"}}
    m = metas(holder, meta("0002", "in_progress", repos=["api"]), meta("0003", repos=["api"]))
    assert graph.queue(m, cfg=cfg, project_dir=tmp_path)["parallel"] == ["0003"]
    (tmp_path / "worktrees" / "api-1").mkdir(parents=True)
    q = graph.queue(m, cfg=cfg, project_dir=tmp_path)
    assert q["parallel"] == [] and q["held"] == {
        "0003": f"git root api full (2 worktrees: 0002 in progress, 0001 {status} (holds worktrees/api-1))"}
    m["0001"]["status"] = "blocked"
    (tmp_path / "worktrees" / "api-1").rmdir()
    assert graph.queue(m, cfg=cfg, project_dir=tmp_path)["parallel"] == []  # unfinished: the record holds


def test_a_picked_task_that_records_a_slot_counts_once():
    """Task #0251: a planned task back from in_progress keeps its slot; picked, it is one user of the root."""
    cfg = {"repos": [{"name": "api", "path": "api", "worktrees": 2}]}
    m = metas({**meta("0001", repos=["api"]), "worktree": {"api": "worktrees/api-1"}}, meta("0002", repos=["api"]),
              meta("0003", repos=["api"]))
    q = graph.queue(m, cfg=cfg)
    assert q["parallel"] == ["0001", "0002"]
    assert q["held"] == {"0003": "git root api full (2 worktrees: 0001 picked, 0002 picked)"}


# ADR 0031 (task #0264): in a team only my tasks (or unowned ones) hold; other owners' work is shown, not held
API = {"repos": [{"name": "svc-api", "alias": "api"}, {"name": "svc-web", "alias": "web"}]}


def owned(m, owner, **fields):
    return {**m, "owner": owner, **fields}


def test_team_queue_other_owner_does_not_hold_and_is_listed():
    m = metas(owned(meta("0001", "in_progress", repos=["svc-api"]), "a@x", touched=["svc-api/x.py"]),
              meta("0002", repos=["svc-api"]))
    q = graph.queue(m, cfg=API, me="b@x")
    assert q["parallel"] == ["0002"] and q["held"] == {}
    assert q["also_in_progress"] == [{"id": "0001", "title": "T0001", "owner": "a", "repos": ["svc-api"],
                                      "touched": ["svc-api/x.py"]}]
    assert q["overlaps"] == ["0002 shares repo api with 0001 (a, in progress)"]
    q = graph.queue(m, cfg=API, me="a@x")
    assert q["held"] == {"0002": "repo api busy (0001 in progress)"}
    assert q["also_in_progress"] == [] and q["overlaps"] == []
    q = graph.queue(m, cfg=API)
    assert q["held"] == {"0002": "repo api busy (0001 in progress)"}
    assert "also_in_progress" not in q and "overlaps" not in q


def test_team_queue_unowned_in_progress_counts_as_mine():
    m = metas(meta("0001", "in_progress", repos=["svc-api"]), meta("0002", repos=["svc-api"]))
    q = graph.queue(m, cfg=API, me="b@x")
    assert q["held"] == {"0002": "repo api busy (0001 in progress)"} and q["also_in_progress"] == []


@pytest.mark.parametrize("status", ["in_progress", "blocked", "done"])
def test_team_queue_other_owners_slots_never_count(status):
    """S8 T15: another developer's worktree slots live on their machine."""
    cfg = {"repos": [{"name": "api", "path": "api", "worktrees": 1}]}
    holder = owned(meta("0001", status, repos=["api"]), "a@x", worktree={"api": "worktrees/api-1"})
    m = metas(holder, meta("0002", repos=["api"]))
    assert graph.queue(m, cfg=cfg, me="b@x")["parallel"] == ["0002"]
    held = graph.queue(m, cfg=cfg, me="a@x")["held"]
    assert held["0002"].startswith("git root api full (1 worktrees: 0001 ")
    blocked = owned(meta("0001", "blocked", repos=["web"]), "a@x", worktree={"mono": "worktrees/mono-1"})
    q = graph.queue(metas(blocked, meta("0002", repos=["web"])), cfg=MONO3, me="b@x")
    assert q["parallel"] == ["0002"] and q["held"] == {}
    q = graph.queue(metas(blocked, meta("0002", repos=["web"])), cfg=MONO3, me="a@x")
    assert q["held"] == {"0002": "part web busy (0001 blocked)"}


def test_team_queue_contract_conflict_holds_across_owners():
    m = metas(owned(meta("0010", "in_progress", repos=["api"]), "a@x", contract={"items": None}),
              meta("0004", repos=["web"]))
    q = graph.queue(m, cfg=SHOP, me="b@x")
    assert q["held"] == {"0004": "contract items with 0010 (no shared frozen ref)"}


def test_team_queue_touched_overlap_exact_and_prefix():
    m = metas(owned(meta("0001", "in_progress"), "b@x", touched=["api/src/"]),
              owned(meta("0002", "in_progress"), "a@x", touched=["api/src/x.py"]),
              owned(meta("0003", "in_progress"), "a@x", touched=["api/srcx"]))
    assert graph.queue(m, me="b@x")["overlaps"] == ["0001 and 0002 (a) both touch api/src/"]
    assert graph.queue(m, me="a@x")["overlaps"] == ["0002 and 0001 (b) both touch api/src/"]


@pytest.mark.parametrize("me", [None, "b@x"])
def test_conflict_flag_holds_a_ready_task(me):
    q = graph.queue(metas(meta("0001") | {"conflict": True}), me=me)
    assert q["held"] == {"0001": "conflict (tasks.py sync --resolve)"} and q["first"] is None


def test_after_close_counts_only_my_running():
    m = metas(owned(meta("0001", "in_progress", repos=["svc-api"]), "a@x"), meta("0002", repos=["svc-api"]),
              meta("0003", "done"))
    assert graph.after_close(m, API, m["0003"], me="b@x")["parallel"] == ["0002"]
    assert graph.after_close(m, API, m["0003"])["parallel"] == []
