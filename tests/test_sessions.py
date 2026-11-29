"""Coordinator session heartbeats (task #0109, review 7.3): angon.sessions."""
import os
import time

from angon import sessions


def files(root):
    d = root / sessions.DIR_REL
    return sorted(p.name for p in d.iterdir()) if d.is_dir() else []


def test_touch_writes_an_empty_file_per_session(tmp_path):
    sessions.touch(tmp_path, "abc-123")
    sessions.touch(tmp_path, "abc-123")
    assert files(tmp_path) == ["abc-123"]
    assert (tmp_path / sessions.DIR_REL / "abc-123").read_text() == ""


def test_touch_sanitizes_the_id_and_ignores_none(tmp_path):
    sessions.touch(tmp_path, "../x/y")
    sessions.touch(tmp_path, None)
    sessions.touch(tmp_path, "")
    assert files(tmp_path) == [".._x_y"]


def test_touch_deletes_files_older_than_a_day(tmp_path):
    sessions.touch(tmp_path, "old")
    sessions.touch(tmp_path, "recent")
    old = tmp_path / sessions.DIR_REL / "old"
    os.utime(old, (time.time() - sessions.PRUNE_SECONDS - 5,) * 2)
    sessions.touch(tmp_path, "me")
    assert files(tmp_path) == ["me", "recent"]


def test_touch_never_raises(tmp_path):
    (tmp_path / ".claude").write_text("a file where a dir should be")
    sessions.touch(tmp_path, "me")  # no exception


def test_others_lists_other_sessions_younger_than_two_minutes(tmp_path):
    now = time.time()
    for sid, age in (("me", 0), ("0123456789abcdef", 90), ("stale", sessions.ACTIVE_SECONDS + 5)):
        sessions.touch(tmp_path, sid)
        os.utime(tmp_path / sessions.DIR_REL / sid, (now - age,) * 2)
    assert sessions.others(tmp_path, "me", now) == [("01234567", 1)]
    assert sessions.others(tmp_path / "nowhere", "me", now) == []


def test_warning_line(tmp_path):
    assert sessions.warning(tmp_path, "me") is None
    sessions.touch(tmp_path, "feedbeef00")
    assert sessions.warning(tmp_path, "me") == (
        "⚠ Another coordinator session is active in this project_dir (feedbeef, 0 min ago): two writers in one repo "
        "collide. Tell the user before writing to a repo.")


def test_end_removes_only_its_own_heartbeat_and_never_raises(tmp_path):
    sessions.touch(tmp_path, "me")
    sessions.touch(tmp_path, "other")
    sessions.end(tmp_path, "me")
    assert sorted(p.name for p in (tmp_path / sessions.DIR_REL).iterdir()) == ["other"]
    sessions.end(tmp_path, "me")  # already gone
    sessions.end(tmp_path, None)
    sessions.end(tmp_path / "missing", "x")
