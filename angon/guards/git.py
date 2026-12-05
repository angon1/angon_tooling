"""PreToolUse hook (Bash): enforce git rules that must not depend on the model remembering them.

Blocks (exit 2, reason on stderr):
  - a PR merge: `gh pr merge`, a `gh api` REST merge or write of the base branch ref, a GraphQL merge mutation
  - a `git push` that updates or deletes the base branch (explicit refspec, HEAD, a push without refspec, --all,
    --mirror, --delete, :base); in a `workflow: trunk` repo only a force-push or deletion of the base branch
  - a local move of the base branch in a repo that takes task branches: on the checked-out base (also after a
    `cd` / `switch` / `checkout` earlier in the line) merge, pull of another branch, rebase, cherry-pick, revert,
    am, commit, reset to another commit; from any branch `branch -f/-m/-c`, `checkout -b/-B`, `switch -c/-C`,
    `stash branch` naming the base. Syncing the base with its own upstream (`@{u}`, `<remote>/<base>`,
    `FETCH_HEAD`) is allowed
  - switching off the pre-push hook: `send-pack`, `http-push`, `--no-verify` or a `core.hooksPath` override on a
    push that may touch the base, any `git config` write of `core.hooksPath`
  - switching off the commit-msg hook (commit subject format, ADR 0006): `git commit --no-verify` / `-n`
    or a `core.hooksPath` override on it
  - `git commit` whose message carries a Co-Authored-By trailer naming Claude/Anthropic
    (unless git_guard.hide_attribution is false)
  - any git command whose directory (cwd after `cd`, or `-C`) resolves into project_dir/tasks or notes, also
    through a symlink into a hub repo, or into the team repo (`team.path`, ADR 0031)
Commands are found behind shell keywords, `VAR=` prefixes, a fixed wrapper list and one level of literal
`sh -c` / `bash -c` / `eval`. What the guard cannot read (a variable, a substitution) passes: this is layer L1, for
plausible mistakes only (ADR 0001, 0004); its known variants and limits live in tests/guard_variants.py.
Base branch: the repo's own (repos[].base_branch, else conventions.base_branch, else main in
.claude/angon.config.json), found from the git repo the command runs in (a worktree counts as its main checkout, a
monorepo part as its git root); a repo outside the config gets the project base. A `gh` command names no local repo:
every configured base counts there.
"""
import copy
import json
import os
import re
import shlex
import subprocess
import sys

COAUTHOR_RE = re.compile(r"co-authored-by:[^\n]*(claude|anthropic)", re.IGNORECASE)

GIT_VALUE_OPTS = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env")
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
UNRESOLVED = "<unresolved>"
# options that take a separate value, per subcommand, so the value is not read as a positional
VALUE_OPTS = {
    "merge": {"-m", "-F", "-s", "-X", "--file", "--strategy", "--strategy-option"},
    "rebase": {"--onto", "-s", "-X", "-x", "--exec", "--strategy", "--strategy-option"},
    "pull": {"-s", "-X", "-o", "--depth", "--strategy", "--strategy-option", "--server-option"},
    "cherry-pick": {"-m", "-X", "--mainline", "--strategy", "--strategy-option"},
    "revert": {"-m", "-X", "--mainline", "--strategy", "--strategy-option"},
    "branch": {"-u", "--set-upstream-to", "--contains", "--no-contains", "--merged", "--no-merged", "--points-at",
               "--sort", "--format"},
    "checkout": {"-b", "-B", "--orphan", "--pathspec-from-file"},
    "switch": {"-c", "-C", "--create", "--force-create", "--orphan"},
    "config": {"-f", "--file", "--blob", "--type", "--default", "--comment"},
    "commit": {"-m", "-F", "-c", "-C", "-t", "--message", "--file", "--reuse-message", "--reedit-message",
               "--template", "--author", "--date", "--fixup", "--squash", "--cleanup", "--trailer"},
}
HANDLED = {"push", "merge", "pull", "rebase", "cherry-pick", "revert", "am", "commit", "reset", "branch", "checkout",
           "switch", "stash", "config", "send-pack", "http-push"}
# `git branch` options that make positionals patterns or other branches' names, not a branch to create
BRANCH_NOT_CREATE = {"-l", "--list", "-a", "--all", "-r", "--remotes", "-v", "--verbose", "-d", "-D", "--delete",
                     "--contains", "--no-contains", "--merged", "--no-merged", "--points-at", "--show-current",
                     "-u", "--set-upstream-to", "--unset-upstream", "--edit-description", "--format", "--sort"}
ASSIGN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
# shell words in front of a command that do not run anything themselves
KEYWORDS = {"!", "{", "}", "if", "then", "else", "elif", "do", "while", "until", "fi", "done", "esac"}
# commands that run the command after them, with their options that take a value
WRAPPERS = {
    "command": set(), "exec": {"-a"}, "nohup": set(), "time": {"-f", "--format", "-o", "--output"},
    "env": {"-u", "--unset", "-C", "--chdir", "-S", "--split-string"}, "nice": {"-n", "--adjustment"},
    "timeout": {"-s", "--signal", "-k", "--kill-after"},
    "sudo": {"-u", "-g", "-h", "-p", "-C", "-D", "-r", "-t", "-U", "--user", "--group"},
    "xargs": {"-a", "--arg-file", "-d", "--delimiter", "-E", "-I", "-L", "-n", "--max-args", "-P", "--max-procs",
              "-s", "--max-chars"},
}
SHELLS = {"sh", "bash", "dash", "zsh"}
XARGS = "$XARGS"  # the argument xargs appends: shell syntax, so it never resolves to a branch
GH_VALUE_OPTS = {"-R", "--repo", "--hostname", "-X", "--method", "-f", "--raw-field", "-F", "--field", "-H", "--header",
                 "--input", "-q", "--jq", "-t", "--template", "--cache", "-p", "--preview"}
MERGE_PATH_RE = re.compile(r"(^|/)repos/[^/]+/[^/]+/(pulls/[^/]+/merge|merges)/?$")
REF_PATH_RE = re.compile(r"(^|/)repos/[^/]+/[^/]+/git/refs/heads/(.+?)/?$")
MUTATION_RE = re.compile(r"\b(mergePullRequest|enablePullRequestAutoMerge|mergeBranch|updateRefs?|deleteRef)\b")
HEREDOC_RE = re.compile(r"<<(-?)[ \t]*(['\"]?)([\w.-]+)\2")
COMMIT_SUBS = {"commit", "revert", "am"}


def load_config(project_dir):
    try:
        with open(os.path.join(project_dir, ".claude/angon.config.json")) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def split_line(text):
    """[(operator before, simple command, subshells it opens, subshells it closes)] of a shell command line, split
    on && || ; | & and newlines outside quotes. `$(...)`, `<(...)`, `>(...)`, `${...}` and backticks are opaque
    (their commands are not run); `#` at a word start comments to the end of the line; a backslash-newline is
    joined; the & of `2>&1`, `&>`, `>&` does not split; heredoc bodies with a plain-word delimiter are skipped."""
    parts, cur, op, quote, stack, heredocs = [], [], ";", None, [], []
    opens = closes = group = 0
    i = 0

    def flush(next_op):
        nonlocal cur, op, opens, closes
        seg = "".join(cur).strip()
        if seg or opens or closes:
            parts.append((op, seg, opens, closes))
            op = next_op
        elif next_op != "\n":  # `a &&` + newline + `b`: the newline does not end the and-or list
            op = next_op
        cur, opens, closes = [], 0, 0

    while i < len(text):
        c, two = text[i], text[i:i + 2]
        prev = cur[-1][-1:] if cur else ""
        if quote == "'":
            quote = None if c == "'" else quote
        elif c == "\\":
            cur += [] if two == "\\\n" else [two]
            i += 2
            continue
        elif two in ("$(", "${") or c in "<>" and text[i + 1:i + 2] == "(" and not quote:
            stack.append((")" if two[1] == "(" else "}", quote))
            quote = None
            cur.append(two)
            i += 2
            continue
        elif c == "`" and stack and stack[-1][0] == "`" or stack and not quote and c == stack[-1][0]:
            quote = stack.pop()[1]
        elif c == "`":
            stack.append(("`", quote))
            quote = None
        elif quote == '"':
            quote = None if c == '"' else quote
        elif c in "'\"":
            quote = c
        elif stack:
            if c == "(":
                stack.append((")", None))
        elif c == "#" and (not prev or prev.isspace()):
            while i < len(text) and text[i] != "\n":
                i += 1
            continue
        elif text.startswith("<<<", i):
            cur.append("<<<")
            i += 3
            continue
        elif HEREDOC_RE.match(text, i):
            m = HEREDOC_RE.match(text, i)
            heredocs.append((m.group(3), m.group(1) == "-"))
            cur.append(m.group(0))
            i = m.end()
            continue
        elif c == "\n":
            flush("\n")
            i += 1
            for delim, tabs in heredocs:  # skip each body, up to its delimiter line
                while i < len(text):
                    end = text.find("\n", i)
                    end = len(text) if end < 0 else end
                    line, i = text[i:end], end + 1
                    if (line.lstrip("\t") if tabs else line) == delim:
                        break
            heredocs = []
            continue
        elif two in ("&&", "||"):
            flush(two)
            i += 2
            continue
        elif c == ";" or c == "|" and prev != ">" or c == "&" and prev not in ("<", ">") and two != "&>":
            flush("|" if c == "|" else c)
            i += 2 if two == "|&" else 1
            continue
        elif c == "(" and not "".join(cur).strip():
            opens, group, i = opens + 1, group + 1, i + 1
            continue
        elif c == ")" and group:
            closes, group, i = closes + 1, group - 1, i + 1
            continue
        cur.append(c)
        i += 1
    flush(";")
    return parts


def words(segment):
    """The words of a simple command; a `$(...)`, backtick or `${...}` word split by spaces is joined again."""
    try:
        toks = shlex.split(segment)
    except ValueError:
        toks = segment.split()
    out = []
    for tok in toks:
        last = out[-1] if out else ""
        if ("$(" in last and last.count("(") > last.count(")") or "${" in last and last.count("{") > last.count("}")
                or last.count("`") % 2):
            out[-1] += " " + tok
        else:
            out.append(tok)
    return out


def unwrap(toks):
    """Peel shell keywords, VAR= assignments and the fixed wrappers off a simple command; returns the command words.
    xargs appends one argument the guard cannot resolve (unless it has -I)."""
    while toks:
        head = toks[0]
        if head in ("for", "select") or head == "command" and toks[1:2] in (["-v"], ["-V"]):
            return []
        if head in KEYWORDS or ASSIGN_RE.match(head):
            toks = toks[1:]
            continue
        if head not in WRAPPERS:
            return toks
        i, replace = 1, False
        while i < len(toks) and toks[i].startswith("-") and toks[i] != "-":
            opt, i = toks[i], i + 1
            if opt == "--":
                break
            replace = replace or opt.startswith("-I")
            i += opt in WRAPPERS[head]
        i += head == "timeout"  # the duration
        toks = toks[i:] + ([XARGS] if head == "xargs" and not replace and toks[i:] else [])
    return toks


def nested_text(toks):
    """The text of `sh -c T` (also -lc, -ec) or `eval W...` when it holds no variable or substitution, else None."""
    prog = os.path.basename(toks[0])
    text = None
    if prog == "eval":
        text = " ".join(toks[1:])
    elif prog in SHELLS:
        i = 1
        while i < len(toks) and toks[i][:1] in "-+" and toks[i] not in ("-", "--"):
            if toks[i][:1] == "-" and not toks[i].startswith("--") and "c" in toks[i]:
                text = toks[i + 1] if i + 1 < len(toks) else None
                break
            i += 1
    return text if text is not None and not set("$`") & set(text) else None


def gh_merge(args, bases):
    """Why a gh command (args after `gh`) merges a PR or writes a base branch on the server, else None:
    `pr merge`, `api` with a REST merge endpoint or a write of a ref in `bases` (non-GET), a GraphQL merge / ref
    mutation."""
    opts, pos, i = [], [], 0
    while i < len(args):
        arg, i = args[i], i + 1
        if arg.startswith("-") and len(arg) > 1:
            if not arg.startswith("--") and len(arg) > 2 and arg[:2] in GH_VALUE_OPTS:
                name, value = arg[:2], arg[2:]  # -XPUT, -fkey=value
            else:
                name, eq, value = arg.partition("=")
                if name in GH_VALUE_OPTS and not eq:
                    value, i = (args[i] if i < len(args) else ""), i + 1
            opts.append((name, value))
        else:
            pos.append(arg)
    if pos[:2] == ["pr", "merge"]:
        return "merging PRs is a human action."
    if pos[:1] != ["api"] or len(pos) < 2:
        return None
    if pos[1] == "graphql":
        if any(MUTATION_RE.search(a) for a in args):
            return "a GraphQL mutation that merges a PR or writes a branch: merging PRs is a human action."
        return None
    fields = [v for n, v in opts if n in ("-f", "--raw-field", "-F", "--field")]
    methods = [v.upper() for n, v in opts if n in ("-X", "--method")]
    method = methods[-1] if methods else "POST" if fields or any(n == "--input" for n, _ in opts) else "GET"
    if method == "GET":
        return None
    path = re.sub(r"\{(owner|repo|branch)\}", "x", pos[1].split("?")[0])
    if MERGE_PATH_RE.search(path):
        return "a REST call that merges on the server: merging PRs is a human action."
    ref = REF_PATH_RE.search(path)
    if ref and ref.group(2) in bases:
        base = ref.group(2)
        return f"a REST call that writes the base branch `{base}` on the server — changes reach `{base}` only through " \
               f"a reviewed PR."
    return None


def git_invocation(toks):
    """Return (global options, subcommand, args) for a git command, else None (also when shell syntax hides the
    subcommand)."""
    if not toks or os.path.basename(toks[0]) != "git":
        return None
    i = 1
    while i < len(toks) and toks[i].startswith("-"):
        i += 2 if toks[i] in GIT_VALUE_OPTS else 1
    if i >= len(toks) or SHELL_META & set(toks[i]):
        return None
    return toks[1:i], toks[i], toks[i + 1:]


def git_out(cwd, global_opts, *args):
    """stdout of `git <global_opts> <args>` run in cwd, "" when it fails (no repo there: the checked command cannot
    run either). A timeout blocks: the answer is unknown, and "" would count as "not the base branch"."""
    try:
        out = subprocess.run(["git", *global_opts, *args], cwd=cwd, capture_output=True, text=True, timeout=5)
    except subprocess.TimeoutExpired:
        block(f"`git {' '.join(args)}` did not answer in 5 s, so the guard cannot tell whether the command moves the "
              f"base branch.")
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
        return UNRESOLVED
    if not ref or "*" in ref:
        return ALL
    return head_name(ref)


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
    force-updates or deletes. ALL stands for any branch, UNRESOLVED for a target the guard cannot resolve."""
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
    """The local branch a ref names: refs/heads/x and heads/x -> x; "" (not the base) for shell syntax."""
    if SHELL_META & set(ref):
        return ""
    for prefix in ("refs/heads/", "heads/"):
        if ref.startswith(prefix):
            return ref[len(prefix):]
    return ref


def is_base_upstream(ref, base, remotes):
    """True when ref names the base branch's own upstream: @{u}, <base>@{upstream}, <remote>/<base>, FETCH_HEAD."""
    if ref in ("@{u}", "@{upstream}", f"{base}@{{u}}", f"{base}@{{upstream}}", "FETCH_HEAD"):
        return True
    for prefix in ("refs/remotes/", "remotes/", ""):
        if ref.startswith(prefix):
            remote, _, name = ref[len(prefix):].partition("/")
            return name == base and remote in remotes()
    return False


def moved_branches(sub, args, branch, base, git, where):
    """The local branches a git command moves to new content. `branch` is the checked-out branch ("" when detached,
    unknown or no repo), `where` the directory git runs in."""
    opts, pos, rest = parse_args(sub, args)
    cache = []
    remotes = lambda: cache or cache.extend(git("remote").split()) or cache
    upstream = lambda ref: is_base_upstream(ref, base, remotes)
    unborn = lambda: not git("rev-parse", "-q", "--verify", "HEAD")

    def created(name, start):
        """A branch created or force-created at start (None = HEAD) moves it, unless start is the base's upstream
        or the repo has no commit yet."""
        if start is None and unborn() or start is not None and upstream(start):
            return set()
        return {head_name(name)}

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
    if sub == "pull":
        synced = lambda spec: pos[0] in remotes() and head_name(spec.lstrip("+").partition(":")[0]) == base
        return {branch} if any(not synced(spec) for spec in pos[1:]) else set()
    if sub == "branch":
        if opts.keys() & {"-m", "-M", "-c", "-C", "--move", "--copy"}:
            return {head_name(pos[-1])} if pos else set()
        if not pos or opts.keys() & BRANCH_NOT_CREATE:
            return set()
        return created(pos[0], pos[1] if len(pos) > 1 else None)
    if sub in ("checkout", "switch"):
        if "--orphan" in opts:
            return {head_name(opts["--orphan"])}
        new = [opts[o] for o in ("-b", "-B", "-c", "-C", "--create", "--force-create") if o in opts]
        return created(new[0], pos[0] if pos else None) if new else set()
    if sub == "stash":  # `stash branch <name>` creates name at the stash's parent
        return {head_name(pos[1])} if pos[:1] == ["branch"] and len(pos) > 1 else set()
    return set()


def track_branch(state, key, where, sub, args, branch, git):
    """Record in state["heads"] the branch a switch / checkout / stash branch leaves checked out."""
    opts, pos, rest = parse_args(sub, args)
    if sub == "stash":
        if pos[:1] != ["branch"] or len(pos) < 2:
            return
        new = pos[1]
    elif sub in ("switch", "checkout"):
        created = [opts[o] for o in ("-c", "-C", "-b", "-B", "--create", "--force-create", "--orphan") if o in opts]
        if opts.keys() & {"-p", "--patch", "--pathspec-from-file"}:
            return  # files only
        if created:
            new = created[0]
        elif opts.keys() & {"--detach", "-d"}:
            new = ""
        elif rest or len(pos) != 1:
            return  # `checkout <ref> -- <paths>`, `checkout <ref> <path>`: files only
        elif sub == "checkout" and os.path.exists(os.path.join(where, pos[0])) \
                and not git("rev-parse", "-q", "--verify", f"refs/heads/{pos[0]}"):
            return  # `checkout <path>`: an existing path that is not a branch, as git decides
        elif pos[0] == "-":
            new = state["prev"].get(key) or git("rev-parse", "--abbrev-ref", "@{-1}")
        else:
            new = pos[0]
    else:
        return
    state["prev"][key] = branch
    state["heads"][key] = head_name(new)


def change_dir(state, toks):
    """Apply `cd [dir]`; a dir with shell syntax (or relative to an unknown one) makes cwd None: not a repo."""
    args = [t for t in toks[1:] if not t.startswith("-") or t == "-"]
    target = os.path.expanduser(args[0] if args else "~")
    if SHELL_META & set(target) or state["cwd"] is None and not os.path.isabs(target):
        state["cwd"] = None
    else:
        state["cwd"] = os.path.normpath(os.path.join(state["cwd"] or "", target))


def repo_dir(cwd, global_opts):
    """The directory git works in after -C; None when it, --git-dir or --work-tree has shell syntax."""
    where, i = cwd, 0
    while i < len(global_opts) and where is not None:
        opt, value = global_opts[i], None
        if opt in ("-C", "--git-dir", "--work-tree", "-c"):
            value, i = (global_opts[i + 1] if i + 1 < len(global_opts) else ""), i + 1
        elif opt.startswith(("--git-dir=", "--work-tree=")):
            value = opt.partition("=")[2]
        if value is not None and opt != "-c":
            where = None if SHELL_META & set(value) else \
                os.path.join(where, os.path.expanduser(value)) if opt == "-C" else where
        i += 1
    return where and os.path.normpath(where)


def in_work_dir(where, project_dir, cfg):
    """True when where is inside project_dir/tasks or notes, or inside their realpath targets (symlinks), or inside
    the team repo (ADR 0031: only tasks.py runs git there)."""
    real = os.path.realpath(where)
    team = cfg.get("team")
    for d in ("tasks", "notes") + ((team.get("path") or "team",) if isinstance(team, dict) else ()):
        root = os.path.realpath(os.path.join(project_dir, d))
        if real == root or real.startswith(root + os.sep):
            return True
    return False


def in_sandbox(where, project_dir):
    """True when where resolves (realpath) below project_dir/tasks/<task>/tmp/: a throwaway repo's place, not tmp/."""
    rel = os.path.relpath(os.path.realpath(where), os.path.realpath(os.path.join(project_dir, "tasks")))
    parts = rel.split(os.sep)
    return len(parts) > 2 and parts[0] != ".." and parts[1] == "tmp"


def resolve_alias(sub, args, git):
    """Expand git aliases from the config (also `-c alias.x=...`) until a command the guard handles; a shell alias
    (`!...`) is not followed."""
    seen = set()
    while sub not in HANDLED and sub not in seen:
        seen.add(sub)
        value = git("config", "--get", f"alias.{sub}")
        if not value or value.startswith("!"):
            break
        expanded = words(value)
        sub, args = expanded[0], expanded[1:] + args
    return sub, args


def hooks_path_set(global_opts):
    """True when core.hooksPath is set by -c or --config-env."""
    return any("core.hookspath" in o.lower() for o in global_opts)


def hooks_off(global_opts, args):
    """True when a `git push` skips the pre-push hook: --no-verify (or a prefix git accepts) or a hooks path."""
    return "no-verify" in parse_push(args)[0] or hooks_path_set(global_opts)


def hooks_path_write(args):
    """True when a `git config` command sets or unsets core.hooksPath."""
    opts, pos, _ = parse_args("config", args)
    action = pos[0] if pos[:1] in (["set"], ["unset"], ["get"]) else None
    pos = pos[1:] if action else pos
    written = action in ("set", "unset") or opts.keys() & {"--unset", "--unset-all", "--add", "--replace-all"} \
        or not action and len(pos) > 1 and not opts.keys() & {"--get", "--get-all", "--get-regexp"}
    return bool(written and pos[:1] and pos[0].lower() == "core.hookspath")


def base_branch(cfg, repo=None):
    """angon.tasks.store.base_branch, repeated here: a guard imports only its own module (tests/test_entry_scripts)."""
    entry = next((r for r in cfg.get("repos", []) if r["name"] == repo), {})
    return entry.get("base_branch") or cfg.get("conventions", {}).get("base_branch") or "main"


def git_root(project_dir, path):
    """angon.tasks.store.git_root, repeated here (a guard imports only its own module), as a realpath: the nearest
    dir from `path` up to project_dir (exclusive) with a `.git` entry, else `path` itself."""
    segs = os.path.normpath(path).split(os.sep)
    for n in range(len(segs), 0, -1):
        if os.path.exists(os.path.join(project_dir, *segs[:n], ".git")):
            return os.path.realpath(os.path.join(project_dir, *segs[:n]))
    return os.path.realpath(os.path.join(project_dir, path))


def root_repos(cfg, project_dir, git):
    """The configured repos of the git repo a command runs in: those whose git root is its main checkout (the parent
    of the common git dir, so a worktree slot counts as its root), several for monorepo parts; [] for an unconfigured
    repo, also one that holds configured repos with their own git root (Opus review R6, task #0253)."""
    common = git("rev-parse", "--path-format=absolute", "--git-common-dir")
    if not common:
        return []
    top = os.path.dirname(os.path.realpath(common))
    return [r for r in cfg.get("repos", []) if git_root(project_dir, r.get("path", r["name"])) == top]


def repo_base(cfg, repos):
    """The base branch of root_repos (parts of one root share it: config load checks it), else the project base."""
    return base_branch(cfg, repos[0]["name"]) if repos else base_branch(cfg)


def is_trunk_repo(repos):
    """True when every repo of root_repos is a trunk repo (a root with any task-branch part stays guarded)."""
    return bool(repos) and all(r.get("workflow") == "trunk" for r in repos)


ASK_USER = "If the user explicitly wants this, ask them to run it themselves (`! <command>`). Do not work around the guard."


class Blocked(Exception):
    pass


def block(reason, then=ASK_USER):
    raise Blocked(f"git-guard: blocked — {reason} {then}")


def block_move(sub, seg, base):
    if sub == "reset":
        block(f"`git reset` moves the base branch `{base}` to another commit.",
              f"Do not run it yourself and do not work around the guard. Show the user these options and let them "
              f"choose and run one: `! {seg}` (this command), `! git reset --hard origin/{base}` (drop the local "
              f"commits on `{base}`), `! git switch -c <branch>` (keep them on a task branch first).")
    if sub in COMMIT_SUBS:
        block(f"`git {sub}` on the base branch `{base}` — work happens on a task branch. Create it first: "
              f"`git switch -c <branch>` keeps your changes.")
    block(f"`git {sub}` moves the base branch `{base}` — changes reach `{base}` only through a reviewed PR.")


def check_git(state, seg, toks, cfg, project_dir):
    """Check one git command in the current state of the line (raises Blocked) and record a branch it checks out."""
    inv = git_invocation(toks)
    if not inv:
        return
    global_opts, sub, args = inv
    cwd = state["cwd"]
    where = repo_dir(cwd, global_opts)
    git = lambda *a: git_out(cwd, global_opts, *a) if cwd else ""
    if where and in_sandbox(where, project_dir):
        top = git("rev-parse", "--show-toplevel")
        if sub == "init" or not top or in_sandbox(top, project_dir):
            # a throwaway repo of its own under tasks/<task>/tmp/; with no .git there, git is on the hub repo.
            # It has no pre-push hook, so a push from it is never exempt (Opus review R1, task #0245).
            if resolve_alias(sub, args, git)[0] in ("push", "send-pack", "http-push"):
                block("a push from a throwaway repo under tasks/<task>/tmp/ — it has no pre-push hook, and its "
                      "remote may be a real one. Push from the repo itself (`git -C <repo> push`).",
                      "Do not work around the guard.")
            return
    if where and in_work_dir(where, project_dir, cfg):
        team = f" or the team repo {cfg['team'].get('path') or 'team'}/ (only tasks.py syncs it)" \
            if isinstance(cfg.get("team"), dict) else ""
        block(f"git run from tasks/ or notes/{team} — these are not repos you work in (with a hub layout they are "
              f"inside the hub repo). Run git from project_dir as `git -C <repo> ...`.", "Do not work around the guard.")
    sub, args = resolve_alias(sub, args, git)
    if sub in ("send-pack", "http-push"):
        block(f"`git {sub}` pushes without the pre-push hook (layer L2) that guards the base branch. Use `git push`.")
    if sub == "config":
        if hooks_path_write(args):
            block("`git config core.hooksPath` moves the git hooks away, and with them the pre-push hook (layer L2) "
                  "that guards the base branch.")
        return
    no_verify = sub == "commit" and parse_args("commit", args)[0].keys() & {"--no-verify", "-n"}
    if sub == "commit" and (no_verify or hooks_path_set(global_opts)):
        block("`git commit --no-verify` or a `core.hooksPath` override switches off the commit-msg hook that checks "
              "the commit subject format. Commit without it and fix the subject if the hook rejects it.")
    if where is None or sub not in HANDLED:
        return  # a repo the guard cannot resolve passes (L2 still checks a push)
    key = git("rev-parse", "--absolute-git-dir") or where
    repos = root_repos(cfg, project_dir, git)
    base = repo_base(cfg, repos)
    branch = state["heads"][key] if key in state["heads"] else current_branch(cwd, global_opts) or ""
    trunk = is_trunk_repo(repos)
    if sub == "push":
        targets, rewrites = push_targets(args, branch or None, git)
        if not targets & {base, ALL, UNRESOLVED} or trunk and not rewrites & {base, ALL}:
            return
        if trunk:
            block(f"force-push or deletion of the base branch `{base}` (trunk repo: plain pushes only).")
        if hooks_off(global_opts, args):
            block("`git push --no-verify` or a `core.hooksPath` override switches off the pre-push hook (layer L2) "
                  "that guards the base branch, and this push may reach it. Push without it.")
        if targets & {base, ALL}:
            block(f"`git push` that updates or deletes the base branch `{base}` — changes reach `{base}` only through "
                  f"a reviewed PR.")
        return  # an unresolved target is left to L2
    if base in moved_branches(sub, args, branch, base, git, where) and not trunk:
        block_move(sub, seg, base)
    track_branch(state, key, where, sub, args, branch, git)


def run_line(state, text, cfg, project_dir, nested=False):
    """Check a command line segment by segment in one state (raises Blocked); returns the state after it. `cd`,
    `switch` and `checkout` count for every later segment, except the one right after `||`; `( ... )` restores the
    state it was opened in. Literal nested text (`bash -c`, `eval`) runs once, on a copy of the state."""
    saved, before = [], state
    for op, seg, opens, closes in split_line(text):
        if op == "||":
            state = copy.deepcopy(before)
        saved += [copy.deepcopy(state) for _ in range(opens)]
        before = copy.deepcopy(state)
        toks = unwrap(words(seg))
        if toks[:1] == ["cd"]:
            change_dir(state, toks)
        elif toks:
            inner = None if nested else nested_text(toks)
            if inner is not None:
                run_line(copy.deepcopy(state), inner, cfg, project_dir, nested=True)
            elif os.path.basename(toks[0]) == "gh":
                reason = gh_merge(toks[1:], {base_branch(cfg, r["name"]) for r in cfg.get("repos", [])}
                                  | {base_branch(cfg)})
                if reason:
                    block(reason)
            else:
                check_git(state, seg, toks, cfg, project_dir)
        for _ in range(min(closes, len(saved))):
            state = saved.pop()
    return state


def check(command, cwd, cfg, project_dir):
    end = run_line({"cwd": cwd, "heads": {}, "prev": {}}, command, cfg, project_dir)
    if cfg.get("git_guard", {}).get("hide_attribution", True) and re.search(r"\bgit\b[^\n]*\bcommit\b", command):
        message = command
        m = re.search(r"(?:-F|--file)[ =](\S+)", command)
        if m:
            path = os.path.join(end["cwd"] or cwd, m.group(1).strip("'\""))
            try:
                with open(path) as f:
                    message += "\n" + f.read()
            except OSError:
                pass
        if COAUTHOR_RE.search(message):
            block("commit message carries a Claude/Anthropic Co-Authored-By trailer; this project's commits "
                  "carry no AI attribution. Remove the trailer.")


def run():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return
    if event.get("tool_name") != "Bash":
        return
    project_dir = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd()
    try:
        check((event.get("tool_input") or {}).get("command") or "", event.get("cwd") or project_dir,
              load_config(project_dir), project_dir)
    except Blocked as b:
        print(b, file=sys.stderr)
        sys.exit(2)


def main():
    try:
        run()
    except Exception as e:  # exit 1 would let the command through: fail closed
        print(f"git-guard: crashed ({type(e).__name__}: {e}) — blocked to be safe; if the command is fine, "
              "run it yourself with `! <command>`.", file=sys.stderr)
        return 2
