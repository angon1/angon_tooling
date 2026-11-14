#!/usr/bin/env python3
"""PreToolUse hook (Bash): enforce git rules that must not depend on the model remembering them.

Blocks (exit 2, reason on stderr):
  - `gh pr merge`                          merging is a human action
  - a command that moves the local base branch in a repo that takes task branches: on the checked-out base
    (also when an earlier `switch`/`checkout`/`cd`/`pushd` in the same line got there) merge, pull of another
    branch, rebase, cherry-pick, revert, am, commit, reset to another commit; from any branch `branch -f/-m/-c`,
    `checkout -B`, `switch -C`, `worktree add -B`, `update-ref` and `fetch src:base` naming it; and such a command
    when the branch or repo cannot be resolved. Syncing the base with its own upstream (`@{u}`,
    `<remote>/<base>`) is allowed; a `workflow: trunk` repo is exempt
  - `git push` that updates or deletes the base branch (explicit refspec, HEAD, a push without refspec,
    --all, --mirror, --delete, :base), or whose target cannot be resolved; in a `workflow: trunk` repo only
    a force-push or deletion of the base branch
  - `git commit` whose message carries a Co-Authored-By trailer naming Claude/Anthropic
    (unless git_guard.hide_attribution is false)
Base branch: conventions.base_branch in .claude/angon.config.json (default main).
This is layer L1 (best effort, ADR 0001); its known variants live in tests/guard_variants.py.
"""
import fnmatch
import json
import os
import re
import shlex
import subprocess
import sys

COAUTHOR_RE = re.compile(r"co-authored-by:[^\n]*(claude|anthropic)", re.IGNORECASE)

GIT_VALUE_OPTS = ("-C", "-c", "--git-dir", "--work-tree", "--namespace")
# `git push` long options (git accepts any unique prefix of them); those in PUSH_VALUE_OPTS take a value
PUSH_LONG_OPTS = ["verbose", "quiet", "repo", "all", "branches", "mirror", "delete", "tags", "dry-run", "porcelain",
                  "force", "force-with-lease", "force-if-includes", "recurse-submodules", "receive-pack", "exec",
                  "set-upstream", "progress", "prune", "no-verify", "verify", "follow-tags", "signed", "atomic",
                  "push-option", "ipv4", "ipv6"]
PUSH_VALUE_OPTS = {"repo", "recurse-submodules", "receive-pack", "exec", "push-option"}
PUSH_SHORT_OPTS = {"f": "force", "d": "delete", "u": "set-upstream"}
REDIRECT_RE = re.compile(r"(^\d+)?[<>&].*$")
SHELL_META = set("$`{}[]?<>&|;()\\'\"")
ALL = "<all branches>"
UNKNOWN = "<unresolved>"
# options that take a separate value, per subcommand, so the value is not read as a positional
VALUE_OPTS = {
    "merge": {"-m", "-F", "-s", "-X", "--file", "--strategy", "--strategy-option"},
    "rebase": {"--onto", "-s", "-X", "-x", "--exec", "--strategy", "--strategy-option"},
    "pull": {"-s", "-X", "-o", "--depth", "--strategy", "--strategy-option", "--server-option"},
    "fetch": {"-o", "-j", "--depth", "--jobs", "--server-option"},
    "cherry-pick": {"-m", "-X", "--mainline", "--strategy", "--strategy-option"},
    "revert": {"-m", "-X", "--mainline", "--strategy", "--strategy-option"},
    "branch": {"-u", "--set-upstream-to", "--contains", "--no-contains", "--merged", "--no-merged", "--points-at",
               "--sort", "--format"},
    "update-ref": {"-m"},
    "checkout": {"-b", "-B", "--orphan"},
    "switch": {"-c", "-C", "--create", "--force-create", "--orphan"},
    "worktree": {"-b", "-B", "--reason"},
}
HANDLED = {"push", "merge", "pull", "fetch", "rebase", "cherry-pick", "revert", "am", "commit", "reset", "branch",
           "checkout", "switch", "worktree", "update-ref", "symbolic-ref", "subtree", "filter-branch"}
# `git branch` options that make positionals patterns or other branches' names, not a branch to create
BRANCH_NOT_CREATE = {"-l", "--list", "-a", "--all", "-r", "--remotes", "-v", "--verbose", "-d", "-D", "--delete",
                     "--contains", "--no-contains", "--merged", "--no-merged", "--points-at", "--show-current",
                     "-u", "--set-upstream-to", "--unset-upstream", "--edit-description", "--format", "--sort"}
COMMIT_SUBS = {"commit", "revert", "am"}


def load_config(project_dir):
    try:
        with open(os.path.join(project_dir, ".claude/angon.config.json")) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def segments(command):
    """Split a shell command line into simple commands on && || ; | & and newlines (good enough for policy).
    Line continuations are joined first; the & of a redirection (2>&1, &>, >&) does not split."""
    command = command.replace("\\\n", " ")
    return [s.strip().strip("()").strip()
            for s in re.split(r"&&|\|\||;|\||\n|(?<![<>&])&(?![&>])", command) if s.strip()]


def tokens(segment):
    try:
        return shlex.split(segment)
    except ValueError:
        return segment.split()


def git_invocation(toks):
    """Return (global options, subcommand, args) for a git command, else None."""
    if not toks or os.path.basename(toks[0]) != "git":
        return None
    i = 1
    while i < len(toks) and toks[i].startswith("-"):
        i += 2 if toks[i] in GIT_VALUE_OPTS else 1
    if i >= len(toks):
        return None
    return toks[1:i], toks[i], toks[i + 1:]


def git_out(cwd, global_opts, *args):
    """stdout of `git <global_opts> <args>` run in cwd, "" when it fails."""
    try:
        out = subprocess.run(["git", *global_opts, *args], cwd=cwd, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


def current_branch(cwd, global_opts):
    return git_out(cwd, global_opts, "branch", "--show-current") or None


def long_option(name):
    """Resolve a `git push` long option the way git does: exact name, else a unique prefix."""
    if name in PUSH_LONG_OPTS:
        return name
    matches = [o for o in PUSH_LONG_OPTS if o.startswith(name)]
    return matches[0] if len(matches) == 1 else name


def parse_push(args):
    """Return (option names, refspecs) of `git push` args; the first positional is the repository."""
    opts, positional, i = set(), [], 0
    # shell redirections and a trailing `&` are not arguments: `x>/dev/null` -> `x`, `2>&1` and `&` -> dropped
    args = [a for a in (REDIRECT_RE.sub("", a) for a in args) if a]
    while i < len(args):
        arg = args[i]
        i += 1
        if arg == "--":
            positional += args[i:]
            break
        if arg.startswith("--"):
            name, eq, _ = arg[2:].partition("=")
            name = long_option(name)
            opts.add(name)
            if name in PUSH_VALUE_OPTS and not eq:
                i += 1
        elif arg.startswith("-") and len(arg) > 1:
            for j, ch in enumerate(arg[1:], start=1):
                if ch == "o":  # push option: the rest of the token, or the next arg
                    if j == len(arg) - 1:
                        i += 1
                    break
                opts.add(PUSH_SHORT_OPTS.get(ch, ch))
        else:
            positional.append(arg)
    return opts, positional[1:]


def short_ref(ref, branch):
    """The remote branch a refspec destination names: HEAD/@ -> current branch, refs/heads/x and heads/x -> x."""
    if ref in ("HEAD", "@"):
        return branch
    if SHELL_META & set(ref):  # variables, substitutions, brace expansion: the guard does not interpret them
        return UNKNOWN
    if not ref or "*" in ref:
        return ALL
    for prefix in ("refs/heads/", "heads/"):
        if ref.startswith(prefix):
            return ref[len(prefix):]
    return ref


def parse_args(sub, args):
    """Return (options {name: value, True for a flag}, positionals, args after `--`) of a git subcommand.
    Short clusters are split (`-qb x` = `-q -b x`); shell redirections are dropped."""
    takes = VALUE_OPTS.get(sub, set())
    args = [a for a in (REDIRECT_RE.sub("", a) for a in args) if a]
    opts, pos, i = {}, [], 0
    while i < len(args):
        arg = args[i]
        i += 1
        if arg == "--":
            return opts, pos, args[i:]
        if arg.startswith("--"):
            name, eq, value = arg.partition("=")
            if name in takes and not eq:
                value, i = (args[i] if i < len(args) else ""), i + 1
            opts[name] = value if (eq or name in takes) else True
        elif arg.startswith("-") and len(arg) > 1:
            for j, ch in enumerate(arg[1:], start=2):
                name = "-" + ch
                if name in takes:
                    if j < len(arg):
                        opts[name] = arg[j:]
                    else:
                        opts[name], i = (args[i] if i < len(args) else ""), i + 1
                    break
                opts[name] = True
        else:
            pos.append(arg)
    return opts, pos, []


def head_name(ref):
    """The local branch a ref names: refs/heads/x and heads/x -> x; UNKNOWN for shell syntax."""
    if SHELL_META & set(ref):
        return UNKNOWN
    for prefix in ("refs/heads/", "heads/"):
        if ref.startswith(prefix):
            return ref[len(prefix):]
    return ref


def is_base_upstream(ref, base, remotes):
    """True when ref names the base branch's own upstream: @{u}, <base>@{upstream}, <remote>/<base>."""
    if ref in ("@{u}", "@{upstream}", f"{base}@{{u}}", f"{base}@{{upstream}}"):
        return True
    for prefix in ("refs/remotes/", "remotes/", ""):
        if ref.startswith(prefix):
            remote, _, name = ref[len(prefix):].partition("/")
            return name == base and remote in remotes()
    return False


def moved_branches(sub, args, branch, base, git, where):
    """The local branches a git command moves to new content; UNKNOWN when the guard cannot tell. `branch` is
    the checked-out branch ("" when detached or no repo), `where` the directory git runs in."""
    opts, pos, rest = parse_args(sub, args)
    cache = []
    remotes = lambda: cache or cache.extend(git("remote").split()) or cache
    upstream = lambda ref: is_base_upstream(ref, base, remotes)
    unborn = lambda: not git("rev-parse", "-q", "--verify", "HEAD")

    def written(ref):
        """The branch a ref write stands for: the base's remote-tracking ref (or a local branch shadowing its name)
        counts as the base, because the sync exemption trusts it."""
        name = head_name(ref)
        return base if name != UNKNOWN and not name.startswith("@") and upstream(name) else name

    def created(name, start):
        """A branch created or force-created at start (None = HEAD) moves it, unless start is the base's upstream
        or the repo has no commit yet."""
        if start is None and unborn() or start is not None and upstream(start):
            return set()
        return {written(name)}

    if sub in ("merge", "cherry-pick", "revert", "am"):
        if opts.keys() & {"--abort", "--quit"}:
            return set()
        if sub == "merge" and "--continue" not in opts and all(upstream(r) for r in pos):
            return set()  # without a source, git merges the upstream
        return {branch}
    if sub == "commit":
        return set() if unborn() else {branch}  # the first commit of a new repo
    if sub == "rebase":
        if opts.keys() & {"--abort", "--quit", "--continue", "--skip", "--edit-todo", "--show-current-patch"}:
            return set()
        sources = pos[:1] + ([opts["--onto"]] if "--onto" in opts else [])
        if "--root" not in opts and all(upstream(s) for s in sources):
            return set()
        return {head_name(pos[1]) if len(pos) > 1 else branch}
    if sub == "reset":
        if rest or len(pos) != 1 or opts.keys() & {"-p", "--patch"}:
            return set()
        modes = {"--hard", "--soft", "--mixed", "--keep", "--merge"}
        if not opts.keys() & modes and os.path.exists(os.path.join(where, pos[0])):
            return set()  # `git reset <path>` unstages
        return set() if pos[0] in ("HEAD", "@") or upstream(pos[0]) else {branch}
    if sub in ("pull", "fetch"):
        moved = set()
        for spec in pos[1:]:
            src, _, dst = spec.lstrip("+").partition(":")
            if pos[0] in remotes() and head_name(src) == base:
                continue  # the base's own upstream: a sync
            if dst:
                name = written(dst)
                moved.add(base if "*" in name and fnmatch.fnmatchcase(base, name) else name)
            if sub == "pull":
                moved.add(branch)
        return moved
    if sub == "branch":
        if opts.keys() & {"-m", "-M", "-c", "-C", "--move", "--copy"}:
            return {written(pos[-1])} if pos else set()
        if not pos or opts.keys() & BRANCH_NOT_CREATE:
            return set()
        return created(pos[0], pos[1] if len(pos) > 1 else None)
    if sub in ("checkout", "switch", "worktree"):
        if sub == "worktree":
            pos = pos[2:] if pos[:1] == ["add"] else []
        if "--orphan" in opts:
            return {written(opts["--orphan"])}
        new = [opts[o] for o in ("-b", "-B", "-c", "-C", "--create", "--force-create") if o in opts]
        return created(new[0], pos[0] if pos else None) if new else set()
    if sub == "subtree":
        return {branch} if pos[:1] in (["add"], ["merge"], ["pull"]) else set()
    if sub == "filter-branch":
        named = {base} if "--all" in opts or any(head_name(p) == base for p in pos) else set()
        return {branch} | named
    if sub == "update-ref":
        if "--stdin" in opts:
            return {UNKNOWN}
        if not pos:
            return set()
        if pos[0] in ("HEAD", "@"):
            return set() if "--no-deref" in opts else {branch}
        name = written(pos[0])
        return {name} if name in (UNKNOWN, base) or pos[0].startswith("refs/heads/") else set()
    return set()


def track_branch(state, key, where, sub, args, branch, git):
    """Record in state["heads"] the branch a switch / checkout / symbolic-ref / worktree add leaves checked out."""
    opts, pos, rest = parse_args(sub, args)
    if sub in ("switch", "checkout"):
        created = [opts[o] for o in ("-c", "-C", "-b", "-B", "--create", "--force-create", "--orphan") if o in opts]
        if created:
            new = created[0]
        elif opts.keys() & {"--detach", "-d"}:
            new = ""
        elif any(SHELL_META & set(p) for p in pos):
            new = UNKNOWN
        elif rest or len(pos) != 1:
            return  # `checkout <ref> -- <paths>`, `checkout <ref> <path>`: files only
        elif sub == "checkout" and os.path.exists(os.path.join(where, pos[0])) \
                and not git("rev-parse", "-q", "--verify", f"refs/heads/{pos[0]}"):
            return  # `checkout <path>`: an existing path that is not a branch, as git decides
        else:
            new = pos[0]
        if new == "-":
            new = state["prev"].get(key) or git("rev-parse", "--abbrev-ref", "@{-1}")
    elif sub == "symbolic-ref":
        if len(pos) != 2 or pos[0] != "HEAD":
            return
        new = head_name(pos[1])
    elif sub == "worktree":
        if pos[:1] != ["add"] or len(pos) < 2:
            return
        key = os.path.abspath(os.path.join(where, pos[1]))
        new = opts.get("-b") or opts.get("-B") or (
            "" if "--detach" in opts else pos[2] if len(pos) > 2 else os.path.basename(pos[1]))
    else:
        return
    state["prev"][key] = branch
    state["heads"][key] = UNKNOWN if SHELL_META & set(new) else new


def change_dir(state, toks):
    """Apply a `cd` / `pushd` / `popd` segment to the line state; a path with shell syntax makes cwd UNKNOWN."""
    cmd, args = toks[0], [t for t in toks[1:] if not t.startswith("-") or t == "-"]
    if cmd == "popd":
        if state["dirs"]:
            state["oldpwd"], state["cwd"] = state["cwd"], state["dirs"].pop()
        return
    if not args:
        if cmd == "pushd":
            return
        target = os.path.expanduser("~")
    elif args[0] == "-":
        if not state["oldpwd"]:
            return
        target = state["oldpwd"]
    else:
        target = os.path.expanduser(args[0])
    if cmd == "pushd":
        state["dirs"].append(state["cwd"])
    if SHELL_META & set(target) or (state["cwd"] == UNKNOWN and not os.path.isabs(target)):
        new = UNKNOWN
    else:
        new = os.path.normpath(os.path.join(state["cwd"], target))
    state["oldpwd"], state["cwd"] = state["cwd"], new


def git_dir_of(cwd, global_opts):
    """The directory git works in after -C / --git-dir / --work-tree; UNKNOWN when shell syntax hides it."""
    if cwd == UNKNOWN:
        return UNKNOWN
    where, i = cwd, 0
    while i < len(global_opts):
        opt, value = global_opts[i], None
        if opt in ("-C", "--git-dir", "--work-tree"):
            value, i = (global_opts[i + 1] if i + 1 < len(global_opts) else ""), i + 1
        elif opt.startswith(("--git-dir=", "--work-tree=")):
            value = opt.partition("=")[2]
        elif opt == "-c":
            i += 1
        if value is not None:
            if SHELL_META & set(value):
                return UNKNOWN
            if opt == "-C":
                where = os.path.join(where, os.path.expanduser(value))
        i += 1
    return os.path.normpath(where)


def resolve_alias(sub, args, git):
    """Expand git aliases (from `-c alias.x=...` or the config files) until a command the guard handles.
    Shell aliases (`!...`) are left as they are."""
    seen = set()
    while sub not in HANDLED and sub not in seen:
        seen.add(sub)
        value = git("config", "--get", f"alias.{sub}")
        if not value or value.startswith("!"):
            break
        expanded = tokens(value)
        sub, args = expanded[0], expanded[1:] + args
    return sub, args


def default_refspecs(git, branch):
    """What a `git push` without refspecs pushes: remote.*.push from the config, else per push.default."""
    configured = git("config", "--get-regexp", r"^remote\..*\.push$")
    if configured:
        return [line.split(None, 1)[1] for line in configured.splitlines() if " " in line]
    mode = git("config", "push.default") or "simple"
    if mode == "nothing" or not branch:
        return []
    if mode == "matching":
        return [":"]
    if mode in ("upstream", "tracking"):
        merge = git("config", f"branch.{branch}.merge")
        return [f"HEAD:{merge}"] if merge else []
    return ["HEAD"]


def push_targets(args, branch, git):
    """Return (targets, rewrites) of a `git push`: the remote branches it updates or deletes, and the subset it
    force-updates or deletes. ALL stands for any branch, UNKNOWN for a target the guard cannot resolve."""
    opts, refspecs = parse_push(args)
    force = bool(opts & {"force", "force-with-lease", "mirror"})
    delete = "delete" in opts
    if opts & {"all", "branches", "mirror"}:
        return {ALL}, {ALL} if force else set()
    if not refspecs and "tags" not in opts:
        refspecs = default_refspecs(git, branch)
    targets, rewrites = set(), set()
    for spec in refspecs:
        forced = force or spec.startswith("+")
        spec = spec[1:] if spec.startswith("+") else spec
        src, colon, dst = spec.partition(":")
        if delete:
            dst, deleted = spec, True
        elif colon:
            deleted = not src and bool(dst)
        else:
            dst, deleted = src, False
        name = short_ref(dst, branch)
        if name:
            targets.add(name)
            if forced or deleted:
                rewrites.add(name)
    return targets, rewrites


def is_trunk_repo(cfg, project_dir, cwd, global_opts):
    top = git_out(cwd, global_opts, "rev-parse", "--show-toplevel")
    if not top:
        return False
    top = os.path.realpath(top)
    return any(r.get("workflow") == "trunk"
               and os.path.realpath(os.path.join(project_dir, r.get("path", r["name"]))) == top
               for r in cfg.get("repos", []))


ASK_USER = "If the user explicitly wants this, ask them to run it themselves (`! <command>`). Do not work around the guard."


def block(reason, then=ASK_USER):
    print(f"git-guard: blocked — {reason} {then}", file=sys.stderr)
    sys.exit(2)


def block_moves(sub, seg, base, moved):
    if UNKNOWN in moved:
        block(f"the guard cannot tell which branch or repo this `git {sub}` works on (a variable or substitution in "
              f"a branch name or path). Spell it out.")
    if sub == "reset":
        block(f"`git reset` moves the base branch `{base}` to another commit.",
              f"Do not run it yourself and do not work around the guard. Show the user these options and let them "
              f"choose and run one: `! {seg}` (this command), `! git reset --hard origin/{base}` (drop the local "
              f"commits on `{base}`), `! git switch -c <branch>` (keep them on a task branch first).")
    if sub in COMMIT_SUBS:
        block(f"`git {sub}` on the base branch `{base}` — work happens on a task branch. Create it first: "
              f"`git switch -c <branch>` keeps your changes.")
    block(f"`git {sub}` moves the base branch `{base}` — changes reach `{base}` only through a reviewed PR.")


def check(command, cwd, cfg, project_dir):
    base = cfg.get("conventions", {}).get("base_branch", "main")
    # state along the line: directory changes (`cd repo && ...`, pushd/popd) and branches checked out by an earlier
    # segment (`git switch main && git merge x`), per repo (its git dir, or the path of a worktree not made yet)
    state = {"cwd": cwd, "oldpwd": None, "dirs": [], "heads": {}, "prev": {}}
    for seg in segments(command):
        toks = tokens(seg)
        if toks[:1] in (["cd"], ["pushd"], ["popd"]):
            change_dir(state, toks)
            continue
        if toks[:3] == ["gh", "pr", "merge"]:
            block("merging PRs is a human action.")
        inv = git_invocation(toks)
        if not inv:
            continue
        global_opts, sub, args = inv
        here = state["cwd"]
        git = lambda *a: git_out(here, global_opts, *a) if here != UNKNOWN else ""
        sub, args = resolve_alias(sub, args, git)
        if sub not in HANDLED:
            continue
        where = git_dir_of(here, global_opts)
        if where == UNKNOWN:
            key, branch = UNKNOWN, UNKNOWN
        else:
            key = git("rev-parse", "--absolute-git-dir") or where
            branch = state["heads"][key] if key in state["heads"] else current_branch(here, global_opts) or ""
        if sub == "push":
            if where == UNKNOWN:
                block_moves(sub, seg, base, {UNKNOWN})
            targets, rewrites = push_targets(args, branch or None, git)
            hits = {base, ALL, UNKNOWN}
            if targets & hits:
                if not is_trunk_repo(cfg, project_dir, here, global_opts):
                    if targets & {base, ALL}:
                        block(f"`git push` that updates or deletes the base branch `{base}` — changes reach `{base}` "
                              f"only through a reviewed PR.")
                    block("the guard cannot tell which branch this `git push` updates. Name the target branch "
                          "literally (`git push -u origin <branch>`).")
                if rewrites & hits:
                    block(f"force-push or deletion of the base branch `{base}` (trunk repo: plain pushes only).")
            continue
        moved = moved_branches(sub, args, branch, base, git, where)
        if moved & {base, UNKNOWN} and (where == UNKNOWN or not is_trunk_repo(cfg, project_dir, here, global_opts)):
            block_moves(sub, seg, base, moved)
        track_branch(state, key, where, sub, args, branch, git)
    effective_cwd = state["cwd"]
    if cfg.get("git_guard", {}).get("hide_attribution", True) and re.search(r"\bgit\b[^\n]*\bcommit\b", command):
        message = command
        m = re.search(r"(?:-F|--file)[ =](\S+)", command)
        if m:
            path = os.path.join(effective_cwd, m.group(1).strip("'\""))
            try:
                with open(path) as f:
                    message += "\n" + f.read()
            except OSError:
                pass
        if COAUTHOR_RE.search(message):
            block("commit message carries a Claude/Anthropic Co-Authored-By trailer; this project's commits "
                  "carry no AI attribution. Remove the trailer.")


def main():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return
    if event.get("tool_name") != "Bash":
        return
    project_dir = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd()
    check((event.get("tool_input") or {}).get("command") or "", event.get("cwd") or project_dir,
          load_config(project_dir), project_dir)


if __name__ == "__main__":
    main()
