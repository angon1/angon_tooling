"""ADR 0031 (task #0263): the task.json field merge of the `angon-task` merge driver. A field changed on one side takes
that side; changed on both: lists are the union, status the furthest (`done` vs `abandoned` flagged), `updated` the
later, `owner` the remote's, other fields the owner's side when I own the task, else the remote's."""
import json

from angon.tasks import team_git
from angon.tasks.team_merge import merge_task_json

BASE = {"id": "0001", "title": "t", "status": "planned", "touched": ["a"], "updated": "2026-12-01T10:00:00"}


def merge(remote, local, me="a@x", base=BASE):
    return merge_task_json(dict(base), {**base, **remote}, {**base, **local}, me)


def test_one_side_change_is_taken_and_a_one_side_removal_stays():
    merged, losses = merge({"title": "remote"}, {"status": "in_progress"})
    assert merged["title"] == "remote" and merged["status"] == "in_progress" and losses == []
    base = {**BASE, "owner": "a@x", "status": "in_progress"}
    released = {k: v for k, v in base.items() if k != "owner"}
    merged, losses = merge_task_json(base, {**released, "status": "planned"}, {**base, "touched": ["a", "b"]}, "b@x")
    assert "owner" not in merged and merged["status"] == "planned" and merged["touched"] == ["a", "b"]


def test_lists_are_the_union_remote_first():
    runs_r, runs_l = {"repo": "r", "ok": True}, {"repo": "l", "ok": False}
    merged, losses = merge({"touched": ["a", "r"], "test_runs": [runs_r]}, {"touched": ["a", "l"], "test_runs": [runs_l]})
    assert merged["touched"] == ["a", "r", "l"]
    assert merged["test_runs"] == [runs_r, runs_l]
    assert losses == []


def test_status_furthest_wins_and_the_loser_is_logged():
    merged, losses = merge({"status": "in_progress"}, {"status": "done"})
    assert merged["status"] == "done" and "conflict" not in merged
    assert losses == [("status", "done", "in_progress")]


def test_done_vs_abandoned_keeps_the_remote_and_flags():
    merged, losses = merge({"status": "done"}, {"status": "abandoned"})
    assert merged["status"] == "done" and merged["conflict"] is True
    assert ("status", "done", "abandoned") in losses


def test_scalar_owner_side_else_remote():
    owned = {**BASE, "owner": "a@x"}
    merged, losses = merge_task_json(owned, {**owned, "title": "r"}, {**owned, "title": "l"}, "a@x")
    assert merged["title"] == "l" and losses == [("title", "l", "r")]
    merged, losses = merge_task_json(owned, {**owned, "title": "r"}, {**owned, "title": "l"}, "b@x")
    assert merged["title"] == "r" and losses == [("title", "r", "l")]
    merged, _ = merge({"title": "r"}, {"title": "l"})  # unowned: the remote's
    assert merged["title"] == "r"


def test_owner_changed_on_both_sides_keeps_the_remote():
    merged, losses = merge({"owner": "b@x"}, {"owner": "a@x"})
    assert merged["owner"] == "b@x" and losses == [("owner", "b@x", "a@x")]


def test_updated_takes_the_later_and_is_not_logged():
    merged, losses = merge({"updated": "2026-12-01T12:00:00"}, {"updated": "2026-12-01T11:00:00"})
    assert merged["updated"] == "2026-12-01T12:00:00" and losses == []


def test_key_order_follows_the_remote():
    merged, _ = merge({"title": "r"}, {"model": "opus"})
    assert list(merged) == list(BASE) + ["model"]


def test_driver_writes_the_merge_into_ours(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "tasks").mkdir()
    files = {}
    for name, data in (("o", BASE), ("a", {**BASE, "status": "done"}), ("b", {**BASE, "status": "abandoned"})):
        files[name] = tmp_path / name
        files[name].write_text(json.dumps(data))
    monkeypatch.setattr(team_git, "clone_email", lambda: "a@x")
    assert team_git.merge_driver(files["o"], files["a"], files["b"], "tasks/0001_x/task.json") == 0
    merged = json.loads(files["a"].read_text())
    assert merged["status"] == "done" and merged["conflict"] is True
    log = (tmp_path / "tasks/conflicts.log").read_text()
    assert "tasks/0001_x/task.json: status" in log and "abandoned" in log


def test_driver_with_invalid_json_fails(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for name in "oab":
        (tmp_path / name).write_text("{}" if name != "b" else "<<<<<<< not json")
    assert team_git.merge_driver(tmp_path / "o", tmp_path / "a", tmp_path / "b", "tasks/0001_x/task.json") == 1
