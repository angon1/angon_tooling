"""Roadmap views over tasks/ (read-only): milestones, one milestone, the backlog, the ideas, all of them for HTML.

Source of truth is task.json (store.all_meta). A view returns a Doc (see roadmap_render): a plain list of blocks that
roadmap_render turns into text or Markdown. Milestone order: topological by depends_on among milestones, ties by
id, a cycle falls back to id order. Nothing here reads or writes files except load().
"""
import re

from angon.tasks.graph import readiness, work_parents
from angon.tasks.mapfile import ICON
from angon.tasks.store import ID_RE, PLANNING_TYPES, TaskError, all_meta, find_task, id_key, load_config

OPEN = ("in_progress", "blocked", "planned")
SECTIONS = (("done", "Done"), ("in_progress", "In progress"), ("blocked", "Blocked"), ("planned", "Planned"),
            ("abandoned", "Abandoned"))
GOAL_MAX = 200
NOT_PLANNED = "Not planned yet (planning happens when the milestone becomes next)"
TASK_HEADERS = ["id", "task", "repos", "after"]
IDEA_HEADERS = ["id", "idea", "repos", "under"]
LABEL_RE = re.compile(r"\s*(M\d+(?:\.\d+)?)\b")
REF_RE = re.compile(r"[mM]?(\d+)(?:\.(\d+))?")


def first_sentence(text, limit=GOAL_MAX):
    """First sentence of a description, whitespace collapsed; cut at a word boundary with ' …' past `limit`."""
    text = re.sub(r"\s+", " ", text or "").strip()
    out = re.split(r"(?<=[.!?])\s+(?=[A-Z])", text)[0]
    if len(out) <= limit:
        return out
    return out[:limit].rsplit(" ", 1)[0].rstrip(" ,;:—(") + " …"


class Roadmap:
    """Read-only model of the task tree for the views."""

    def __init__(self, metas, cfg, tasks_root=None):
        """metas = {id: task.json dict}; cfg = project config (repo aliases); tasks_root = where roadmap.md lives."""
        self.tasks_root = tasks_root
        self._tables = {}
        self.tasks = {k: {**v, "id": k} for k, v in metas.items() if v.get("status")}
        self.alias = {r["name"]: r.get("alias") or r["name"] for r in cfg.get("repos", [])}
        self.kids = {}
        for t in self.tasks.values():
            self.kids.setdefault(t.get("parent"), []).append(t)
        for v in self.kids.values():
            v.sort(key=lambda t: id_key(t["id"]))
        self.parents = work_parents(self.tasks)
        self.order = self._order()

    def _order(self):
        all_ms = sorted((i for i, t in self.tasks.items() if t.get("type") == "milestone"), key=id_key)
        ms = [i for i in all_ms if self.tasks[i]["status"] != "idea"]
        deps = {i: [d for d in self.tasks[i].get("depends_on") or [] if d in ms and d != i] for i in ms}
        out = []
        while len(out) < len(ms):
            ready = [i for i in ms if i not in out and all(d in out for d in deps[i])]
            if not ready:  # cycle: the rest in id order
                out += [i for i in ms if i not in out]
                break
            out.append(ready[0])
        return out + [i for i in all_ms if i not in ms]

    def table_row(self, mid):
        """{column: cell} of the milestone's row in its roadmap task's roadmap.md table (matched by id); {} if none."""
        parent = self.tasks[mid].get("parent")
        if parent not in self._tables:
            rows = {}
            try:
                lines = (find_task(self.tasks_root, parent or "") / "roadmap.md").read_text().splitlines()
            except (TaskError, OSError):
                lines = []
            head = None
            for ln in lines:
                if not ln.startswith("|"):
                    head = None
                    continue
                cells = [c.strip() for c in ln.strip().strip("|").split("|")]
                if head is None:
                    head = [c.lower() for c in cells] if "id" in [c.lower() for c in cells] else None
                elif len(cells) == len(head) and not set(ln) <= set("|-: "):
                    rows[cells[head.index("id")]] = dict(zip(head, cells))
            self._tables[parent] = rows
        return self._tables[parent].get(mid, {})

    def goal(self, mid):
        """Goal from the roadmap.md table, else the first sentence of the description."""
        return self.table_row(mid).get("goal") or first_sentence(self.tasks[mid].get("description"))

    def release(self, mid):
        return self.table_row(mid).get("release") or "—"

    def name(self, tid):
        return self.tasks.get(tid, {}).get("title") or tid

    def label(self, tid):
        m = LABEL_RE.match(self.name(tid))
        return m.group(1) if m else None

    def milestone_of(self, tid):
        """Nearest milestone ancestor (not the task itself), or None."""
        seen, parent = set(), self.tasks.get(tid, {}).get("parent")
        while parent and parent not in seen and parent in self.tasks:
            seen.add(parent)
            if self.tasks[parent].get("type") == "milestone":
                return parent
            parent = self.tasks[parent].get("parent")
        return None

    def descendants(self, tid):
        """Every task below `tid`, sorted by id (a parent cycle terminates)."""
        out, stack, seen = [], list(self.kids.get(tid, [])), {tid}
        while stack:
            t = stack.pop()
            if t["id"] in seen:
                continue
            seen.add(t["id"])
            out.append(t)
            stack += self.kids.get(t["id"], [])
        return sorted(out, key=lambda t: id_key(t["id"]))

    def work(self, mid):
        """Descendants that are real work: no planning containers, no ideas."""
        return [t for t in self.descendants(mid) if t.get("type") not in PLANNING_TYPES and t["status"] != "idea"]

    def ideas(self, mid):
        return [t for t in self.descendants(mid) if t["status"] == "idea"]

    def progress(self, mid):
        """(done, total) of the milestone's work; abandoned tasks are not counted."""
        work = [t for t in self.work(mid) if t["status"] != "abandoned"]
        return sum(t["status"] == "done" for t in work), len(work)

    def resolve(self, ref):
        """A milestone id from a task id ('0003') or a label ('M2', 'm2', '2', 'M2.5'); TaskError otherwise."""
        ref = ref.strip()
        if ID_RE.fullmatch(ref) and ref in self.tasks:
            if self.tasks[ref].get("type") != "milestone":
                raise TaskError(f"task {ref} is a {self.tasks[ref].get('type') or 'task'}, not a milestone")
            return ref
        m = REF_RE.fullmatch(ref)
        if not m:
            raise TaskError(f"'{ref}' is not a milestone (use an id like 0003, a label like M2 / 2.5, backlog or ideas)")
        label = f"M{int(m.group(1))}" + (f".{m.group(2)}" if m.group(2) else "")
        hits = [i for i in self.order if self.label(i) == label]
        if not hits:
            known = ", ".join(dict.fromkeys(lb for lb in map(self.label, self.order) if lb))
            raise TaskError(f"no milestone {label} (known: {known}; or backlog, ideas)")
        if len(hits) > 1:
            raise TaskError(f"{label} is ambiguous: " + ", ".join(f"{i} {self.name(i)}" for i in hits)
                            + " — use the task id")
        return hits[0]

    def repos(self, t):
        return ", ".join(self.alias.get(r, r) for r in t.get("repos") or []) or "—"

    def after(self, t):
        """'ready' exactly when `next` lists the task as ready (graph.readiness); else, for a planned task, what it
        waits on (unfinished or dead dependencies); '—' otherwise."""
        if t["status"] != "planned":
            return "—"
        state, deps = readiness(self.tasks, t["id"], self.parents)
        return "ready" if state == "ready" else ", ".join(deps) or "—"

    def status_text(self, tid):
        status = self.tasks[tid]["status"]
        return f"{ICON.get(status, '?')} {status.replace('_', ' ')}"


def load(project_dir):
    """Roadmap of a project_dir: tasks/ through store.all_meta plus .claude/angon.config.json."""
    tasks_root = project_dir / "tasks"
    return Roadmap(all_meta(tasks_root), load_config(project_dir), tasks_root)


def backlog_tasks(rm):
    return [t for t in sorted(rm.tasks.values(), key=lambda t: id_key(t["id"]))
            if t["status"] in OPEN and t.get("type") not in PLANNING_TYPES and rm.milestone_of(t["id"]) is None]


def tree_rows(rm, t, depth, rows):
    """Rows for a task and its work sub-tasks; sub-tasks start with '  ' * (depth - 1) + '└ '."""
    lead = "  " * (depth - 1) + "└ " if depth else ""
    rows.append([f"{t['id']} {ICON.get(t['status'], '?')}", lead + (t.get("title") or ""), rm.repos(t), rm.after(t)])
    for c in rm.kids.get(t["id"], []):
        if c["status"] != "idea" and c.get("type") not in PLANNING_TYPES:
            tree_rows(rm, c, depth + 1, rows)


def idea_rows(rm, ideas, home):
    return [[f"{i['id']} 💡", i.get("title") or "", rm.repos(i),
             i["parent"] if i.get("parent") and i["parent"] != home and i["parent"] in rm.tasks else "—"]
            for i in ideas]


def view_milestones(rm):
    """Doc: all milestones in roadmap order with progress, ideas and the goal."""
    rows = []
    for mid in rm.order:
        done, total = rm.progress(mid)
        ideas = len(rm.ideas(mid))
        rows.append([f"{mid} {rm.name(mid)}", rm.status_text(mid), f"{done}/{total}", str(ideas) if ideas else "—",
                     rm.release(mid), rm.goal(mid)])
    if not rows:
        return [("text", "No milestones (no milestone tasks).")]
    ideas = [t for t in rm.tasks.values() if t["status"] == "idea"]
    return [("table", ["milestone", "status", "done", "ideas", "release", "covers"], rows, 5, {0: 34, 1: 18, 4: 16}),
            ("text", ""),
            ("text", f"Backlog (open, no milestone): {len(backlog_tasks(rm))} · ideas: {len(ideas)}"),
            ("text", "Details: `make roadmap milestone=<id|M2|backlog|ideas>` · `format=md`")]


def view_milestone(rm, mid):
    """Doc: one milestone, its task tree by status, attached ideas."""
    t = rm.tasks[mid]
    done, total = rm.progress(mid)
    doc = [("title", f"{rm.name(mid)} (task {mid})"),
           ("field", "Status", f"{rm.status_text(mid)} · done {done}/{total}")]
    deps = [f"{d} {rm.label(d) or rm.name(d)}" for d in t.get("depends_on") or []]
    if deps:
        doc.append(("field", "Depends on", ", ".join(deps)))
    if rm.release(mid) != "—":
        doc.append(("field", "Release", rm.release(mid)))
    goal = rm.goal(mid)
    if goal:
        doc.append(("field", "Goal", goal))
    work, ideas = rm.work(mid), rm.ideas(mid)
    unplanned = t["status"] not in ("in_progress", "done", "abandoned")
    work_ids = {w["id"] for w in work}
    for status, title in SECTIONS:
        top = [c for c in rm.kids.get(mid, []) if c["status"] == status and c["id"] in work_ids]
        if top:
            rows = []
            for c in top:
                tree_rows(rm, c, 0, rows)
            doc += [("heading", f"{title} ({len(top)})" + (" — attached before planning" if unplanned else "")),
                    ("table", TASK_HEADERS, rows, 1, {2: 16, 3: 16})]
    if ideas:
        doc += [("heading", f"Ideas attached ({len(ideas)})"),
                ("table", IDEA_HEADERS, idea_rows(rm, ideas, mid), 1, {2: 16})]
    if unplanned:
        doc += [("text", ""), ("text", NOT_PLANNED)]
    elif not work:
        doc += [("text", ""), ("text", "No tasks recorded.")]
    return doc


def view_backlog(rm):
    """Doc: open work under no milestone, by status."""
    tasks = backlog_tasks(rm)
    doc = [("text", f"Backlog: open work under no milestone ({len(tasks)})")]
    for status, title in SECTIONS:
        group = [t for t in tasks if t["status"] == status]
        if group:
            rows = [[f"{t['id']} {ICON.get(t['status'], '?')}", t.get("title") or "", rm.repos(t), rm.after(t),
                     t["parent"] if t.get("parent") in rm.tasks else "—"] for t in group]
            doc += [("heading", f"{title} ({len(group)})"),
                    ("table", TASK_HEADERS + ["under"], rows, 1, {2: 16, 3: 16})]
    if not tasks:
        doc.append(("text", "  (empty)"))
    return doc


def view_ideas(rm):
    """Doc: every idea, grouped by milestone (roadmap order), then unassigned."""
    ideas = sorted((t for t in rm.tasks.values() if t["status"] == "idea"), key=lambda t: id_key(t["id"]))
    groups = {}
    for i in ideas:
        groups.setdefault(rm.milestone_of(i["id"]), []).append(i)
    doc = [("text", f"Ideas ({len(ideas)})")]
    for key in [m for m in rm.order if m in groups] + [None]:
        group = groups.get(key)
        if group:
            doc += [("heading", f"{rm.name(key)} (task {key}) — {len(group)}" if key else f"Unassigned — {len(group)}"),
                    ("table", IDEA_HEADERS, idea_rows(rm, group, key), 1, {2: 16})]
    return doc


def view(rm, ref):
    """The view for a selector: None -> milestones, 'backlog', 'ideas', else a milestone id or label."""
    ref = (ref or "").strip()
    if not ref:
        return view_milestones(rm)
    if ref.lower() == "backlog":
        return view_backlog(rm)
    if ref.lower() == "ideas":
        return view_ideas(rm)
    return view_milestone(rm, rm.resolve(ref))


def view_all(rm):
    """Doc for the HTML page: milestones table, links, then every milestone, the backlog and the ideas as collapsible
    sections (open for milestones in progress)."""
    sections = [(f"m-{mid}", f"{rm.name(mid)} (task {mid})", rm.tasks[mid]["status"] == "in_progress",
                 view_milestone(rm, mid)) for mid in rm.order]
    sections += [("backlog", "Backlog", False, view_backlog(rm)), ("ideas", "Ideas", False, view_ideas(rm))]
    head = [b for b in view_milestones(rm) if not (b[0] == "text" and b[1].startswith("Details:"))]  # CLI hint
    return (head + [("toc", [(a, s) for a, s, _, _ in sections])]
            + [("details", a, s, o, d) for a, s, o, d in sections])
