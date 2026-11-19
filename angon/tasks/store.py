"""Task files: config and repos, task ids and dirs, task.json read/write, the writer lock, task creation.

Data shapes (plain dicts, no classes):
- meta (tasks/NNNN_slug/task.json): id, slug, title, type, status, repos, branch, description, touched, parent,
  depends_on, source, external_ref, created, updated, closed (only while done); optional (ADR 0013, absent unless
  set, no migration): contract {contract id: sha256 | null} (a contract task; the hash once frozen),
  contract_ref {contract id: contract task id | "base"}, close_skipped [{check, reason, at}];
  (ADR 0017) test_runs [{repo, check, cmd, head_sha, tree, ok, at}] appended by `tasks.py test`.
- metas: {id: meta} (all_meta).
A refused operation raises TaskError; the CLI prints it as `tasks: error: <message>` and exits 1.
"""
import contextlib
import datetime as dt
import fcntl
import json
import os
import re
from pathlib import Path

# idea: suggested, not decided or not planned enough to start (never "next"; `update --status planned` makes it work)
STATUSES = ("idea", "planned", "in_progress", "blocked", "done", "abandoned")
NEW_STATUSES = ("idea", "planned", "in_progress")
PLANNING_TYPES = ("roadmap", "milestone")  # plan containers: never worked on directly, no repos, no branch
SOURCES = ("chat", "materials", "tracker")  # where the task came from; "tracker" pairs with external_ref
TASK_DIR_RE = re.compile(r"^(\d{4})_([a-z0-9][a-z0-9_]*)$")
SUBDIRS = ("scripts", "logs", "tmp")
FINISHED = ("done", "abandoned")
DEFAULT_TASK_TYPES = ("feature", "bugfix", "hotfix", "analysis")  # conventions.task_types overrides it
MODELS = ("sonnet", "opus", "haiku")  # task.json `model`: the Agent tool's model aliases (task #0109)
CONFIG_REL = Path(".claude/angon.config.json")
MEMO_HEADER_RE = re.compile(r"^\*\*Type:\*\* .*\| \*\*Started:\*\* (\S*)$", re.M)
ACCEPTANCE_HINT = "<!-- testable: behavior, tests that must pass, commands to run -->"
CONTEXT_HINT = "<!-- relevant repos/files; what you learned before changing anything -->"


class TaskError(Exception):
    """A refused operation (bad input, unknown task, cycle); nothing past the check was written."""


def now():
    return dt.datetime.now().isoformat(timespec="seconds")


def load_config(project_dir):
    """The project's .claude/angon.config.json; {} when missing or unreadable."""
    try:
        return json.loads((project_dir / CONFIG_REL).read_text())
    except (OSError, ValueError):
        return {}


def repo_names(cfg):
    """{name or alias: repo name} from the config ({} without a config: repos are then taken as given)."""
    out = {}
    for r in cfg.get("repos", []):
        out[r["name"]] = r["name"]
        out[r.get("alias") or r["name"]] = r["name"]
    return out


def normalize_repos(cfg, repos):
    """Repo names or aliases -> repo names, deduplicated in order; an unknown one raises TaskError."""
    known = repo_names(cfg)
    if not known:
        return list(dict.fromkeys(repos))
    unknown = [r for r in repos if r not in known]
    if unknown:
        raise TaskError(f"unknown repo(s) {unknown} (repos: {', '.join(sorted(set(known.values())))}; aliases work too)")
    return list(dict.fromkeys(known[r] for r in repos))


def task_types(cfg):
    """Allowed task types: conventions.task_types (or the defaults) plus the plan containers."""
    return tuple((cfg.get("conventions") or {}).get("task_types") or DEFAULT_TASK_TYPES) + PLANNING_TYPES


def check_type(cfg, typ, where=""):
    if typ is not None and typ not in task_types(cfg):
        raise TaskError(f"{where}unknown type {typ!r} (types: {', '.join(task_types(cfg))})")


def check_model(model, where=""):
    """None is "no model" (the specialist's default); anything else must be one of MODELS."""
    if model is not None and model not in MODELS:
        raise TaskError(f"{where}model must be one of {MODELS}, not {model!r}")


def trunk_repos(cfg):
    return {r["name"] for r in cfg.get("repos", []) if r.get("workflow") == "trunk"}


def derive_branch(meta, cfg):
    """{type}/{id}-{slug-with-hyphens} when the task has a type and a repo that takes task branches."""
    if not meta.get("type") or not [r for r in meta.get("repos", []) if r not in trunk_repos(cfg)]:
        return None
    return f"{meta['type']}/{meta['id']}-{meta['slug'].replace('_', '-')}"


def task_dirs(tasks_root):
    return sorted(p for p in tasks_root.iterdir() if p.is_dir() and TASK_DIR_RE.match(p.name))


def task_id_of(text):
    """'7', '0007' or '0007_slug' -> '0007'."""
    task_id = text.strip().split("_")[0]
    if not task_id.isdigit():
        raise TaskError(f"invalid task id {text!r}")
    return task_id.zfill(4)


def find_task(tasks_root, task_id):
    """The dir of a task; TaskError when there is none."""
    task_id = task_id_of(task_id)
    for d in task_dirs(tasks_root):
        if d.name.startswith(task_id + "_"):
            return d
    raise TaskError(f"task {task_id} not found in {tasks_root}")


def all_meta(tasks_root):
    """{id: meta} for every task dir with a readable task.json."""
    out = {}
    for d in task_dirs(tasks_root):
        meta = read_meta(d)
        if meta is not None:
            out[d.name[:4]] = meta
    return out


def resolve_ids(tasks_root, ids):
    """Task ids in any form ('2', '0002'; blanks skipped) -> sorted, normalized ids of existing tasks."""
    out = sorted({task_id_of(t) for t in ids if t.strip()})
    for t in out:
        find_task(tasks_root, t)
    return out


def read_meta(d):
    path = d / "task.json"
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):  # missing, or mid-creation by another session
        return None


def write_meta(d, meta):
    """Set `updated` and write task.json (write-then-rename: a concurrent reader never sees half a file)."""
    meta["updated"] = now()
    tmp = d / f".task.json.{os.getpid()}"
    tmp.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n")
    tmp.replace(d / "task.json")


@contextlib.contextmanager
def task_lock(tasks_root):
    """One writer at a time in tasks/: an exclusive flock on tasks/.lock (released when the process dies).
    Not re-entrant: code that holds it must not take it again."""
    tasks_root.mkdir(exist_ok=True)
    with open(tasks_root / ".lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def slugify(text):
    slug = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    if not slug:
        raise TaskError(f"cannot derive a slug from {text!r}")
    return slug[:48]


def memo_header(meta, started):
    return (f"**Type:** {meta.get('type') or ''} | **Repos:** {', '.join(meta.get('repos', [])) or '-'} | "
            f"**Branch:** {meta.get('branch') or ''} | **Started:** {started}")


def refresh_memo_header(d, meta):
    """Rewrite the memo's Type/Repos/Branch line after an update (the rest of the memo is never touched)."""
    memo = d / "memo.md"
    if not memo.exists():
        return
    text = memo.read_text()
    new = MEMO_HEADER_RE.sub(lambda m: memo_header(meta, m.group(1)), text, count=1)
    if new != text:
        memo.write_text(new)


def append_to_section(d, heading, lines):
    """Append lines at the end of the memo's `## <heading>` section (a new section at the end when it has none)."""
    memo = d / "memo.md"
    text = memo.read_text() if memo.exists() else ""
    m = re.search(rf"^## {re.escape(heading)}[ \t]*$", text, re.M)
    if not m:
        head = text.rstrip("\n") + "\n\n" if text.strip() else ""
        memo.write_text(head + f"## {heading}\n" + "".join(x + "\n" for x in lines))
        return
    nxt = re.compile(r"^## ", re.M).search(text, m.end())
    end = nxt.start() if nxt else len(text)
    body = text[:end].rstrip("\n") + "\n" + "".join(x + "\n" for x in lines)
    memo.write_text(body + ("\n" + text[end:] if nxt else ""))


def allocate_dir(tasks_root, slug):
    """Reserve the next task number and create its dir with SUBDIRS; returns (dir, id)."""
    # Atomic allocation: the NUMBER is reserved via mkdir of tasks/.ids/NNNN (fails if another session took it),
    # so two sessions can never get the same number even with different slugs.
    ids = tasks_root / ".ids"
    ids.mkdir(exist_ok=True)
    for _ in range(100):
        used = [int(TASK_DIR_RE.match(d.name).group(1)) for d in task_dirs(tasks_root)]
        used += [int(p.name) for p in ids.iterdir() if p.name.isdigit()]
        number = (max(used) + 1) if used else 1
        try:
            (ids / f"{number:04d}").mkdir()
            break
        except FileExistsError:
            continue
    else:
        raise TaskError("could not allocate a task number")
    d = tasks_root / f"{number:04d}_{slug}"
    d.mkdir()
    for sub in SUBDIRS:
        (d / sub).mkdir()
    return d, f"{number:04d}"


def create_task(tasks_root, project_dir, spec):
    """Create one task dir with task.json and memo; returns (dir, meta). The caller holds task_lock.
    spec: slug, title, type, status, repos (list), branch, description, parent, depends_on (normalized ids),
    source, external_ref, and optionally contract ({id: None}) / contract_ref ({id: id | "base"}, validated), model
    (validated) and goal / acceptance / context for the memo."""
    slug = slugify(spec["slug"])
    cfg = load_config(project_dir)
    repos = normalize_repos(cfg, spec.get("repos") or [])
    d, task_id = allocate_dir(tasks_root, slug)
    typ = spec.get("type")
    meta = {
        "id": task_id,
        "slug": slug,
        "title": spec.get("title") or spec["slug"].replace("-", " ").replace("_", " "),
        "type": typ,
        "status": spec.get("status") or "in_progress",
        "repos": repos,
        # no repos (e.g. an analysis task) or only trunk repos -> no branch
        "branch": spec.get("branch") or derive_branch({"type": typ, "id": task_id, "slug": slug, "repos": repos}, cfg),
        "description": spec.get("description") or "",
        "touched": [],
        "parent": spec.get("parent"),
        "depends_on": spec.get("depends_on") or [],
        "source": spec.get("source") or "chat",
        "external_ref": spec.get("external_ref"),  # reserved for a tracker key (Jira/ADO); null for now
    }
    for key in ("contract", "contract_ref"):  # optional: written only when set
        if spec.get(key):
            meta[key] = dict(spec[key])
    if spec.get("model"):
        meta["model"] = spec["model"]
    meta["created"] = now()
    write_meta(d, meta)

    template = project_dir / ".claude/angon/templates/memo.md"
    if template.exists():
        memo = template.read_text()
        for key in ("id", "title", "type", "branch", "description"):
            memo = memo.replace("{" + key + "}", str(meta[key] or ""))
        memo = memo.replace("{repos}", ", ".join(meta["repos"]) or "-").replace("{created}", meta["created"][:10])
        if spec.get("goal"):
            goal = "\n\n".join(x for x in (meta["description"], spec["goal"].strip()) if x)
            memo = memo.replace("## Goal\n" + meta["description"], "## Goal\n" + goal, 1)
        bullets = lambda items: "\n".join(f"- {i}" for i in items)
        if spec.get("acceptance"):
            memo = memo.replace(ACCEPTANCE_HINT, bullets(spec["acceptance"]), 1)
        if spec.get("context"):
            memo = memo.replace(CONTEXT_HINT, bullets(spec["context"]), 1)
        (d / "memo.md").write_text(memo)
    return d, meta
