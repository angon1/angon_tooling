"""`tasks.py team init` and `tasks.py team join` (ADR 0031 decision 10, task #0266): put a project into team mode.

init (the first developer): clone the empty team repo, move the local tasks/ and notes/ into it, link them, set
`owner` on my in-progress and blocked tasks, publish all of it in one commit. join (everyone else): clone the team
repo and link tasks/ and notes/ into it; refused while the local tasks/ holds task dirs, and for any other local entry
the team repo does not ignore (a private note never becomes shared by accident). Both reuse render's checkout and
links (render/team.py, render/commands.py) and end with a team sync (ops.sync_team); every refusal comes before
anything is moved. One developer runs init, with no other session working in tasks/ (it moves the dir).
"""
import shutil

from angon.tasks import ops
from angon.tasks.store import TaskError, dir_id, read_meta, task_dirs, write_meta
from angon.tasks.team_git import GitBackend

DIRS = ("tasks", "notes")
ACTIVE = ("in_progress", "blocked")  # the statuses init gives an owner: work somebody holds
RENDER = "render the tooling for team mode: /angon-init --regenerate (python3 angon_tooling/scripts/angon.py render)"


def init(project_dir, email=None):
    """Turn the local tasks/ and notes/ into the team repo. Returns {moved, owner_set, next, **the sync}; the sync is
    {synced: False, ...} when the push could not reach the remote (the move and its commit stand)."""
    cfg, tm, team_dir, backend = _prepare(project_dir, "init", email)
    if (team_dir / "tasks").is_dir() and task_dirs(team_dir / "tasks"):
        raise TaskError(f"team init: the team repo {tm['remote']} already holds tasks; join it instead: "
                        "tasks.py team join (move your local task dirs away first)")
    entries = _entries(project_dir)
    clashes = [rel for rel, path in entries if (team_dir / rel).exists() or (team_dir / rel).is_symlink()]
    if clashes:
        raise TaskError(f"team init: the team repo already has {', '.join(clashes)}; move them away locally first")
    _move(project_dir, team_dir, entries)
    _link(cfg, project_dir)
    owner_set, me = [], backend.me()
    for d in task_dirs(team_dir / "tasks") if (team_dir / "tasks").is_dir() else []:
        meta = read_meta(d)
        if meta and meta.get("status") in ACTIVE and not meta.get("owner"):
            meta["owner"] = me
            write_meta(d, meta)
            owner_set.append(dir_id(d))
    out = ops.sync_team(project_dir / "tasks", project_dir, "team init", backend=backend)
    return {"moved": _counts(entries), "owner_set": owner_set, **out, "next": RENDER}


def join(project_dir, email=None):
    """Clone the team repo and link tasks/ and notes/ into it; machine-local leftovers (derived files, scratch) move
    along. Returns {joined, tasks, moved, next, **the sync}."""
    local = project_dir / "tasks"
    mine = [d.name for d in task_dirs(local)] if local.is_dir() and not local.is_symlink() else []
    if mine:
        raise TaskError(f"team join: the local tasks/ holds task dirs ({', '.join(mine)}): the first developer "
                        "brings them in with tasks.py team init; otherwise move them out of tasks/ first")
    cfg, tm, team_dir, backend = _prepare(project_dir, "join", email)
    entries = _entries(project_dir)
    shared = [rel for rel, path in entries
              if not backend.ok("check-ignore", "-q", rel + ("/" if path.is_dir() else ""))]
    clashes = [rel for rel, path in entries if (team_dir / rel).exists() or (team_dir / rel).is_symlink()]
    if shared or clashes:
        raise TaskError("team join: " + "; ".join(
            ([f"these would become shared: {', '.join(shared)}"] if shared else [])
            + ([f"the team repo already has {', '.join(clashes)}"] if clashes else []))
            + " — move or delete them, then run it again")
    _move(project_dir, team_dir, entries)
    _link(cfg, project_dir)
    out = ops.sync_team(project_dir / "tasks", project_dir, "team join", backend=backend)
    return {"joined": tm["path"], "tasks": len(task_dirs(team_dir / "tasks")) if (team_dir / "tasks").is_dir() else 0,
            "moved": _counts(entries), **out, "next": RENDER}


def _prepare(project_dir, cmd, email):
    """(cfg, team, team dir, backend) after the checkout and the owner id check; refuses a project without the team
    key or whose tasks/ or notes/ is already a link."""
    from angon.config.load import layout, load_config, team
    from angon.render.team import team_checkout
    cfg = load_config(project_dir)
    tm = team(cfg)
    if not tm:
        raise TaskError(f"team {cmd} needs the team config key (ADR 0031): add it with apply-config first")
    if tm["backend"] == "drive":
        raise TaskError(f"team {cmd} is for the git backend; with a drive folder, render links {tm['path']}/ to it: "
                        f"move the content of tasks/ and notes/ into {tm['remote']}/tasks and /notes by hand (the "
                        "first developer only), leave them empty here, then re-render")
    team_dir = project_dir / tm["path"]
    for d in DIRS:
        link = project_dir / d
        if link.is_symlink():
            if link.resolve() == (team_dir / d).resolve():
                raise TaskError(f"team {cmd}: {d}/ already links into {tm['path']}/: this project is in team mode")
            raise TaskError(f"team {cmd}: {d}/ is a link ({link.resolve()}); move its content into a real {d}/ by "
                            "hand first")
    team_checkout(tm, layout(cfg)["status_page"], project_dir, False)
    backend = GitBackend(team_dir, project_dir / "tasks")
    if email:
        backend.git("config", "user.email", email)
    backend.me()  # TeamError without user.email: it is the owner id
    return cfg, tm, team_dir, backend


def _entries(project_dir):
    """[(rel, path)] of what tasks/ and notes/ hold, the lock file left out."""
    return [(f"{d}/{p.name}", p) for d in DIRS if (project_dir / d).is_dir()
            for p in sorted((project_dir / d).iterdir()) if p.name != ".lock"]


def _move(project_dir, team_dir, entries):
    for rel, path in entries:
        (team_dir / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.move(path, team_dir / rel)
    for d in DIRS:
        if (project_dir / d).is_dir():
            shutil.rmtree(project_dir / d)  # left: the lock file only


def _link(cfg, project_dir):
    from angon.render.commands import layout_links
    layout_links(cfg, project_dir, False)


def _counts(entries):
    return {d: sum(rel.startswith(f"{d}/") for rel, _ in entries) for d in DIRS}
