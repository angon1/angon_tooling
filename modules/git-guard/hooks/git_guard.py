#!/usr/bin/env python3
"""PreToolUse hook (Bash): enforce git rules that must not depend on the model remembering them.

Blocks (exit 2, reason on stderr):
  - a PR merge: `gh pr merge` in any spelling, a gh alias for it, `gh api` REST / GraphQL merges and server-side
    writes of the base branch ref, or a `gh api` write the guard cannot read
  - switching off the pre-push hook: `git push --no-verify`, a `core.hooksPath` override or write, `send-pack`
  Commands are also found behind shell keywords, `VAR=` prefixes and wrappers (env, time, xargs, ...), inside
  `sh -c`, a shell's heredoc / here-string / echo pipe, `eval`, `trap`, `find -exec`, `git rebase -x` and git
  shell aliases; a command word the guard cannot read counts as git (blocked on the base). A `cd` inside
  `( ... )` or a substitution stays there.
  - a command that moves the local base branch in a repo that takes task branches: on the checked-out base
    (also when an earlier `switch`/`checkout`/`cd`/`pushd` in the same line got there) merge, pull of another
    branch, rebase, cherry-pick, revert, am, commit, reset to another commit; from any branch `branch -f/-m/-c`,
    `checkout -B`, `switch -C`, `worktree add -B`, `update-ref` and `fetch src:base` naming it; and such a command
    when the branch, repo or git subcommand cannot be resolved. A `switch`/`cd` that may have failed (before `;`,
    `||`, `|`, `&`) leaves both branches possible; quotes, comments and heredoc bodies are not commands. Syncing
    the base with its own upstream (`@{u}`, `<remote>/<base>`) is allowed; a `workflow: trunk` repo is exempt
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
    "checkout": {"-b", "-B", "--orphan", "--pathspec-from-file"},
    "switch": {"-c", "-C", "--create", "--force-create", "--orphan"},
    "worktree": {"-b", "-B", "--reason"},
    "config": {"-f", "--file", "--blob", "--type", "--default", "--comment"},
}
HANDLED = {"push", "merge", "pull", "fetch", "rebase", "cherry-pick", "revert", "am", "commit", "reset", "branch",
           "checkout", "switch", "worktree", "update-ref", "symbolic-ref", "subtree", "filter-branch", "stash", "config",
           "submodule", "bisect", "send-pack", "http-push"}
ASSIGN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
# shell words in front of a command that do not run anything themselves
KEYWORDS = {"!", "{", "}", "if", "then", "else", "elif", "do", "while", "until", "fi", "done", "esac"}
# commands that run the command after them, with their options that take a value
WRAPPERS = {
    "command": set(), "builtin": set(), "coproc": set(), "busybox": set(), "nohup": set(), "setsid": set(), "exec": {"-a"}, "time": {"-f", "--format", "-o", "--output"},
    "env": {"-u", "--unset", "-C", "--chdir", "-S", "--split-string"}, "nice": {"-n", "--adjustment"},
    "timeout": {"-s", "--signal", "-k", "--kill-after"}, "stdbuf": {"-i", "-o", "-e", "--input", "--output", "--error"},
    "sudo": {"-u", "-g", "-h", "-p", "-C", "-D", "-r", "-t", "-U", "--user", "--group"}, "doas": {"-u", "-C"},
    "flock": {"-w", "--timeout", "-E", "--conflict-exit-code"}, "ionice": {"-c", "-n", "-p"},
    "xargs": {"-a", "--arg-file", "-d", "--delimiter", "-E", "-I", "-L", "-n", "--max-args", "-P", "--max-procs",
              "-s", "--max-chars", "--process-slot-var"},
}
WRAPPER_ARGS = {"timeout": 1, "flock": 1}  # positionals before the command (duration, lock file)
SHELLS = {"sh", "bash", "dash", "zsh", "ksh"}
XARGS = "$XARGS"  # stands for the arguments xargs / find -exec add: shell syntax, so it never resolves
MAX_DEPTH = 5
GH_VALUE_OPTS = {"-R", "--repo", "--hostname", "-X", "--method", "-f", "--raw-field", "-F", "--field", "-H", "--header",
                 "--input", "-q", "--jq", "-t", "--template", "--cache", "-p", "--preview"}
GH_COMMANDS = {"alias", "api", "attestation", "auth", "browse", "cache", "codespace", "completion", "config", "copilot",
               "extension", "gist", "gpg-key", "help", "issue", "label", "org", "pr", "project", "release", "repo",
               "ruleset", "run", "search", "secret", "ssh-key", "status", "variable", "workflow"}
# REST endpoints that merge on the server; GraphQL mutations that merge or write a branch ref
MERGE_PATH_RE = re.compile(r"(^|/)repos/[^/]+/[^/]+/(pulls/[^/]+/merge|merges)/?$")
REF_PATH_RE = re.compile(r"(^|/)repos/[^/]+/[^/]+/git/refs/heads/(.+?)/?$")
CONTENTS_PATH_RE = re.compile(r"(^|/)repos/[^/]+/[^/]+/contents(/|$)")
PROTECTION_PATH_RE = re.compile(r"(^|/)repos/[^/]+/[^/]+/branches/([^/]+)/protection(/|$)")
EXPORTS = {"export", "declare", "typeset", "readonly", "local"}
STDIN = "$STDIN"  # stands for stdin the guard cannot read (a pipe from a program): shell syntax, never resolves
MUTATION_RE = re.compile(r"\b(mergePullRequest|enablePullRequestAutoMerge|mergeBranch|updateRefs?|deleteRef)\b")
EXPANSION_RE = re.compile(r"^(\$\w+|\$\{.*\}|\$\(.*\)|`.*`)$")  # a value that is only a variable or substitution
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


def split_line(s, i=0, close=None, mode=None):
    """Split shell text into [(operator before, simple command)] on && || ; | & and newlines, the way the shell
    reads it: quotes (also `$'...'`) and backslashes keep separators, `#` at a word start comments out the rest of the
    line, heredoc bodies are skipped, line continuations are joined, the & of a redirection (2>&1, &>, >&) does not
    split. The commands of a `$(...)`, backtick, `<(...)` or `>(...)` substitution come before the command that holds
    it, also inside `${...}` and an unquoted heredoc body. mode "word" (a `${...}`) and "body" (a heredoc body, where
    quotes are plain text) only collect substitutions. Returns (parts, index after `close`)."""
    parts, cur, inner, op, quote, depth, heredocs = [], [], [], ";", None, 0, []

    def flush(next_op):
        nonlocal cur, inner, op
        text = "".join(cur).strip()
        if text:
            parts.extend([(op, inner[0][1])] + inner[1:] if inner else [])  # a substitution runs when its command does
            parts.append((op, text))
            op = next_op
        elif next_op != "\n":  # `a &&` + newline + `b`: the newline does not end the and-or list
            op = next_op
        cur, inner = [], []

    while i < len(s):
        c, nxt, prev = s[i], s[i + 1:i + 2], (cur[-1][-1:] if cur else "")
        if quote == "'":
            quote = None if c == "'" else quote
            cur.append(c)
            i += 1
        elif quote == "$'":  # ANSI-C quoting: a backslash escapes the quote
            quote = None if c == "'" else quote
            cur.append(s[i:i + 2] if c == "\\" else c)
            i += 2 if c == "\\" else 1
        elif c == "\\":
            if nxt != "\n":
                cur.append(s[i:i + 2])
            i += 2
        elif c == "$" and nxt == "(" or c in "<>" and nxt == "(" and not (quote or mode) or c == "`" and close != "`":
            start = i + (1 if c == "`" else 2)
            sub, i = split_line(s, start, "`" if c == "`" else ")")
            inner += subshell(sub)
            cur.append(s[start - (1 if c == "`" else 2):i])
        elif c == "$" and nxt == "{":
            sub, end = split_line(s, i + 2, "}", "word")
            inner += sub
            cur.append(s[i:end])
            i = end
        elif mode == "body":
            cur.append(c)
            i += 1
        elif c == "$" and nxt == "'" and quote is None:
            quote = "$'"
            cur.append("$'")
            i += 2
        elif quote == '"':
            quote = None if c == '"' else quote
            cur.append(c)
            i += 1
        elif c in "'\"":
            quote = c
            cur.append(c)
            i += 1
        elif c == close and (c != ")" or depth == 0):
            if mode:
                return inner, i + 1
            flush(";")
            return parts, i + 1
        elif mode:
            cur.append(c)
            i += 1
        elif c == "#" and (not prev or prev.isspace()):
            while i < len(s) and s[i] != "\n":
                i += 1
        elif c == "<" and s[i:i + 3] == "<<<":
            cur.append("<<<")
            i += 3
        elif c == "<" and nxt == "<":
            tabs = s[i + 2:i + 3] == "-"
            j = i + 2 + tabs
            while j < len(s) and s[j] in " \t":
                j += 1
            delim, q, k = [], None, j  # the delimiter is a shell word: quotes and backslashes are removed
            while k < len(s) and (q or not (s[k].isspace() or s[k] in ";|&<>()")):
                if q and s[k] == q or not q and s[k] in "'\"":
                    q = None if q else s[k]
                elif s[k] == "\\" and q != "'":
                    k += 1
                    delim.append(s[k:k + 1])
                else:
                    delim.append(s[k])
                k += 1
            if k > j:
                heredocs.append(("".join(delim), tabs, any(ch in "'\"\\" for ch in s[j:k]), s[i:k]))
            cur.append(s[i:k])
            i = k
        elif c == "\n":
            flush("\n")
            i += 1
            for delim, tabs, quoted, op_text in heredocs:  # skip the bodies, line by line, up to each delimiter
                body = last = i
                while i < len(s):
                    end = s.find("\n", i)
                    end = len(s) if end < 0 else end
                    last, (line, i) = i, (s[i:end], end + 1)
                    if (line.lstrip("\t") if tabs else line) == delim:
                        break
                    last = i
                # the command gets the body as a here-string, so a shell reading its stdin can run it
                at = next((n for n, (_, text) in enumerate(parts) if op_text in text), None)
                if at is not None:
                    parts[at] = (parts[at][0], parts[at][1].replace(op_text, "<<< " + shlex.quote(s[body:last]), 1))
                sub = [] if quoted else split_line(s[body:i], 0, None, "body")[0]
                if sub and parts:  # an unquoted body runs its substitutions, before the command that reads it
                    parts[-1:-1] = [(parts[-1][0], sub[0][1])] + sub[1:]
            heredocs = []
        elif c == "&" and nxt == "&" or c == "|" and nxt == "|":
            flush(c + nxt)
            i += 2
        elif c == ";" or c == "|" and prev != ">" or c == "&" and prev not in ("<", ">") and nxt != ">":
            flush("|" if c == "|" else c)
            i += 2 if c == "|" and nxt == "&" else 1
        else:
            depth += (c == "(") - (c == ")")
            cur.append(c)
            i += 1
    if mode:
        return inner, i
    flush(";")
    return parts, i


def subshell(parts):
    """Mark the commands of a substitution as one subshell: `(` before the first, `)` after the last."""
    if not parts:
        return parts
    parts = [(parts[0][0], "(" + parts[0][1])] + parts[1:]
    return parts[:-1] + [(parts[-1][0], parts[-1][1] + ")")]


def segments(command):
    """[(operator before, simple command, subshells it opens, subshells it closes)] of a shell command line; the
    parentheses of a subshell are dropped (a trailing `)` closes one only when the command does not balance it)."""
    out = []
    for op, s in split_line(command)[0]:
        text = s.strip().lstrip("(").strip()
        opens = len(s.strip()) - len(s.strip().lstrip("("))
        closes = min(len(text) - len(text.rstrip(")")), max(0, text.count(")") - text.count("(")))
        text = text[:len(text) - closes].strip()
        if text or opens or closes:
            out.append((op, text, opens, closes))
    return out


def tokens(segment):
    """The words of a simple command; a `$(...)`, backtick or `${...}` word split by spaces is joined again."""
    try:
        toks = shlex.split(segment)
    except ValueError:
        toks = segment.split()
    out = []
    for tok in toks:
        if out and open_word(out[-1]):
            out[-1] += " " + tok
        else:
            out.append(tok)
    return out


def open_word(word):
    return ("$(" in word and word.count("(") > word.count(")") or "${" in word and word.count("{") > word.count("}")
            or word.count("`") % 2 == 1)


def expand_braces(word):
    """`{a,b,c}` (a comma list with no other shell syntax) -> [a, b, c]; else [word]."""
    m = re.fullmatch(r"\{([^{}$`'\"\s]*,[^{}$`'\"\s]*)\}", word)
    return m.group(1).split(",") if m else [word]


def unwrap(toks):
    """Peel shell keywords, `case` patterns, VAR= assignments and wrappers (env, xargs, timeout, ...) off a simple
    command. Returns (assignments, command words, directory of `env -C` or None); after xargs one unresolvable
    argument is added, `env -S` words are split."""
    assigns, chdir = {}, None
    while toks:
        head = toks[0]
        if head in KEYWORDS:
            toks = toks[1:]
        elif head in ("for", "select"):
            toks = []
        elif head == "case":  # `case x in pattern) cmd`
            pattern = [i for i, t in enumerate(toks) if t.endswith(")")]
            toks = toks[pattern[0] + 1:] if pattern else []
        elif head == "function":
            toks = toks[2:]
        elif head.endswith("()") or head.endswith(")") and "(" not in head:  # `f() {`, a case pattern `x) cmd`
            toks = toks[1:]
        elif ASSIGN_RE.match(head):
            name, _, value = head.partition("=")
            assigns[name] = value
            toks = toks[1:]
        elif head in WRAPPERS:
            takes, i, replace = WRAPPERS[head], 1, None
            if head == "command" and toks[1:2] in (["-v"], ["-V"]):
                return assigns, [], chdir  # a lookup, nothing runs
            while i < len(toks) and toks[i].startswith("-") and toks[i] != "-":
                opt, i = toks[i], i + 1
                if opt == "--":
                    break
                if opt in takes:
                    value, i = (toks[i] if i < len(toks) else ""), i + 1
                    if head == "env" and opt in ("-C", "--chdir"):
                        chdir = value
                    elif head == "env" and opt in ("-S", "--split-string"):
                        toks = toks[:i] + tokens(value) + toks[i:]
                    elif head == "xargs" and opt == "-I":
                        replace = value
                elif head == "xargs" and opt.startswith("-I"):
                    replace = opt[2:]
            i += WRAPPER_ARGS.get(head, 0)
            rest = toks[i:]
            if head == "env":
                while rest and ASSIGN_RE.match(rest[0]):
                    name, _, value = rest[0].partition("=")
                    assigns[name] = value
                    rest = rest[1:]
            if head == "xargs":
                rest = [t.replace(replace, XARGS) for t in rest] if replace else (rest or ["echo"]) + [XARGS]
            toks = rest
        else:
            break
    return assigns, toks, chdir


def nested(toks, stdin=None):
    """Shell texts a command runs: `sh -c T` (also -lc, -ec), a shell's stdin (`stdin`: a heredoc, a here-string or
    piped text) when it has no -c text and no script file, `eval ARGS`, `trap T`, `su -c T`, `script -c T`,
    `watch T`, `find ... -exec CMD ;`. Returns (texts, whether they run in a child process)."""
    prog = os.path.basename(toks[0])
    if prog in SHELLS:
        args, i = toks[1:], 0
        command = from_stdin = False
        while i < len(args) and args[i][:1] in "-+" and args[i] not in ("-", "--"):
            short = args[i][:1] == "-" and not args[i].startswith("--")
            command = command or short and "c" in args[i]
            from_stdin = from_stdin or short and "s" in args[i]
            i += 2 if args[i] in ("-o", "+o", "-O", "+O") else 1
        if command:
            return ([args[i]] if i < len(args) else []), True
        if i < len(args) and not from_stdin:
            return [], True  # a script file: not read
        return ([stdin] if stdin is not None else []), True
    if prog in ("su", "script"):  # `su [user] -c T`, `script -qc T [file]`
        for n, tok in enumerate(toks[1:-1], start=1):
            if tok == "--command" or tok[:1] == "-" and not tok.startswith("--") and tok.endswith("c"):
                return [toks[n + 1]], True
            if tok.startswith("--command="):
                return [tok.partition("=")[2]], True
        return [], True
    if prog == "trap":
        args = [t for t in toks[1:] if t not in ("-p", "-l", "--")]
        return ([args[0]] if len(args) > 1 and args[0] != "-" else []), False
    if prog == "eval":
        return [" ".join(toks[1:])], False
    if prog == "watch":
        i = 1
        while i < len(toks) and toks[i].startswith("-"):
            i += 2 if toks[i] in ("-n", "--interval") else 1
        return [" ".join(toks[i:])], True
    if prog == "find":
        texts, cmd = [], None
        for tok in toks[1:]:
            if cmd is not None and tok in (";", "+"):
                texts.append(shlex.join(cmd))
                cmd = None
            elif cmd is not None:
                cmd.append(tok.replace("{}", XARGS))
            elif tok in ("-exec", "-execdir", "-ok", "-okdir"):
                cmd = []
        return texts + ([shlex.join(cmd)] if cmd else []), True
    return [], True


def gh_aliases():
    """name -> expansion of the gh aliases in the gh config file; {} when there is none."""
    home = os.environ.get("GH_CONFIG_DIR") or os.path.join(
        os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "gh")
    try:
        with open(os.path.join(home, "config.yml")) as f:
            lines = f.read().splitlines()
    except OSError:
        return {}
    aliases, inside = {}, False
    for line in lines:
        if not line[:1].isspace():
            inside = line.strip() == "aliases:"
        elif inside and ":" in line:
            name, _, value = line.strip().partition(":")
            aliases[name.strip()] = value.strip().strip("'\"")
    return aliases


def gh_merge(args, here, base, defined=None, stdin=None):
    """Why a gh command (args after `gh`) merges a PR or writes a branch on the server, else None: `pr merge`, an alias
    for it, `api` with a REST merge endpoint or a ref write (non-GET), a GraphQL merge / ref mutation, or a `gh api`
    call it cannot read (a variable endpoint with a non-GET method, a GraphQL query from a variable, stdin or a
    missing file). `defined` holds gh aliases set earlier in the line, `stdin` the text a heredoc gives it."""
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
    if pos[:2] == ["alias", "set"] and re.search(r"\bmerge|mergePullRequest", " ".join(pos[2:])):
        return "a gh alias for a PR merge: merging PRs is a human action."
    if pos and pos[0] not in GH_COMMANDS:
        expansion = (defined or {}).get(pos[0]) or gh_aliases().get(pos[0], "")
        if expansion and not expansion.startswith("!"):
            return gh_merge(tokens(expansion) + args[args.index(pos[0]) + 1:], here, base, defined, stdin)
        if re.search(r"\bmerge|mergePullRequest", expansion):
            return "a gh alias for a PR merge: merging PRs is a human action."
        return None
    if pos[:1] != ["api"] or len(pos) < 2:
        return None
    endpoint = pos[1]
    fields = [v for n, v in opts if n in ("-f", "--raw-field", "-F", "--field")]
    methods = [v.upper() for n, v in opts if n in ("-X", "--method")]
    method = methods[-1] if methods else "POST" if fields or any(n == "--input" for n, _ in opts) else "GET"
    if endpoint == "graphql":
        texts, unreadable = [], False
        sources = [v.partition("=")[2] for v in fields if v.startswith("query=")]
        sources += ["@" + v for n, v in opts if n == "--input"]
        for value in sources:
            if value == "@-" and stdin is not None:
                texts.append(stdin)
            elif value.startswith("@"):
                try:
                    with open(os.path.join(here, value[1:])) as f:
                        texts.append(f.read())
                except (OSError, TypeError):
                    unreadable = True  # stdin (`@-`), a missing file, or no directory
            elif EXPANSION_RE.match(value):
                unreadable = True
            else:
                texts.append(value)
        if any(MUTATION_RE.search(t) for t in texts):
            return "a GraphQL mutation that merges a PR or writes a branch: merging PRs is a human action."
        if unreadable:
            return "the guard cannot read this GraphQL query (a variable, stdin or a missing file). Put the query in " \
                   "the command."
        return None
    if method == "GET":
        return None
    path = re.sub(r"\{(owner|repo|branch)\}", "x", endpoint.split("?")[0])
    if set("$`") & set(path):
        return f"the guard cannot tell which endpoint this `gh api` call ({method}) writes. Spell it out."
    if MERGE_PATH_RE.search(path):
        return "a REST call that merges on the server: merging PRs is a human action."
    ref = REF_PATH_RE.search(path)
    if ref and (ref.group(2) == base or SHELL_META & set(ref.group(2))):
        return f"a REST call that writes the base branch `{base}` on the server — changes reach `{base}` only through " \
               f"a reviewed PR."
    if CONTENTS_PATH_RE.search(path):  # without a branch field, the contents API writes the default branch
        branches = [v.partition("=")[2] for v in fields if v.startswith("branch=")]
        if not branches or branches[-1] == base or set("$`") & set(branches[-1]):
            return f"a REST call that writes a file on the base branch `{base}` on the server (no `branch` field means " \
                   f"the default branch) — changes reach `{base}` only through a reviewed PR. Name a task branch."
    protection = PROTECTION_PATH_RE.search(path)
    if protection and (protection.group(2) == base or set("$`") & set(protection.group(2))):
        return f"a REST call that changes the protection of the base branch `{base}` on the server (layer L3); only " \
               f"the user changes it."
    return None


def git_invocation(toks):
    """Return (global options, subcommand, args) for a git command, else None. The subcommand is UNKNOWN when shell
    syntax hides it (`git $(echo merge)`)."""
    if not toks or os.path.basename(toks[0]) != "git":
        return None
    i = 1
    while i < len(toks) and toks[i].startswith("-"):
        i += 2 if toks[i] in GIT_VALUE_OPTS else 1
    if i >= len(toks):
        return None
    return toks[1:i], UNKNOWN if SHELL_META & set(toks[i]) else toks[i], toks[i + 1:]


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
    if sub == "stash":  # `stash branch <name>` creates name at the stash's parent
        return {written(pos[1])} if pos[:1] == ["branch"] and len(pos) > 1 else set()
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
    """Record in state["heads"] the branch a switch / checkout / symbolic-ref / worktree add / stash branch leaves
    checked out; an unresolvable subcommand leaves it UNKNOWN."""
    opts, pos, rest = parse_args(sub, args)
    if sub == UNKNOWN:
        new = UNKNOWN
    elif sub == "stash":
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


def resolve_alias(sub, args, git, defined):
    """Expand git aliases (`defined` earlier in the line, `-c alias.x=...`, the config files) until a command the
    guard handles. Returns (sub, args, shell text of a `!...` alias or None)."""
    seen = set()
    while sub not in HANDLED and sub not in seen:
        seen.add(sub)
        value = defined.get(sub) or git("config", "--get", f"alias.{sub}")
        if value.startswith("!"):
            return sub, args, " ".join([value[1:]] + [shlex.quote(a) for a in args])
        if not value:
            break
        expanded = tokens(value)
        sub, args = expanded[0], expanded[1:] + args
    return sub, args, None


def hooks_off(global_opts, assigns, args):
    """True when a `git push` may skip the pre-push hook: --no-verify (or a prefix git accepts), core.hooksPath set by
    -c / --config-env or by GIT_CONFIG_PARAMETERS / GIT_CONFIG_KEY_<n>, or a config file the guard does not read
    (`-c include.path=`, GIT_CONFIG_GLOBAL, GIT_CONFIG_SYSTEM)."""
    opts, _ = parse_push(args)
    keys = [o.lower() for o in global_opts]
    return ("no-verify" in opts or hooks_env(assigns) or any("core.hookspath" in k for k in keys)
            or any(re.match(r"(--config-env=)?include(if)?\.", k) for k in keys)
            or bool(assigns.keys() & {"GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM"}))


def hooks_env(assigns):
    """True when GIT_CONFIG_PARAMETERS or GIT_CONFIG_KEY_<n> names core.hooksPath."""
    return any(k.startswith("GIT_CONFIG") and "core.hookspath" in v.lower() for k, v in assigns.items())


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


MAY_HAVE_FAILED = ("An earlier `switch`, `checkout` or `cd` in this line may have failed (it is followed by `;`, `||`, "
                   "`|` or `&`), so the guard counts the branch before it too: join the commands with `&&`.")


class Blocked(Exception):
    pass


def block(reason, then=ASK_USER):
    raise Blocked(f"git-guard: blocked — {reason} {then}")


def block_moves(sub, seg, base, moved, word=False):
    if word:
        block(f"the guard cannot tell which command this is (shell syntax in the command word or the whole command "
              f"text) and it may run git on the base branch `{base}`. Spell the command out.")
    if sub == UNKNOWN:
        block(f"the guard cannot tell which git command this is (shell syntax in the subcommand) and it may run on the "
              f"base branch `{base}`. Spell the subcommand out.")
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


def fork(state):
    return {k: v.copy() if isinstance(v, (dict, list)) else v for k, v in state.items()}


def as_child(states, outer):
    """The states after a child process: it cannot change the directory of the line, only repos and aliases."""
    kept = {k: outer[k] for k in ("cwd", "oldpwd", "dirs", "scopes")}
    return [s for s in (dict(fork(s), **fork(kept)) for s in states) if s != outer]


def run_nested(state, texts, child, base, cfg, project_dir, depth):
    """Run the shell texts a command runs, from the state of the outer line; returns the states they leave."""
    worlds = [(fork(state), None)]
    for text in texts:
        worlds = run_line(worlds, text, base, cfg, project_dir, depth + 1)
    states = [w for w, _ in worlds]
    return as_child(states, state) if child else [s for s in states if s != state]


def run_segment(state, seg, toks, base, cfg, project_dir, depth=0, stdin=None):
    """Check one simple command in one possible state of the line (raises Blocked). `stdin` is the text piped into it
    (STDIN when unreadable). Returns the states after it when the command changes the directory, a checked-out
    branch or an alias ([] when it changes nothing)."""
    here_string = [n for n, t in enumerate(toks) if t.startswith("<<<")]
    if here_string:  # `<<< text` (a heredoc arrives in this form from split_line) is the command's stdin
        n = here_string[-1]
        stdin = toks[n][3:] or (toks[n + 1] if n + 1 < len(toks) else "")
        toks = toks[:n] + toks[n + 1 + (toks[n] == "<<<"):]
    assigns, toks, chdir = unwrap(toks)
    if toks[:1] and toks[0] in EXPORTS:
        assigns = {**assigns, **dict(t.partition("=")[::2] for t in toks[1:] if ASSIGN_RE.match(t))}
    if (not toks or toks[0] in EXPORTS) and hooks_env(assigns):
        block("setting `core.hooksPath` through GIT_CONFIG_* switches off the pre-push hook (layer L2) that guards the "
              "base branch.")
    if not toks:
        return []
    if chdir is None:
        return run_command(state, seg, assigns, toks, base, cfg, project_dir, depth, stdin)
    inner = fork(state)
    change_dir(inner, ["cd", chdir])
    return as_child(run_command(inner, seg, assigns, toks, base, cfg, project_dir, depth, stdin), state)


def run_command(state, seg, assigns, toks, base, cfg, project_dir, depth, stdin=None):
    if toks[0] in ("cd", "pushd", "popd"):
        new = fork(state)
        change_dir(new, toks)
        return [new] if new != state else []
    toks = expand_braces(toks[0]) + toks[1:]
    word = bool(set("$`") & set(toks[0]))  # the command word is a variable or substitution: read it every way
    texts, child = nested(["sh"] + toks[1:], None) if word else nested(toks, stdin)
    after = run_nested(state, texts, child, base, cfg, project_dir, depth) if texts else []
    if word and toks[1:]:  # `$SUDO git push ...`: the words after it may be a command of their own
        more, rest, _ = unwrap(toks[1:])
        if rest:
            after += run_command(state, seg, {**assigns, **more}, rest, base, cfg, project_dir, depth, stdin)
    if word or os.path.basename(toks[0]) == "gh":
        defined = state["aliases"].get("gh", {})
        reason = gh_merge(toks[1:], state["cwd"] if state["cwd"] != UNKNOWN else None, base, defined, stdin)
        if reason:
            block(reason)
        words = [t for t in toks[3:] if not t.startswith("-")]
        if toks[1:3] == ["alias", "set"] and len(words) > 1:  # later commands in the line use it
            new = fork(state)
            new["aliases"]["gh"] = {**defined, words[0]: words[1]}
            after.append(new)
    if word:
        inv = git_invocation(["git"] + toks[1:]) if toks[1:] else ([], UNKNOWN, [])
    else:
        inv = git_invocation(toks)
    if not inv:
        return after
    global_opts, sub, args = inv
    env_opts = {"GIT_DIR": "--git-dir", "GIT_WORK_TREE": "--work-tree"}
    global_opts = [f"{opt}={assigns[name]}" for name, opt in env_opts.items() if name in assigns] + global_opts
    here = state["cwd"]
    git = lambda *a: git_out(here, global_opts, *a) if here != UNKNOWN else ""
    where = git_dir_of(here, global_opts)
    repo_key = lambda: UNKNOWN if where == UNKNOWN else git("rev-parse", "--absolute-git-dir") or where
    if sub != UNKNOWN:
        defined = {**state["aliases"].get("*", {}), **state["aliases"].get(repo_key(), {})} if state["aliases"] else {}
        sub, args, shell = resolve_alias(sub, args, git, defined)
        if shell:  # git runs a shell alias at the top of the work tree
            top = fork(state)
            top["cwd"] = git("rev-parse", "--show-toplevel") or here
            return after + as_child(run_nested(top, [shell], False, base, cfg, project_dir, depth), state)
        if sub not in HANDLED:
            return after
    key = repo_key()
    branch = UNKNOWN if where == UNKNOWN else state["heads"][key] if key in state["heads"] else \
        current_branch(here, global_opts) or ""
    if sub in ("send-pack", "http-push"):
        block(f"`git {sub}` pushes without the pre-push hook (layer L2) that guards the base branch. Use `git push`.")
    if sub == "push" and hooks_off(global_opts, assigns, args):
        block("`git push --no-verify`, a `core.hooksPath` override or a config file the guard does not read "
              "(`include.path`, GIT_CONFIG_GLOBAL, GIT_CONFIG_SYSTEM) may switch off the pre-push hook (layer L2) that "
              "guards the base branch. Push without it.")
    if sub == "config":
        opts, pos, _ = parse_args(sub, args)
        action = pos[0] if pos[:1] in (["set"], ["unset"], ["get"]) else None
        pos = pos[1:] if action else pos
        written = action in ("set", "unset") or opts.keys() & {"--unset", "--unset-all", "--add", "--replace-all"} \
            or not action and len(pos) > 1 and not opts.keys() & {"--get", "--get-all", "--get-regexp"}
        if written and pos[:1] and pos[0].lower() == "core.hookspath":
            block("`git config core.hooksPath` moves the git hooks away, and with them the pre-push hook (layer L2) "
                  "that guards the base branch.")
        return after + define_alias(state, key, args)
    if sub == "rebase" or sub == "bisect" or sub == "submodule":
        texts = git_texts(sub, args)
        if texts:
            inner = fork(state)
            inner["cwd"] = UNKNOWN if sub == "submodule" else here
            after += as_child(run_nested(inner, texts, True, base, cfg, project_dir, depth), state)
    trunk = lambda: where != UNKNOWN and is_trunk_repo(cfg, project_dir, here, global_opts)
    hits = {base, ALL, UNKNOWN}
    if sub == "push" or sub == UNKNOWN and where != UNKNOWN:  # an unresolvable subcommand may be a push
        if where == UNKNOWN:
            block_moves(sub, seg, base, {UNKNOWN})
        targets, rewrites = push_targets(args, branch or None, git)
        if targets & hits:
            if not trunk():
                if sub == UNKNOWN:
                    block_moves(sub, seg, base, set(), word)
                if targets & {base, ALL}:
                    block(f"`git push` that updates or deletes the base branch `{base}` — changes reach `{base}` "
                          f"only through a reviewed PR.")
                block("the guard cannot tell which branch this `git push` updates. Name the target branch "
                      "literally (`git push -u origin <branch>`).")
            if rewrites & hits and sub == "push":
                block(f"force-push or deletion of the base branch `{base}` (trunk repo: plain pushes only).")
        if sub == "push":
            return after
    # an unresolvable subcommand may be anything: it is blocked where a move would be, on the base
    moved = {branch} if sub == UNKNOWN else moved_branches(sub, args, branch, base, git, where)
    if moved & {base, UNKNOWN} and not trunk():
        block_moves(sub, seg, base, moved, word)
    new = fork(state)
    track_branch(new, key, where, sub, args, branch, git)
    return after + ([new] if new != state else [])


def define_alias(state, key, args):
    """`git config [--global|--system] [set] alias.<name> <value>` earlier in the line: later commands use it."""
    opts, pos, _ = parse_args("config", args)
    pos = pos[1:] if pos[:1] == ["set"] else pos
    if len(pos) < 2 or not pos[0].lower().startswith("alias."):
        return []
    scope = "*" if opts.keys() & {"--global", "--system"} else key
    new = fork(state)
    new["aliases"][scope] = {**new["aliases"].get(scope, {}), pos[0][len("alias."):]: pos[1]}
    return [new]


def git_texts(sub, args):
    """Shell texts a git command runs: `rebase -x/--exec T`, `submodule foreach T`, `bisect run CMD`."""
    if sub == "rebase":
        opts, _, _ = parse_args(sub, args)
        return [v for k, v in opts.items() if k in ("-x", "--exec")]
    pos = [a for a in args if not a.startswith("-")]
    if sub == "submodule" and pos[:1] == ["foreach"]:
        rest = args[args.index("foreach") + 1:]
        while rest and rest[0].startswith("-"):
            rest = rest[1:]
        return [" ".join(rest)]
    if sub == "bisect" and pos[:1] == ["run"]:
        return [shlex.join(args[args.index("run") + 1:])]
    return []


def run_line(worlds, command, base, cfg, project_dir, depth=0):
    """Run a command line over its possible states (raises Blocked); returns the states after it.
    The possible states of the line: directory (`cd repo && ...`, pushd/popd) and branches checked out by an earlier
    segment (`git switch main && git merge x`), per repo (its git dir, or the path of a worktree not made yet). A
    command that changes them may fail, so it leaves two states: changed (status True) and unchanged (False, "doubt").
    The status of the last command (None = either) decides whether the next one runs after `&&` and `||`; after
    `;`, newline, `|` and `&` it always runs. A command is blocked when it moves the base in any state it runs in.
    Nested text (`bash -c`, `eval`, xargs, a shell alias) runs as a line of its own from the state it is in."""
    if depth > MAX_DEPTH:
        block(f"the command is nested more than {MAX_DEPTH} levels deep (shells, eval, aliases); the guard does not "
              f"follow it. Run the inner command directly.")
    piped = None  # what the previous command writes into a pipe: its text when it is a literal echo / printf
    for op, seg, opens, closes in segments(command):
        toks = tokens(seg)
        stdin = (piped or STDIN) if op == "|" else None
        piped = literal_output(toks)
        # a subshell `( ... )` or substitution keeps its own directory: saved when it opens, restored when it closes
        worlds = [(dict(fork(w), scopes=w["scopes"] + [[w["cwd"], w["oldpwd"], w["dirs"]]] * opens), status)
                  for w, status in worlds]
        if not toks:
            worlds = [(close_scopes(w, closes), status) for w, status in worlds]
            continue
        after, blocked = [], []
        for state, status in worlds:
            if op == "&&" and status is not True or op == "||" and status is not False:
                after.append((state, op == "||"))  # the command does not run: the status stays
            if op in ("&&", "||") and status is not None and status != (op == "&&"):
                continue
            try:
                new = run_segment(state, seg, toks, base, cfg, project_dir, depth, stdin)
            except Blocked as b:
                blocked.append((state, str(b)))
                continue
            after += [(n, True) for n in new] + [(dict(fork(state), doubt=True) if new else state, False if new else None)]
        if blocked:
            sure = [msg for state, msg in blocked if not state["doubt"]]
            raise Blocked(sure[0] if sure else f"{blocked[0][1]} {MAY_HAVE_FAILED}")
        after = [(close_scopes(w, closes), status) for w, status in after]
        worlds = list({json.dumps(w, sort_keys=True): w for w in after}.values())
    return worlds


def literal_output(toks):
    """The text `echo` / `printf` with literal words writes, else None."""
    _, toks, _ = unwrap(toks)
    if toks[:1] not in (["echo"], ["printf"]) or any(set("$`") & set(t) for t in toks):
        return None
    words = toks[1:]
    while toks[0] == "echo" and words[:1] and re.fullmatch(r"-[neE]+", words[0]):
        words = words[1:]
    return " ".join(words).replace("\\n", "\n")


def close_scopes(state, closes):
    """The state after `closes` subshells end: the directory they were opened in comes back."""
    if not closes or not state["scopes"]:
        return state
    new = fork(state)
    keep = len(new["scopes"]) - min(closes, len(new["scopes"]))
    new["cwd"], new["oldpwd"], new["dirs"] = new["scopes"][keep][0], new["scopes"][keep][1], list(new["scopes"][keep][2])
    new["scopes"] = new["scopes"][:keep]
    return new


def check(command, cwd, cfg, project_dir):
    base = cfg.get("conventions", {}).get("base_branch", "main")
    start = {"cwd": cwd, "oldpwd": None, "dirs": [], "heads": {}, "prev": {}, "aliases": {}, "scopes": [],
             "doubt": False}
    worlds = run_line([(start, None)], command, base, cfg, project_dir)
    effective_cwd = worlds[0][0]["cwd"]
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
    try:
        check((event.get("tool_input") or {}).get("command") or "", event.get("cwd") or project_dir,
              load_config(project_dir), project_dir)
    except Blocked as b:
        print(b, file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
