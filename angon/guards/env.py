"""PreToolUse hook: keep env VALUES out of the agent's context and out of files.

Blocks (exit 2):
  - Read/Edit/Write/... on env files: `.env`, `*.env`, `.env.*` (except .env.example/.sample/.template), `.envrc`,
    `/proc/<pid>/environ`
  - Grep/Glob aimed at env files
  - Bash: any shell word that IS an env file path (redirections included); dumping the environment (`env`,
    `printenv`, `set`, `export`, `declare -p` without a command to run, also behind envrun); and printing a
    system env variable the project maps (`system_env`, remote databases), e.g. `echo $QA_DB_URL` or
    `printenv QA_DB_URL`; under `envrun <repo> --` the names in `<repo>/.env` count too. `docker compose
    config|convert` (also `docker-compose`) prints the resolved values and is blocked unless a names-only flag
    is given. Using one in a command (`curl -H "X-Key: $API_KEY"`) is fine. Prose inside quotes,
    heredoc bodies, grep/sed patterns and the values of `--exclude`, `--exclude-from`, `--exclude-dir` that merely
    mention `.env` are not paths and pass (shlex-based; unparseable commands are checked strictly).
Env access modes (ADR 0007): `env.access` (project default) and `repos[].env_access`: `forbidden` (default, all of
the above), `local` (only a top-level, gitignored `<repo>/.env.local` is open), `allowed` (the repo's env files,
dumps and names are open). A file takes its repo's mode, a file outside every repo and the process env take the
project default, `envrun <repos> -- <dump>` the strictest of the default and those repos; a target that cannot be
placed in one repo (a relative env path in a line with `cd`, Grep/Glob above the repos, an unparseable command,
compose config outside a repo) takes the strictest configured mode. Relative paths resolve against the event cwd
(`git -C <dir>`: that dir); `find`/`fd`/`xargs`/`env -C` targets are not followed. Glob words are judged by name,
never expanded: the literal directory decides the mode, a glob in the directory part takes the strictest.
This is a guard against accidents, not a security boundary. Not covered: application or test output (tracebacks,
settings reprs), interpreters printing os.environ, container env (`docker inspect`, `docker compose exec <svc> env`).
"""
import fnmatch
import json
import os
import re
import shlex
import subprocess
import sys

EXAMPLE_SUFFIXES = (".example", ".sample", ".template")
# an env-file token: .env, x.env, .env.local ... but not .env.example etc.
ENV_FILE_RE = re.compile(r"(?<![\w-])(?:[\w./-]*/)?(?:[\w-]*\.env|\.env(?:\.[\w-]+)?|\.envrc)(?![\w.-])")
GLOB_RE = re.compile(r"[*?\[]")
ENV_SAMPLE_NAMES = (".env", ".envrc", ".env.local", ".env.x", "x.env")  # what a glob's last part is matched against
PROC_ENVIRON_RE = re.compile(r"/proc/[^/\s]+/environ")
ENVRUN_RE = re.compile(r"(?:^|[\s;&|(])(?:\S*/)?envrun\b")
DUMP_CMDS = {"env", "printenv", "set", "export", "declare", "compgen"}
COMPOSE_NAMES_ONLY = {"--services", "--volumes", "--profiles", "--images", "-q", "--quiet"}
# commands that only name a path or look at its metadata: an env file path there exposes no value
NAMING_ONLY = {"ls", "stat", "test", "[", "realpath", "basename", "dirname"}
GIT_NAMING_ONLY = {"check-ignore", "ls-files", "status"}
MODES = ("forbidden", "local", "allowed")  # strictest first
MODE_ALLOWS = {"forbidden": "no env file is open", "local": "only `{rel}/.env.local` (gitignored) is open",
               "allowed": "its env files are open"}


def is_env_file(path):
    if PROC_ENVIRON_RE.fullmatch(path):
        return True
    name = os.path.basename(path.rstrip("/"))
    if name.endswith(EXAMPLE_SUFFIXES):
        return False
    return name in (".env", ".envrc") or name.endswith(".env") or name.startswith(".env.")


def load_config(project_dir):
    try:
        with open(os.path.join(project_dir, ".claude/angon.config.json")) as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        return {}
    return cfg if isinstance(cfg, dict) else {}


def known_mode(value):
    return value if value in MODES else "forbidden"  # a hand-edited, invalid value fails closed


def access(project_dir, cfg):
    """{'default': mode, 'repos': [{root, rel, name, alias, mode}]} from env.access and repos[].env_access."""
    env = cfg.get("env") if isinstance(cfg.get("env"), dict) else {}
    default = known_mode(env.get("access", "forbidden"))
    repos = []
    for r in cfg.get("repos") or []:
        rel = r.get("path", r.get("name", ""))
        repos.append({"root": os.path.realpath(os.path.join(project_dir, rel)), "rel": rel, "name": r.get("name"),
                      "alias": r.get("alias") or r.get("name"), "mode": known_mode(r.get("env_access", default))})
    return {"default": default, "repos": repos}


def strictest(modes):
    return min(modes, key=MODES.index)


def all_modes(acc):
    return [acc["default"]] + [r["mode"] for r in acc["repos"]]


def repo_of(path, acc):
    """The repo holding an absolute path (longest root wins), or None."""
    path = os.path.realpath(path)
    hits = [r for r in acc["repos"] if path == r["root"] or path.startswith(r["root"] + os.sep)]
    return max(hits, key=lambda r: len(r["root"]), default=None)


def named_repos(acc, args):
    return [r for r in acc["repos"] if {r["alias"], r["name"]} & set(args)]


def repo_hint(repo):
    return (f"`{repo['alias']}` ({repo['rel']}/) env access is `{repo['mode']}`: "
            + MODE_ALLOWS[repo["mode"]].format(rel=repo["rel"]) + ".")


def project_hint(mode):
    return (f"Project env access (`env.access`) is `{mode}`: the process env and env files outside the repos are "
            f"closed.")


def strict_hint(mode):
    return (f"The target cannot be placed in one repo (a `cd` in the line, a search above the repos, or an "
            f"unparseable command), so the strictest configured mode `{mode}` applies: name env files by their path "
            f"from the project dir, without `cd`.")


def git_ignored(root, rel):
    try:
        return subprocess.run(["git", "-C", root, "check-ignore", "-q", rel], capture_output=True,
                              timeout=5).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def env_file_open(path, acc):
    """(open, hint) for the env file at an absolute path."""
    if PROC_ENVIRON_RE.fullmatch(path):
        return acc["default"] == "allowed", project_hint(acc["default"])
    repo = repo_of(path, acc)
    if repo is None:
        return acc["default"] == "allowed", project_hint(acc["default"])
    if repo["mode"] == "allowed":
        return True, None
    if repo["mode"] == "local" and os.path.realpath(path) == os.path.join(repo["root"], ".env.local"):
        if git_ignored(repo["root"], ".env.local"):
            return True, None
        return False, (f"`{repo['rel']}/.env.local` is not ignored by git: add `.env.local` to "
                       f"`{repo['rel']}/.gitignore` first (values must never be committed).")
    return False, repo_hint(repo)


def secret_names(cfg, acc):
    """System env NAMES the project maps (system_env values, remote databases' variables); none when the
    project default is `allowed`."""
    if acc["default"] == "allowed":
        return set()
    names = set((cfg.get("system_env") or {}).values())
    for spec in (cfg.get("databases") or {}).values():
        if isinstance(spec, dict) and not spec.get("local"):
            names |= {v for k, v in spec.items() if k.endswith("_env") and isinstance(v, str)}
    return names


def repo_env_names(acc, repo_args):
    """Variable NAMES defined in the env files of the repos envrun is given (aliases or names from the config):
    `.env` of a local repo, `.env` + `.env.local` of a forbidden one, nothing of an allowed one."""
    names = set()
    for r in named_repos(acc, repo_args):
        files = {"forbidden": (".env", ".env.local"), "local": (".env",), "allowed": ()}[r["mode"]]
        lines = []
        for name in files:
            try:
                with open(os.path.join(r["root"], name)) as f:
                    lines += f.read().splitlines()
            except OSError:
                continue
        for line in lines:
            line = line.strip()
            line = line[7:].lstrip() if line.startswith("export ") else line
            if "=" in line and not line.startswith("#"):
                names.add(line.split("=", 1)[0].strip())
    return names


def block(reason, hint=None):
    print(f"env-guard: blocked — {reason} {hint + ' ' if hint else ''}Env values must never enter your context or "
          f"any file. Use "
          f"`.claude/angon/bin/envrun <repo> -- <command>` to run with a repo's .env, `envrun --names/--check "
          f"<repo>` to inspect names, and `envrun --system` to see which system env names are set. Ask the user "
          f"to set values themselves.", file=sys.stderr)
    sys.exit(2)


HEREDOC_RE = re.compile(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n.*?\n\s*\2[ \t]*(?=\n|$)", re.S)
SHELLS = {"sh", "bash", "zsh", "dash"}
PATTERN_FIRST = {"grep", "egrep", "fgrep", "rg", "ag", "ack", "sed", "awk"}  # first non-option arg is a pattern
OPERATORS = {";", "&&", "||", "|", "&", "(", ")", ";;", "|&"}
# rsync/tar/grep: the value names files NOT to touch (`--exclude=.env`, `--exclude .env`)
EXCLUDE_FLAGS = ("--exclude", "--exclude-from", "--exclude-dir")


def env_path_token(token):
    """The env file path a whole shell word names (not prose that mentions one), or None."""
    if not token or any(c.isspace() for c in token):
        return None
    token = token.split("=", 1)[1] if token.startswith("--") and "=" in token else token
    token = token.rsplit(":", 1)[-1]  # git's <rev>:<path> (git show HEAD:.env)
    if token.endswith(EXAMPLE_SUFFIXES):
        return None
    return token if ENV_FILE_RE.fullmatch(token) or PROC_ENVIRON_RE.fullmatch(token) else None


def dumps_env(prog, args, secrets):
    """Why a command would print env values, or None."""
    if prog == "env" and all(a.startswith("-") or "=" in a for a in args):
        return "`env` without a command prints the whole environment."
    if prog == "printenv" and (not args or set(args) & secrets):
        return "`printenv` prints environment values."
    if (prog == "set" and not args) or (prog in ("export", "declare", "typeset")
                                        and all(a.startswith("-") for a in args)):
        return f"`{prog}` without names prints the environment."
    if prog in ("echo", "printf") and secrets:
        refs = {m for a in args for m in re.findall(r"\$\{?([A-Za-z_]\w*)", a)}
        if refs & secrets:
            return f"printing {', '.join(sorted(refs & secrets))} would show a system env value."
    return None


def compose_dump(prog, args):
    compose = args[args.index("compose") + 1:] if prog == "docker" and "compose" in args else \
        args if prog == "docker-compose" else []
    if {"config", "convert"} & set(compose) and not COMPOSE_NAMES_ONLY & set(compose):
        return "`compose config` prints the resolved values (the .env interpolated); `--services` etc. list names."
    return None


def has_cd(commands):
    return any(words and os.path.basename(words[0]) in ("cd", "pushd") for words in commands)


def check_env_path(path, base, st):
    """Block unless the env file `path` (as written in the command) is open in its mode."""
    full = os.path.expanduser(path)
    if os.path.isabs(full):
        ok, hint = env_file_open(full, st["acc"])
    elif st["strict"]:
        mode = strictest(all_modes(st["acc"]))
        ok, hint = mode == "allowed", strict_hint(mode)
    else:
        ok, hint = env_file_open(os.path.join(base, full), st["acc"])
    if not ok:
        block(f"the command touches the env file `{path}`.", hint)


def names_env_literally(name):
    """`.env.prod*`, `prod*.env`: `.env` written out, then end or `.`; not `.env?` and not a prefix of an example name."""
    i = name.find(".env")
    rest = name[i + 4:] if i >= 0 else "*"
    if rest and rest[0] != ".":
        return False
    literal = GLOB_RE.split(rest)[0]
    return len(literal) < 2 or not any(sfx.startswith(literal) for sfx in EXAMPLE_SUFFIXES)


def check_glob_word(token, base, st):
    """A shell word with glob characters, judged by name only (never expanded): when its last part has a literal
    character and can match an env file name, the files it can hit are open only if the mode of its literal
    directory prefix is `allowed`; a glob in the directory part, or a relative word in a line with `cd`, takes the
    strictest configured mode. `local` counts as closed here: it opens only `.env.local` named literally."""
    if token.startswith("-") or not GLOB_RE.search(token) or any(c.isspace() for c in token) \
            or token.endswith(EXAMPLE_SUFFIXES):
        return
    head, name = os.path.split(os.path.expanduser(token))
    if not GLOB_RE.sub("", name) or not (names_env_literally(name) or any(fnmatch.fnmatchcase(n, name) for n in ENV_SAMPLE_NAMES)):
        return
    acc = st["acc"]
    if GLOB_RE.search(head) or (st["strict"] and not os.path.isabs(head)):
        mode = strictest(all_modes(acc))
        hint = strict_hint(mode)
    else:
        repo = repo_of(os.path.join(base, head), acc)
        mode = repo["mode"] if repo else acc["default"]
        hint = repo_hint(repo) if repo else project_hint(mode)
    if mode != "allowed":
        block(f"the glob `{token}` can match env files.", hint)


def simple_commands(command):
    """Split a command line into simple commands (lists of words), heredoc bodies removed. None = unparseable."""
    command = HEREDOC_RE.sub("", command)
    lex = shlex.shlex(command, posix=True, punctuation_chars=";&|()<>")
    lex.whitespace_split = True
    lex.commenters = ""
    try:
        tokens = list(lex)
    except ValueError:
        return None
    out, cur = [], []
    for t in tokens:
        if t in OPERATORS:
            if cur:
                out.append(cur)
            cur = []
        else:
            cur.append(t)
    if cur:
        out.append(cur)
    return out


def check_words(words, st):
    """st: project_dir, cwd, acc (access), secrets, strict (relative paths take the strictest mode), process
    (mode of the process env: the default, under envrun also the named repos), loaded (modes of envrun's repos)."""
    i = 0
    while i < len(words) and re.fullmatch(r"[A-Za-z_]\w*=.*", words[i]):  # leading VAR=value assignments
        i += 1
    if i >= len(words):
        return
    prog = os.path.basename(words[i])
    args = words[i + 1:]
    if prog.startswith("python") and args and os.path.basename(args[0]) == "tasks.py":
        return  # task metadata (`--touch svc-api/.env` records a path, never reads it)
    if prog in NAMING_ONLY and not {">", ">>", "<"} & set(args):
        return
    if prog == "git" and next((a for a in args if not a.startswith("-") and a not in _git_c_dirs(args)), "") \
            in GIT_NAMING_ONLY:
        return
    acc = st["acc"]
    if prog == "envrun":
        if "--" in args:
            names, sub = args[:args.index("--")], args[args.index("--") + 1:]
            loaded = [r["mode"] for r in named_repos(acc, names)]
            process = strictest([st["process"]] + loaded)
            if sub and os.path.basename(sub[0]) in DUMP_CMDS and process != "allowed":
                block(f"`envrun ... -- {sub[0]}` would dump the values.", project_hint(process)
                      if process == acc["default"] else "A repo it loads is not `allowed`.")
            check_words(sub, dict(st, process=process, loaded=st["loaded"] + loaded,
                                  secrets=st["secrets"] | repo_env_names(acc, names)))
        return
    if prog in SHELLS and "-c" in args and args.index("-c") + 1 < len(args):
        check_bash(args[args.index("-c") + 1], st)
        return
    reason = dumps_env(prog, args, st["secrets"])
    if reason and (st["process"] != "allowed" or prog in ("echo", "printf")):
        block(reason, project_hint(st["process"]))
    reason = compose_dump(prog, args)
    if reason:
        repo = None if st["strict"] else repo_of(st["cwd"], acc)
        mode = strictest(st["loaded"] + [repo["mode"] if repo else strictest(all_modes(acc))])
        if mode != "allowed":
            block(reason, repo_hint(repo) if repo and repo["mode"] == mode else strict_hint(mode))
    base = os.path.join(st["cwd"], _git_c_dirs(args)[-1]) if prog == "git" and _git_c_dirs(args) else st["cwd"]
    skip_pattern = prog in PATTERN_FIRST
    j = 0
    while j < len(args):
        a = args[j]
        if a in EXCLUDE_FLAGS or a.split("=", 1)[0] in EXCLUDE_FLAGS:
            j += 1 if "=" in a else 2
            continue
        if skip_pattern and a in ("-e", "--regexp", "-f"):
            j += 2
            continue
        if skip_pattern and not a.startswith("-"):
            skip_pattern = False  # this word is the pattern / script, not a path
            j += 1
            continue
        if env_path_token(a) or (a in ("<", ">", ">>") and j + 1 < len(args) and env_path_token(args[j + 1])):
            target = args[j + 1] if a in ("<", ">", ">>") else a
            check_env_path(env_path_token(target), base, st)
        else:
            check_glob_word(args[j + 1] if a in ("<", ">", ">>") and j + 1 < len(args) else a, base, st)
        j += 1


def _git_c_dirs(args):
    return [args[k + 1] for k, a in enumerate(args[:-1]) if a == "-C"]


def check_bash(command, st):
    commands = simple_commands(command)
    if commands is None:  # unbalanced quotes etc.: fall back to the strict text scan
        mode = strictest(all_modes(st["acc"]))
        if (ENV_FILE_RE.search(command) or PROC_ENVIRON_RE.search(command)) and mode != "allowed":
            block("the command mentions an env file and could not be parsed.", strict_hint(mode))
        return
    st = dict(st, strict=st["strict"] or has_cd(commands))
    for words in commands:
        check_words(words, st)


def run():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return
    project_dir = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd()
    cwd = event.get("cwd") or project_dir
    tool = event.get("tool_name", "")
    inp = event.get("tool_input") or {}
    cfg = load_config(project_dir)
    acc = access(project_dir, cfg)

    if tool in ("Read", "Edit", "Write", "MultiEdit", "NotebookEdit"):
        path = inp.get("file_path") or inp.get("notebook_path") or ""
        if path and is_env_file(path):
            ok, hint = env_file_open(os.path.join(cwd, path), acc)
            if not ok:
                block(f"`{path}` is an env file.", hint)
    elif tool in ("Grep", "Glob"):
        base = os.path.join(cwd, inp.get("path") or "")
        for key in ("path", "glob", "pattern") if tool == "Glob" else ("path", "glob"):
            val = inp.get(key) or ""
            if not val:
                continue
            if (ENV_FILE_RE.search(val) and not val.endswith(EXAMPLE_SUFFIXES)) or PROC_ENVIRON_RE.search(val):
                if is_env_file(base):  # aimed at one file: that file's mode
                    ok, hint = env_file_open(base, acc)
                else:  # a directory: its repo's mode (local opens no directory), else the strictest
                    repo = repo_of(base, acc)
                    mode = repo["mode"] if repo else strictest(all_modes(acc))
                    ok, hint = mode == "allowed", repo_hint(repo) if repo else strict_hint(mode)
                if not ok:
                    block(f"`{val}` targets env files.", hint)
    elif tool == "Bash":
        st = {"project_dir": project_dir, "cwd": cwd, "acc": acc, "secrets": secret_names(cfg, acc),
              "strict": False, "process": acc["default"], "loaded": []}
        check_bash(inp.get("command") or "", st)


def main():
    try:
        run()
    except Exception as e:  # exit 1 would let the command through: fail closed
        print(f"env-guard: crashed ({type(e).__name__}: {e}) — blocked to be safe; if the command is fine, "
              "run it yourself with `! <command>`.", file=sys.stderr)
        return 2
