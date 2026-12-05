"""Task files: config and repos, task ids and dirs, task.json read/write, the writer lock, task creation.

Data shapes (plain dicts, no classes):
- id (ADR 0024): a local number `NNNN` (at least 4 digits), a ticket number `<ticket>` (the same form) or a ticket
  child `<ticket>-N`; ID_RE is the canonical form, task_id_of normalizes input, id_key sorts.
- meta (tasks/<id>_slug/task.json): id, slug, title, type, status, repos, branch, description, touched, parent,
  depends_on, source, external_ref, created, updated, closed (only while done); optional (ADR 0013, absent unless
  set, no migration): contract {contract id: sha256 | null} (a contract task; the hash once frozen),
  contract_ref {contract id: contract task id | "base"}, close_skipped [{check, reason, at}];
  (ADR 0017) test_runs [{repo, check, cmd, head_sha, tree, ok, at, env?}] appended by `tasks.py test`.
  (ADR 0029) worktree {git root: slot} (both relative to project_dir, e.g. {"mono": "worktrees/mono-1"}),
  written by `tasks.py worktree add|remove`; absent when the task has no worktree.
  (ADR 0031) owner: the `user.email` of the developer who claimed the task; absent when unowned and in solo projects.
  conflict: true when a team sync could not resolve a conflict by its rules (task #0263); absent otherwise,
  cleared by `tasks.py sync --resolve`.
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

# idea: suggested, not decided or not planned enough to start (never "next"; `update --status planned` makes it work);
# an idea created without a parent goes under the Backlog (ensure_backlog, ADR 0030)
STATUSES = ("idea", "planned", "in_progress", "blocked", "done", "abandoned")
NEW_STATUSES = ("idea", "planned", "in_progress")
BACKLOG = "backlog"  # the code-created container of ideas and work under no milestone (ensure_backlog); no user type
PLANNING_TYPES = ("roadmap", "milestone", BACKLOG)  # plan containers: never worked on directly, no repos, no branch
SOURCES = ("chat", "materials", "tracker")  # where the task came from; "tracker" pairs with external_ref
ID_RE = re.compile(r"\d{4,}(?:-[1-9]\d*)?")  # canonical task id: local or ticket number, optional child suffix
TASK_DIR_RE = re.compile(rf"^({ID_RE.pattern})_([a-z0-9][a-z0-9_]*)$")
TICKET_HINT = "a ticket is the number only (3241); the project key goes in conventions.commit_format"
SUBDIRS = ("scripts", "logs", "tmp")
FINISHED = ("done", "abandoned")
DEFAULT_TASK_TYPES = ("feature", "bugfix", "hotfix", "analysis")  # conventions.task_types overrides it
MODELS = ("sonnet", "opus", "haiku")  # task.json `model`: the Agent tool's model aliases (task #0109)
CONFIG_REL = Path(".claude/angon.config.json")
MEMO_HEADER_RE = re.compile(r"^\*\*Type:\*\* .*\| \*\*Started:\*\* (\S*)$", re.M)
ACCEPTANCE_HINT = "<!-- testable: behavior, tests that must pass, commands to run -->"
CONTEXT_HINT = "<!-- relevant repos/files; what you learned before changing anything -->"
STACKED_TASKS_ERROR = ("conventions.stacked_tasks must be true or false (default false: the new-task skill asks per "
                       "task whether to stack it on an unmerged dependency, task #0287)")


class TaskError(Exception):
    """A refused operation (bad input, unknown task, cycle); nothing past the check was written."""


def now():
    return dt.datetime.now().isoformat(timespec="seconds")


def stacked_tasks(cfg) -> bool:
    """conventions.stacked_tasks (default false); TaskError(STACKED_TASKS_ERROR) when it is not a bool (task #0298)."""
    value = (cfg.get("conventions") or {}).get("stacked_tasks", False)
    if not isinstance(value, bool):
        raise TaskError(STACKED_TASKS_ERROR)
    return value


def load_config(project_dir):
    """The project's .claude/angon.config.json; {} when missing or unreadable. Each repo gets its derived
    `git_root` in memory (ADR 0026)."""
    try:
        cfg = json.loads((project_dir / CONFIG_REL).read_text())
    except (OSError, ValueError):
        return {}
    for r in cfg.get("repos", []):
        r["git_root"] = git_root(project_dir, r.get("path", r["name"]))
    return cfg


def git_root(project_dir, path):
    """The repo's git root relative to project_dir (ADR 0026): the nearest dir from `path` up to project_dir
    (exclusive) with a `.git` entry (dir, or file for a worktree/submodule); none (not cloned yet, not a git
    repo) → `path` itself. A file lookup, not `git rev-parse`: no subprocess on config load."""
    segs = Path(path).parts
    for n in range(len(segs), 0, -1):
        if (project_dir.joinpath(*segs[:n]) / ".git").exists():
            return "/".join(segs[:n])
    return "/".join(segs)


def root_groups(project_dir, repos):
    """[(git root, [repo entries])] in config order: the parts of one monorepo grouped under their root (ADR 0026);
    a plain repo is its own group. Uses each entry's `git_root` when set, else derives it."""
    groups = {}
    for r in repos:
        root = r.get("git_root") or git_root(Path(project_dir), r.get("path", r["name"]))
        groups.setdefault(root, []).append(r)
    return list(groups.items())


def root_label(root, repos):
    """The label of a root group: the repo name for one repo, `<root> (<a>, <b>)` for several parts."""
    return repos[0]["name"] if len(repos) == 1 else f"{root} ({', '.join(r['name'] for r in repos)})"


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
    """Allowed task types: conventions.task_types (or the defaults) plus the plan containers but the Backlog."""
    return tuple((cfg.get("conventions") or {}).get("task_types") or DEFAULT_TASK_TYPES) + tuple(
        t for t in PLANNING_TYPES if t != BACKLOG)


def check_type(cfg, typ, where=""):
    if typ is not None and typ not in task_types(cfg):
        raise TaskError(f"{where}unknown type {typ!r} (types: {', '.join(task_types(cfg))})")


def check_model(model, where=""):
    """None is "no model" (the specialist's default); anything else must be one of MODELS."""
    if model is not None and model not in MODELS:
        raise TaskError(f"{where}model must be one of {MODELS}, not {model!r}")


def base_branch(cfg, repo=None):
    """The repo's base branch: repos[].base_branch, else conventions.base_branch, else "main" (the project base:
    repo None). Every reader of the base branch goes through here (the pre-push hook too); the git guard keeps a copy,
    since a guard imports only its own module."""
    entry = next((r for r in cfg.get("repos", []) if r["name"] == repo), {})
    return entry.get("base_branch") or cfg.get("conventions", {}).get("base_branch") or "main"


def trunk_repos(cfg):
    return {r["name"] for r in cfg.get("repos", []) if r.get("workflow") == "trunk"}


def derive_branch(meta, cfg):
    """{type}/{id}-{slug-with-hyphens} when the task has a type and a repo that takes task branches."""
    if not meta.get("type") or not [r for r in meta.get("repos", []) if r not in trunk_repos(cfg)]:
        return None
    return f"{meta['type']}/{meta['id']}-{meta['slug'].replace('_', '-')}"


def task_dirs(tasks_root):
    """Task dirs in id order (id_key)."""
    return sorted((p for p in tasks_root.iterdir() if p.is_dir() and TASK_DIR_RE.match(p.name)),
                  key=lambda p: id_key(dir_id(p)))


def dir_id(d):
    """The task id of a task dir ('3241-1_api_x' -> '3241-1')."""
    return d.name.split("_")[0]


def task_id_of(text):
    """'7', '0007', '0007_slug' -> '0007'; '3241-1' or '3241-1_slug' -> '3241-1'; '03241' -> '3241'."""
    m = re.fullmatch(r"(\d+)(?:-([1-9]\d*))?", text.strip().split("_")[0])
    if not m:
        raise TaskError(f"invalid task id {text!r}")
    return f"{int(m.group(1)):04d}" + (f"-{m.group(2)}" if m.group(2) else "")


def id_key(task_id):
    """Sort key of a canonical id: numeric per part ('3241-2' before '3241-10', '9999' before '10000')."""
    return tuple(int(x) for x in task_id.split("-"))


def ticket_of(meta):
    """The ticket of a ticket-scheme task (a ticket task or a task under one): its external_ref when that is a number
    whose canonical form is the root of the task's id; None for a local task."""
    ref = str(meta.get("external_ref") or "")
    return ref if ref.isdigit() and task_id_of(ref) == str(meta.get("id", "")).split("-")[0] else None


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
            out[dir_id(d)] = meta
    return out


def resolve_ids(tasks_root, ids):
    """Task ids in any form ('2', '0002'; blanks skipped) -> sorted, normalized ids of existing tasks."""
    out = sorted({task_id_of(t) for t in ids if t.strip()}, key=id_key)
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


def taken_ids(tasks_root):
    """Every id a new task cannot take: the ids of the task dirs and the local reservations in tasks/.ids/."""
    ids = tasks_root / ".ids"
    return ({dir_id(d) for d in task_dirs(tasks_root)} if tasks_root.exists() else set()) | (
        {task_id_of(p.name) for p in ids.iterdir() if p.name.isdigit()} if ids.exists() else set())


def ticket_task_id(tasks_root, ticket):
    """The id of a new ticket task ('3241' -> '3241', '42' -> '0042'); TaskError when the ticket is not a number or
    its id is already taken (by a ticket or a local task: '42' and '0042' are the same id)."""
    ticket = str(ticket).strip()
    if not ticket.isdigit() or int(ticket) == 0:
        raise TaskError(f"invalid ticket {ticket!r}: {TICKET_HINT}")
    task_id = task_id_of(ticket)
    if task_id in taken_ids(tasks_root):
        raise TaskError(f"ticket {ticket}: id {task_id} is already used by another task (or a local reservation)")
    return task_id


def child_task_id(tasks_root, ticket):
    """The next child id of a ticket: '<ticket>-N' with N one above the highest child of that ticket."""
    root = task_id_of(ticket)
    kids = [id_key(i)[1] for i in taken_ids(tasks_root) if "-" in i and i.split("-")[0] == root]
    return f"{root}-{max(kids, default=0) + 1}"


def local_numbers(tasks_root):
    """Numbers of the local tasks (dirs and tasks/.ids reservations); ticket-scheme tasks (ADR 0024) do not count, so a
    ticket 3241 never moves local numbering to 3242. A dir without a readable task.json counts as local."""
    used = [int(p.name) for p in (tasks_root / ".ids").iterdir() if p.name.isdigit()]
    for d in task_dirs(tasks_root):
        meta = read_meta(d)
        if "-" not in dir_id(d) and not (meta and ticket_of(meta)):
            used.append(int(dir_id(d)))
    return used


def allocate_dir(tasks_root, slug, task_id=None):
    """Create the task dir with SUBDIRS for `task_id` (a ticket or child id, checked by the caller) or, without one,
    for the next local number; returns (dir, id)."""
    if task_id is None:
        # Atomic allocation: the NUMBER is reserved via mkdir of tasks/.ids/NNNN (fails if another session took it),
        # so two sessions can never get the same number even with different slugs.
        ids = tasks_root / ".ids"
        ids.mkdir(exist_ok=True)
        for _ in range(100):
            number, taken = max(local_numbers(tasks_root), default=0) + 1, taken_ids(tasks_root)
            while f"{number:04d}" in taken:  # an id a ticket task holds
                number += 1
            try:
                (ids / f"{number:04d}").mkdir()
                break
            except FileExistsError:
                continue
        else:
            raise TaskError("could not allocate a task number")
        task_id = f"{number:04d}"
    d = tasks_root / f"{task_id}_{slug}"
    d.mkdir()
    for sub in SUBDIRS:
        (d / sub).mkdir()
    return d, task_id


def create_task(tasks_root, project_dir, spec):
    """Create one task dir with task.json and memo; returns (dir, meta). The caller holds task_lock.
    spec: slug, title, type, status, repos (list), branch, description, parent, depends_on (normalized ids),
    source, external_ref, and optionally ticket (ADR 0024: the id is the ticket number; a task whose parent is a
    ticket-scheme task gets '<ticket>-N' and the ticket as external_ref), contract ({id: None}) / contract_ref ({id: id | "base"}, validated), model
    (validated), owner (team, ADR 0031) and goal / acceptance / context for the memo."""
    slug = slugify(spec["slug"])
    cfg = load_config(project_dir)
    repos = normalize_repos(cfg, spec.get("repos") or [])
    external_ref, source, task_id = spec.get("external_ref"), spec.get("source"), None
    parent_ticket = ticket_of(read_meta(find_task(tasks_root, spec["parent"])) or {}) if spec.get("parent") else None
    if spec.get("ticket") is not None:
        task_id = ticket_task_id(tasks_root, spec["ticket"])
        external_ref, source = str(int(spec["ticket"])), source or "tracker"
    elif parent_ticket:
        if external_ref not in (None, parent_ticket):
            raise TaskError(f"a task under ticket {parent_ticket} has external_ref {parent_ticket}, not {external_ref!r}")
        task_id, external_ref = child_task_id(tasks_root, parent_ticket), parent_ticket
    d, task_id = allocate_dir(tasks_root, slug, task_id)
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
        "source": source or "chat",
        "external_ref": external_ref,  # a tracker key (Jira/ADO); the ticket number of a ticket-scheme task
    }
    for key in ("contract", "contract_ref"):  # optional: written only when set
        if spec.get(key):
            meta[key] = dict(spec[key])
    if spec.get("model"):
        meta["model"] = spec["model"]
    if spec.get("owner"):  # a task created in progress in a team project (ADR 0031)
        meta["owner"] = spec["owner"]
    meta["created"] = now()
    write_meta(d, meta)

    template = project_dir / ".claude/angon/templates/memo.md"
    if template.exists():
        memo = template.read_text()
        for key in ("id", "title", "type", "branch", "description"):
            memo = memo.replace("{" + key + "}", str(meta[key] or ""))
        memo = memo.replace("{repos}", ", ".join(meta["repos"]) or "-").replace("{created}", meta["created"][:10])
        if spec.get("goal"):  # the goal replaces the description under ## Goal
            memo = memo.replace("## Goal\n" + meta["description"], "## Goal\n" + spec["goal"].strip(), 1)
        bullets = lambda items: "\n".join(f"- {i}" for i in items)
        if spec.get("acceptance"):
            memo = memo.replace(ACCEPTANCE_HINT, bullets(spec["acceptance"]), 1)
        if spec.get("context"):
            memo = memo.replace(CONTEXT_HINT, bullets(spec["context"]), 1)
        (d / "memo.md").write_text(memo)
    return d, meta


def ensure_backlog(tasks_root, project_dir):
    """The id of the Backlog (the lowest-id unfinished task of type backlog), created when there is none (ADR 0030).
    The caller holds task_lock."""
    for tid, meta in sorted(all_meta(tasks_root).items(), key=lambda kv: id_key(kv[0])):
        if meta.get("type") == BACKLOG and meta.get("status") not in FINISHED:
            return tid
    _, meta = create_task(tasks_root, project_dir, {
        "slug": "backlog", "title": "Backlog", "type": BACKLOG, "status": "planned",
        "description": "Ideas and work not assigned to a milestone; tasks.py new --status idea puts ideas here."})
    return meta["id"]
