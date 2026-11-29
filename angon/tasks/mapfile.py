"""Generated views of tasks/: tasks/tasks_map.json, the status page (layout.status_page) and tasks/ROADMAP.html."""
import datetime
import json
import os

from angon.tasks.store import PLANNING_TYPES, id_key, load_config, read_meta, task_dirs

ICON = {"done": "✅", "in_progress": "🔄", "planned": "⬜", "idea": "💡", "blocked": "⛔", "abandoned": "✖"}
DEFAULT_STATUS_PAGE = "tasks/STATUS.md"
ROADMAP_HTML = "ROADMAP.html"
TASKS_MAP = "tasks_map.json"


def build_map(tasks_root, project_dir):
    """Write tasks/tasks_map.json, the status page and (unless tasks.roadmap_html is false) tasks/ROADMAP.html; returns the task dirs without a task.json."""
    out, missing = {}, []
    for d in task_dirs(tasks_root):
        meta = read_meta(d)
        if meta is None:
            missing.append(d.name)
            out[d.name] = {"task_dir": str(d.relative_to(project_dir)), "description": "(no task.json)"}
            continue
        out[d.name] = {
            "task_dir": str(d.relative_to(project_dir)),
            "title": meta.get("title"),
            "type": meta.get("type"),
            "status": meta.get("status"),
            "description": meta.get("description"),
            "repos": meta.get("repos", []),
            "branch": meta.get("branch"),
            "touched": meta.get("touched", []),
            "parent": meta.get("parent"),
            "depends_on": meta.get("depends_on", []),
            "source": meta.get("source"),
            "external_ref": meta.get("external_ref"),
            "updated": meta.get("updated"),
        }
    # write-then-rename so a concurrent reader never sees a half-written map
    tmp = tasks_root / f".{TASKS_MAP}.{os.getpid()}"
    tmp.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n")
    tmp.replace(tasks_root / TASKS_MAP)
    write_status_page(tasks_root, project_dir, out)
    if (load_config(project_dir).get("tasks") or {}).get("roadmap_html", True):
        write_roadmap_html(tasks_root, project_dir)
    return missing


def status_page(tmap, cfg):
    """Markdown: roadmap -> milestones -> tasks, then the other top-level trees, with status icons. Broken
    links are shown, not hidden: a missing parent or dependency is marked, and tasks in a parent cycle (never
    reached from a top-level task) get their own section."""
    alias = {r["name"]: r.get("alias") or r["name"] for r in cfg.get("repos", [])}
    tasks = {k.split("_")[0]: {**v, "id": k.split("_")[0]} for k, v in tmap.items() if v.get("status")}
    kids = {}
    for t in tasks.values():
        kids.setdefault(t.get("parent"), []).append(t)

    def line(t, depth):
        deps = t.get("depends_on") or []
        after = (f" · after {', '.join(d if d in tasks else f'{d} (missing)' for d in deps)}"
                 if deps and t.get("type") != "milestone" else "")
        orphan = f" · parent {t['parent']} missing" if t.get("parent") and t["parent"] not in tasks else ""
        repos = f" · {', '.join(alias.get(r, r) for r in t.get('repos') or [])}" if t.get("repos") else ""
        return (f"{'  ' * depth}- {ICON.get(t['status'], '?')} **{t['id']}** {t.get('title') or ''} — "
                f"_{t.get('type') or 'task'}_{repos}{after}{orphan}")

    shown = set()

    def tree(t, depth, out):
        shown.add(t["id"])
        out.append(line(t, depth))
        for c in sorted(kids.get(t["id"], []), key=lambda x: id_key(x["id"])):
            tree(c, depth + 1, out)

    work = [t for t in tasks.values() if t.get("type") not in PLANNING_TYPES]
    counts = [(s, sum(t["status"] == s for t in work)) for s in ICON]
    out = ["# Status", "", "> Generated from the task files by `tasks.py build-map` — do not edit by hand.",
           "> " + (" · ".join(f"{ICON[s]} {s.replace('_', ' ')} {n}" for s, n in counts if n) or "no tasks yet")]
    top = sorted((t for t in tasks.values() if t.get("parent") not in tasks), key=lambda x: id_key(x["id"]))
    roadmaps = [t for t in top if t.get("type") == "roadmap"]
    if roadmaps:
        out += ["", "## Roadmap"]
        for r in roadmaps:
            tree(r, 0, out)
    others = [t for t in top if t.get("type") != "roadmap"]
    if others:
        out += ["", "## Other tasks" if roadmaps else "## Tasks"]
        for t in others:
            tree(t, 0, out)
    cycle = sorted((t for t in tasks.values() if t["id"] not in shown), key=lambda x: id_key(x["id"]))
    if cycle:
        out += ["", "## Broken links (parent cycle)"] + [line(t, 0) for t in cycle]
    return "\n".join(out) + "\n"


def write_status_page(tasks_root, project_dir, tmap):
    """Write the status page only when its text changed (it may be a tracked file)."""
    cfg = load_config(project_dir)
    rel = (cfg.get("layout") or {}).get("status_page") or DEFAULT_STATUS_PAGE
    path = project_dir / rel
    text = status_page(tmap, cfg)
    if not path.exists() or path.read_text() != text:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def write_roadmap_html(tasks_root, project_dir, now=None):
    """Write tasks/ROADMAP.html (atomically: a reader never sees half a page); `now` = datetime, default local time."""
    from angon.tasks import roadmap  # roadmap imports ICON from here
    from angon.tasks.roadmap_render import render_html
    stamp = (now or datetime.datetime.now()).strftime("%Y-%m-%d %H:%M")
    text = render_html(roadmap.view_all(roadmap.load(project_dir)), stamp)
    tmp = tasks_root / f".ROADMAP.html.{os.getpid()}"
    tmp.write_text(text)
    tmp.replace(tasks_root / ROADMAP_HTML)
