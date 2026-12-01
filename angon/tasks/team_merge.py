"""The task.json field merge of the shared task layer (ADR 0031 decision 8, task #0263), run by the `angon-task` git
merge driver (team_git.merge_driver) while a pull rebases the local commits onto the remote.

Three-way per field: a field changed on one side only takes that side. Changed on both sides: a list is the union
(remote items first), `status` the furthest in the lifecycle (`done` against `abandoned` keeps the remote's and sets
`conflict`), `updated` the later, `owner` the remote's (the claim published first wins), any other field the local
side when the current developer owns the task, else the remote's. Every dropped value is returned as a loss."""
from angon.tasks.store import STATUSES

FLAG = "conflict"  # task.json: set when a conflict was not resolved by a rule; `tasks.py sync --resolve` clears it
MISSING = object()  # a key absent on one side


def merge_task_json(base, remote, local, me):
    """(merged meta, losses [(field, kept value, lost value)]); base, remote, local: task.json dicts ({} when the file
    is new on both sides); me: the current developer's owner id. Keys keep the remote's order, local-only keys follow."""
    owner = _field("owner", base, remote, local, None, [])
    owner = None if owner is MISSING else owner
    merged, losses = {}, []
    for key in list(remote) + [k for k in local if k not in remote]:
        value = _field(key, base, remote, local, owner == me, losses)
        if value is not MISSING:
            merged[key] = value
    if any(field == "status" and {kept, lost} == {"done", "abandoned"} for field, kept, lost in losses):
        merged[FLAG] = True
    return merged, losses


def _field(key, base, remote, local, mine, losses):
    """The merged value of one field (MISSING: no key); appends a loss when a value is dropped."""
    o, r, loc = (d.get(key, MISSING) for d in (base, remote, local))
    if r == loc or loc == o:
        return r
    if r == o:
        return loc
    if isinstance(r, list) and isinstance(loc, list):
        return r + [x for x in loc if x not in r]
    if key == "updated" and MISSING not in (r, loc):
        return max(r, loc)
    if key == "status" and r in STATUSES and loc in STATUSES and {r, loc} != {"done", "abandoned"}:
        kept = max(r, loc, key=STATUSES.index)
    elif key != "owner" and mine:
        kept = loc
    else:
        kept = r
    losses.append((key, _shown(kept), _shown(loc if kept is r else r)))
    return kept


def _shown(value):
    return None if value is MISSING else value
