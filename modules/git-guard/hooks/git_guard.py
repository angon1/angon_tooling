#!/usr/bin/env python3
"""PreToolUse hook (Bash): enforce git rules that must not depend on the model remembering them.

Blocks (exit 2, reason on stderr):
  - `gh pr merge`                          merging is a human action
  - `git merge` with the base branch checked out in the target repo
  - `git push` with --force/-f/+refspec that targets the base branch (or has no explicit refspec)
  - `git commit` whose message carries a Co-Authored-By trailer naming Claude/Anthropic
    (unless git_guard.hide_attribution is false)
Base branch: conventions.base_branch in .claude/angon.config.json (default main).
"""
import json
import os
import re
import shlex
import subprocess
import sys

COAUTHOR_RE = re.compile(r"co-authored-by:[^\n]*(claude|anthropic)", re.IGNORECASE)


def load_config(project_dir):
    try:
        with open(os.path.join(project_dir, ".claude/angon.config.json")) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def segments(command):
    """Split a shell command line into simple commands on && || ; | and newlines (good enough for policy)."""
    return [s.strip() for s in re.split(r"&&|\|\||;|\||\n", command) if s.strip()]


def tokens(segment):
    try:
        return shlex.split(segment)
    except ValueError:
        return segment.split()


def git_invocation(toks):
    """Return (repo_dir or None, subcommand, args) for a git command, else None."""
    if not toks or os.path.basename(toks[0]) != "git":
        return None
    repo, i = None, 1
    while i < len(toks) and toks[i].startswith("-"):
        if toks[i] == "-C" and i + 1 < len(toks):
            repo = toks[i + 1]
            i += 2
        elif toks[i] == "-c" and i + 1 < len(toks):
            i += 2
        else:
            i += 1
    if i >= len(toks):
        return None
    return repo, toks[i], toks[i + 1:]


def current_branch(repo_dir):
    try:
        out = subprocess.run(["git", "-C", repo_dir, "branch", "--show-current"],
                             capture_output=True, text=True, timeout=5)
        return out.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def block(reason):
    print(f"git-guard: blocked — {reason} If the user explicitly wants this, ask them to run it themselves "
          f"(`! <command>`). Do not work around the guard.", file=sys.stderr)
    sys.exit(2)


def check(command, cwd, base, hide_attribution=True):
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
        repo, sub, args = inv
        repo_dir = os.path.join(effective_cwd, repo) if repo else effective_cwd
        if sub == "merge" and "--abort" not in args and current_branch(repo_dir) == base:
            block(f"`git merge` into the base branch `{base}` — changes reach `{base}` only through a reviewed PR.")
        if sub == "push":
            force = any(a in ("-f", "--force", "--force-with-lease") or a.startswith("--force-with-lease=")
                        or a.startswith("+") for a in args)
            refspecs = [a for a in args if not a.startswith("-")][1:]  # first non-flag arg is the remote
            touches_base = (not refspecs and current_branch(repo_dir) == base) or any(
                r.lstrip("+").split(":")[-1] in (base, f"refs/heads/{base}") for r in refspecs)
            if force and touches_base:
                block(f"force-push to the base branch `{base}`.")
    if hide_attribution and re.search(r"\bgit\b[^\n]*\bcommit\b", command):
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
    cfg = load_config(project_dir)
    base = cfg.get("conventions", {}).get("base_branch", "main")
    check((event.get("tool_input") or {}).get("command") or "", event.get("cwd") or project_dir, base,
          cfg.get("git_guard", {}).get("hide_attribution", True))


if __name__ == "__main__":
    main()
