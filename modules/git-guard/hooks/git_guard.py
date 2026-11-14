#!/usr/bin/env python3
"""PreToolUse hook (Bash): enforce git rules that must not depend on the model remembering them.

Blocks (exit 2, reason on stderr):
  - `gh pr merge`                          merging is a human action
  - `git merge` with the base branch checked out in the target repo
  - `git push` that updates or deletes the base branch (explicit refspec, HEAD, a push without refspec,
    --all, --mirror, --delete, :base), or whose target cannot be resolved; in a `workflow: trunk` repo only
    a force-push or deletion of the base branch
  - `git commit` whose message carries a Co-Authored-By trailer naming Claude/Anthropic
    (unless git_guard.hide_attribution is false)
Base branch: conventions.base_branch in .claude/angon.config.json (default main).
This is layer L1 (best effort, ADR 0001); its known variants live in tests/guard_variants.py.
"""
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


def load_config(project_dir):
    try:
        with open(os.path.join(project_dir, ".claude/angon.config.json")) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def segments(command):
    """Split a shell command line into simple commands on && || ; | and newlines (good enough for policy)."""
    return [s.strip().strip("()").strip() for s in re.split(r"&&|\|\||;|\||\n", command) if s.strip()]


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


def block(reason):
    print(f"git-guard: blocked — {reason} If the user explicitly wants this, ask them to run it themselves "
          f"(`! <command>`). Do not work around the guard.", file=sys.stderr)
    sys.exit(2)


def check(command, cwd, cfg, project_dir):
    base = cfg.get("conventions", {}).get("base_branch", "main")
    # directory changes earlier in the same line (`cd repo && git merge ...`) shift the effective cwd
    effective_cwd = cwd
    for seg in segments(command):
        toks = tokens(seg)
        if toks[:1] == ["cd"] and len(toks) > 1:
            effective_cwd = os.path.join(effective_cwd, os.path.expanduser(toks[1]))
            continue
        if toks[:3] == ["gh", "pr", "merge"]:
            block("merging PRs is a human action.")
        inv = git_invocation(toks)
        if not inv:
            continue
        global_opts, sub, args = inv
        if sub == "merge" and "--abort" not in args and current_branch(effective_cwd, global_opts) == base:
            block(f"`git merge` into the base branch `{base}` — changes reach `{base}` only through a reviewed PR.")
        if sub == "push":
            targets, rewrites = push_targets(args, current_branch(effective_cwd, global_opts),
                                             lambda *a: git_out(effective_cwd, global_opts, *a))
            hits = {base, ALL, UNKNOWN}
            if not targets & hits:
                continue
            if not is_trunk_repo(cfg, project_dir, effective_cwd, global_opts):
                if targets & {base, ALL}:
                    block(f"`git push` that updates or deletes the base branch `{base}` — changes reach `{base}` "
                          f"only through a reviewed PR.")
                block("the guard cannot tell which branch this `git push` updates. Name the target branch "
                      "literally (`git push -u origin <branch>`).")
            if rewrites & hits:
                block(f"force-push or deletion of the base branch `{base}` (trunk repo: plain pushes only).")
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
