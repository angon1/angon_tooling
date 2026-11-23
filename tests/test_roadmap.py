import json
import shutil
import sys

import pytest

from angon.tasks import roadmap as rmod
from angon.tasks.roadmap_render import render_md, render_text, terminal_width, width, wrap_cell
from angon.tasks.store import TaskError
from conftest import TOOLING, Project, run

ROADMAP_PY = None


@pytest.fixture(scope="module", autouse=True)
def instance(tmp_path_factory):
    global ROADMAP_PY
    project = Project(tmp_path_factory.mktemp("instance"))
    project.config(components=["core", "tasks"])
    project.angon("render")
    ROADMAP_PY = project.root / ".claude" / "angon" / "bin" / "roadmap.py"


def mk(root, tid, slug, *, typ="feature", status="planned", **meta):
    d = root / "tasks" / f"{tid}_{slug}"
    d.mkdir(parents=True, exist_ok=True)
    m = {"id": tid, "slug": slug, "title": slug.replace("_", " ").title(), "type": typ, "status": status,
         "parent": None, "depends_on": [], "repos": [], **meta}
    (d / "task.json").write_text(json.dumps(m))


@pytest.fixture
def root(tmp_path):
    r = tmp_path
    (r / ".claude").mkdir()
    (r / ".claude/angon.config.json").write_text(json.dumps({"repos": [{"name": "angon_tooling_src", "alias": "src"}]}))
    mk(r, "0001", "road", typ="roadmap", status="in_progress")
    mk(r, "0002", "m1", typ="milestone", status="done", title="M1 Start", parent="0001",
       description="First milestone. It has a second sentence.")
    mk(r, "0003", "m2", typ="milestone", status="in_progress", title="M2 Middle", parent="0001", depends_on=["0002"],
       description="Middle part of the roadmap that goes on and on " + "word " * 60)
    mk(r, "0004", "m3", typ="milestone", status="planned", title="M3 End", parent="0001", depends_on=["0005"])
    mk(r, "0005", "m25", typ="milestone", status="planned", title="M2.5 Between", parent="0001", depends_on=["0003"])
    mk(r, "0010", "t_done", status="done", parent="0003", repos=["angon_tooling_src"])
    mk(r, "0011", "t_run", status="in_progress", parent="0003", title="Running task")
    mk(r, "0012", "t_child", status="planned", parent="0011", title="Child task | with pipe")
    mk(r, "0013", "t_plan", status="planned", parent="0003", depends_on=["0011"])
    mk(r, "0014", "t_block", status="blocked", parent="0003")
    mk(r, "0015", "t_gone", status="abandoned", parent="0003")
    mk(r, "0016", "i_under", status="idea", parent="0003")
    mk(r, "0017", "i_free", status="idea")
    mk(r, "0018", "b_plan", status="planned")
    mk(r, "0019", "b_done", status="done")
    return r


@pytest.fixture
def rm(root):
    return rmod.load(root)


def test_order_topological_not_by_id(rm):
    assert rm.order == ["0002", "0003", "0005", "0004"]


def test_idea_milestones_sort_last(root):
    mk(root, "0006", "later", typ="milestone", status="idea", title="Later", parent="0001")
    assert rmod.load(root).order == ["0002", "0003", "0005", "0004", "0006"]


def test_render_md_escapes_pipes_and_quotes_footer(rm):
    out = render_md(rmod.view(rm, None))
    assert "`make roadmap milestone=<id|M2|backlog|ideas>`" in out
    assert "| 0012 ⬜ | └─ Child task \\| with pipe" not in out  # sanity: other view
    assert "Child task \\| with pipe" in render_md(rmod.view(rm, "M2"))


def test_order_cycle_falls_back_to_id(root):
    # 0003 -> 0002 -> 0004 -> 0005 -> 0003 is a cycle: nothing is ready, id order
    mk(root, "0002", "m1", typ="milestone", status="done", title="M1 Start", depends_on=["0004"])
    mk(root, "0003", "m2", typ="milestone", status="in_progress", title="M2 Middle", depends_on=["0002"])
    assert rmod.load(root).order == ["0002", "0003", "0004", "0005"]


def test_milestone_of(rm, root):
    assert rm.milestone_of("0010") == "0003"
    assert rm.milestone_of("0012") == "0003"  # nested
    assert rm.milestone_of("0003") is None  # a milestone's parent is a roadmap
    assert rm.milestone_of("0018") is None
    mk(root, "0020", "cyc_a", parent="0021")
    mk(root, "0021", "cyc_b", parent="0020")
    assert rmod.load(root).milestone_of("0020") is None  # terminates


def test_progress_ignores_abandoned_and_ideas(rm):
    assert rm.progress("0003") == (1, 5)  # 0010 0011 0012 0013 0014 counted, 0015 abandoned, 0016 idea
    assert rm.progress("0002") == (0, 0)


def test_work_and_ideas(rm):
    assert [t["id"] for t in rm.work("0003")] == ["0010", "0011", "0012", "0013", "0014", "0015"]
    assert [t["id"] for t in rm.ideas("0003")] == ["0016"]


@pytest.mark.parametrize("ref,mid", [("0003", "0003"), ("M2", "0003"), ("m2", "0003"), ("2", "0003"),
                                     ("M2.5", "0005"), ("2.5", "0005"), ("m3", "0004")])
def test_resolve(rm, ref, mid):
    assert rm.resolve(ref) == mid


@pytest.mark.parametrize("ref,msg", [("M9", "no milestone M9"), ("0010", "not a milestone"),
                                     ("nope", "not a milestone")])
def test_resolve_errors(rm, ref, msg):
    with pytest.raises(TaskError, match=msg):
        rm.resolve(ref)


def test_resolve_ambiguous(root):
    mk(root, "0006", "dup", typ="milestone", title="M3 Duplicate")
    with pytest.raises(TaskError, match="ambiguous"):
        rmod.load(root).resolve("M3")


def test_view_milestones_rows(rm):
    doc = rmod.view(rm, None)
    table = next(b for b in doc if b[0] == "table")
    assert table[1] == ["milestone", "status", "done", "ideas", "release", "covers"]
    rows = table[2]
    assert [r[0] for r in rows] == ["0002 M1 Start", "0003 M2 Middle", "0005 M2.5 Between", "0004 M3 End"]
    assert rows[0][1:4] == ["✅ done", "0/0", "—"]
    assert rows[1][1:4] == ["🔄 in progress", "1/5", "1"]
    assert rows[0][4:] == ["—", "First milestone."]
    assert rows[1][5].endswith(" …") and len(rows[1][5]) <= 205
    assert any(b[0] == "text" and "Backlog (open, no milestone): 1 · ideas: 2" in b[1] for b in doc)


def test_view_milestone_sections(rm):
    doc = rmod.view(rm, "M2")
    assert doc[0] == ("title", "M2 Middle (task 0003)")
    assert ("field", "Depends on", "0002 M1") in doc
    assert ("field", "Status", "🔄 in progress · done 1/5") in doc
    heads = [b[1] for b in doc if b[0] == "heading"]
    assert heads == ["Done (1)", "In progress (1)", "Blocked (1)", "Planned (1)", "Abandoned (1)", "Ideas attached (1)"]
    tables = [b for b in doc if b[0] == "table"]
    assert tables[0][2][0] == ["0010 ✅", "T Done", "src", "—"]
    prog = tables[1][2]
    assert prog[0] == ["0011 🔄", "Running task", "—", "—"]
    assert prog[1] == ["0012 ⬜", "└ Child task | with pipe", "—", "ready"]
    assert tables[3][2][0][3] == "0011"  # planned 0013 waits for 0011
    assert tables[-1][2][0][0] == "0016 💡"


def test_view_milestone_not_planned(rm):
    doc = rmod.view(rm, "M3")
    assert any(b[0] == "text" and b[1].startswith("Not planned yet") for b in doc)


def test_view_backlog_and_ideas(rm):
    ids = [r[0] for b in rmod.view(rm, "backlog") if b[0] == "table" for r in b[2]]
    assert ids == ["0018 ⬜"]  # no milestone work, no finished task
    heads = [b[1] for b in rmod.view(rm, "ideas") if b[0] == "heading"]
    assert heads == ["M2 Middle (task 0003) — 1", "Unassigned — 1"]


def test_unknown_view_raises(rm):
    with pytest.raises(TaskError):
        rmod.view(rm, "nope")


def test_render_md_milestone(rm):
    out = render_md(rmod.view(rm, "M2"))
    assert out.startswith("**M2 Middle (task 0003)**\n**Status:** 🔄 in progress · done 1/5\n"
                          "**Depends on:** 0002 M1\n**Goal:** ")
    assert "\n### Done (1)\n| id | task | repos | after |\n|---|---|---|---|\n| 0010 ✅ | T Done | src | — |\n" in out
    assert "| 0012 ⬜ | └─ Child task \\| with pipe | — | ready |" in out


def test_render_md_milestones_table(rm):
    out = render_md(rmod.view(rm, None)).splitlines()
    assert "| milestone | status | done | ideas | release | covers |" in out
    assert "| 0002 M1 Start | ✅ done | 0/0 | — | — | First milestone. |" in out


ROADMAP_MD = """# Roadmap
| ID | Milestone | Goal | Depends on | Release | Status |
|---|---|---|---|---|---|
| 0002 | M1 Start | table goal one | — | v0.1.0 | whatever |
| 0003 | M2 Middle | table goal two | 0002 | v0.2.0, v0.2.1 | whatever |
"""


def test_roadmap_md_fills_release_and_goal(root):
    (root / "tasks/0001_road/roadmap.md").write_text(ROADMAP_MD)
    rm = rmod.load(root)
    rows = next(b for b in rmod.view(rm, None) if b[0] == "table")[2]
    assert rows[0][4:] == ["v0.1.0", "table goal one"]
    assert rows[1][4:] == ["v0.2.0, v0.2.1", "table goal two"]
    assert rows[2][4] == "—" and rows[2][5] == ""  # 0005: no row -> description fallback (none here)
    assert rows[1][1] == "🔄 in progress"  # status stays from task.json
    out = render_md(rmod.view(rm, "M2"))
    assert "**Release:** v0.2.0, v0.2.1\n**Goal:** table goal two" in out


def test_roadmap_md_missing_column_falls_back(root):
    (root / "tasks/0001_road/roadmap.md").write_text("| id | milestone |\n|---|---|\n| 0002 | M1 Start |\n")
    rm = rmod.load(root)
    assert (rm.release("0002"), rm.goal("0002")) == ("—", "First milestone.")


def test_roadmap_md_absent_falls_back(rm):
    assert (rm.release("0002"), rm.goal("0002")) == ("—", "First milestone.")
    assert "**Release:**" not in render_md(rmod.view(rm, "M1"))


@pytest.mark.parametrize("total", [80, 140])
def test_render_text_fits_and_aligns(rm, total):
    for ref in (None, "M2", "backlog", "ideas"):
        out = render_text(rmod.view(rm, ref), total)
        assert max(width(line) for line in out.splitlines()) <= total
    lines = render_text(rmod.view(rm, "M2"), total).splitlines()
    block = []
    for ln in lines + [""]:
        if ln and ln[0] in "┌│├└":
            block.append(ln)
        elif block:
            assert block[0].startswith("┌") and block[-1].startswith("└")
            assert len({width(b) for b in block}) == 1  # emoji rows align with the rules
            block = []


def test_render_text_wraps_with_hanging_indent(root):
    mk(root, "0030", "long", parent="0003", title="word " * 40)
    mk(root, "0031", "kid", parent="0030", title="child " + "word " * 40)
    lines = render_text(rmod.view(rmod.load(root), "M2"), 80).splitlines()
    i = next(k for k, ln in enumerate(lines) if "└ child" in ln)
    cell = lines[i + 1].split("│")[2]
    assert cell.startswith("   word")  # continuation lines hang under the text after "└ "


def test_wrap_cell_hard_break_and_width():
    assert wrap_cell("a" * 25, 10) == ["a" * 10, "a" * 10, "a" * 5]
    assert width("✅") == 2 and width("abc") == 3
    assert 80 <= terminal_width() <= 140


def run_cli(*args, cwd=None, env=None, check=True):
    return run([sys.executable, str(ROADMAP_PY), *args], cwd=cwd, env=env, check=check)


def test_cli_views(root, tmp_path_factory):
    env = {"COLUMNS": "100"}
    base = ["--project-dir", str(root)]
    for extra in ([], ["-m", "M2"], ["-m", "backlog"], ["-m", "ideas"]):
        out = run_cli(*base, *extra, env=env)
        assert out.stdout.strip() and max(width(line) for line in out.stdout.splitlines()) <= 100
    assert "┌" in run_cli(*base, env=env).stdout
    assert "|---|" in run_cli(*base, "-m", "0003", "--format", "md").stdout


def test_cli_unknown_milestone(root):
    out = run_cli("--project-dir", str(root), "-m", "M99", check=False)
    assert out.returncode == 1 and out.stderr.startswith("roadmap: error:")


def test_cli_default_project_dir(tmp_path):
    project = Project(tmp_path)
    project.config(components=["core", "tasks"])
    project.angon("render")
    mk(tmp_path, "0001", "m1", typ="milestone", title="M1 Only")
    other = tmp_path / "elsewhere"
    other.mkdir()
    out = run([sys.executable, str(tmp_path / ".claude/angon/bin/roadmap.py")], cwd=other)
    assert "0001 M1 Only" in out.stdout


@pytest.mark.skipif(shutil.which("make") is None, reason="make not installed")
def test_makefile_seed_has_roadmap_target():
    seed = TOOLING / "components/ops/templates/Makefile"
    text = seed.read_text()
    assert "roadmap: ## " in text and "milestone" in text and "format" in text
    out = run(["make", "--no-print-directory", "-n", "-f", str(seed), "roadmap", "milestone=M2", "format=md"])
    assert "roadmap.py --milestone M2 --format md" in out.stdout
    assert run(["make", "--no-print-directory", "-n", "-f", str(seed), "roadmap"]).stdout.strip().endswith("roadmap.py")


# ---------------------------------------------------------------- HTML page (task 0065)
from angon.tasks import mapfile  # noqa: E402
from angon.tasks.roadmap_render import render_html  # noqa: E402

STAMP = "2026-11-17 12:00"
HTML_GOLDEN = TOOLING / "tests" / "golden" / "roadmap.html"


def page(root):
    return render_html(rmod.view_all(rmod.load(root)), STAMP)


def test_html_golden(root):
    if not HTML_GOLDEN.exists():  # record once: delete the file to re-record
        HTML_GOLDEN.write_text(page(root))
    assert page(root) == HTML_GOLDEN.read_text()


def test_html_keeps_opened_sections_across_refresh(root):
    text = page(root)
    script = text[text.index("<script>"):]
    assert '"toggle"' in script and "roadmap-open" in script and "querySelectorAll(\"details\")" in script
    assert script.index("roadmap-open") < script.index("scrollTo")  # sections are re-applied before the scroll restore


def test_html_self_contained_and_refreshing(root):
    text = page(root)
    assert '<meta http-equiv="refresh" content="30">' in text
    assert "sessionStorage" in text and "try {" in text
    assert f"generated at {STAMP}" in text
    for ref in ("http://", "https://", "src=", "<link", "@import"):
        assert ref not in text


def test_html_open_only_for_in_progress_milestones(root):
    text = page(root)
    assert '<details id="m-0003" open>' in text
    assert '<details id="m-0002">' in text
    assert 'href="#m-0003"' in text and 'id="backlog"' in text and 'id="ideas"' in text


def test_html_escapes_titles(root):
    mk(root, "0020", "x", status="planned", parent="0003", title="<b>Bold</b> & co")
    text = page(root)
    assert "&lt;b&gt;Bold&lt;/b&gt; &amp; co" in text
    assert "<b>Bold</b>" not in text


def test_html_sub_task_lead_becomes_indent(root):
    text = page(root)
    assert '<span style="margin-left:1.2em">└ </span>Child task | with pipe' in text


def test_build_map_writes_roadmap_html(root):
    mapfile.build_map(root / "tasks", root)
    assert "generated at" in (root / "tasks" / "ROADMAP.html").read_text()


def test_build_map_roadmap_html_off_leaves_existing_file(root):
    cfg = json.loads((root / ".claude/angon.config.json").read_text())
    cfg["tasks"] = {"roadmap_html": False}
    (root / ".claude/angon.config.json").write_text(json.dumps(cfg))
    mapfile.build_map(root / "tasks", root)
    assert not (root / "tasks" / "ROADMAP.html").exists()
    (root / "tasks" / "ROADMAP.html").write_text("old")
    mapfile.build_map(root / "tasks", root)
    assert (root / "tasks" / "ROADMAP.html").read_text() == "old"


def test_write_roadmap_html_stamp_is_injectable(root):
    import datetime
    mapfile.write_roadmap_html(root / "tasks", root, now=datetime.datetime(2030, 1, 2, 3, 4))
    assert "generated at 2030-01-02 03:04" in (root / "tasks" / "ROADMAP.html").read_text()


def test_cli_format_html(root):
    out = run([sys.executable, str(ROADMAP_PY), "--project-dir", str(root), "--format", "html"])
    assert out.stdout == "Roadmap generated in: tasks/ROADMAP.html\n"
    page = (root / "tasks" / "ROADMAP.html").read_text()
    assert page.startswith("<!doctype html>") and "generated at" in page


def test_roadmap_resolves_ticket_ids_and_sorts_numerically(tmp_path):
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude/angon.config.json").write_text("{}")
    mk(tmp_path, "3241", "ticket_ms", typ="milestone", status="planned", title="M7 Ticket")
    mk(tmp_path, "3241-10", "ten", parent="3241")
    mk(tmp_path, "3241-2", "two", parent="3241")
    mk(tmp_path, "12345", "big")
    mk(tmp_path, "0042", "small")
    rm = rmod.load(tmp_path)
    assert rm.resolve("3241") == "3241"
    assert [t["id"] for t in rm.descendants("3241")] == ["3241-2", "3241-10"]
    assert [t["id"] for t in rmod.backlog_tasks(rm)] == ["0042", "12345"]
    with pytest.raises(TaskError, match="not a milestone"):
        rm.resolve("3241-2")
