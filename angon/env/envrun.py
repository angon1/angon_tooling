"""Run a command with a repo's env vars, without ever printing their values.

The env model: local values live only in each repo's gitignored `.env` (copied from `.env.example`); values
of remote resources (QA/staging databases, external API keys) live in the user's system env (`export` in
~/.bashrc) and the config maps a key to the variable NAME (`system_env`).

  envrun <repo> [<repo> ...] -- <command> [args...]   run with <repo>/.env, then <repo>/.env.local (optional
                                                       overrides), loaded over the process env
  envrun --names <repo>                                names defined in <repo>/.env and .env.local (values masked)
  envrun --check <repo>                                compare <repo>/.env with its .env.example (exit 1 if names
                                                       are missing)
  envrun --sync <repo>                                 create <repo>/.env from .env.example (only when git ignores
                                                       it), add missing names, fill empty ones with the example's
                                                       local defaults (values that are set are never touched)
  envrun --prune <repo> [--yes]                        names in <repo>/.env that its .env.example no longer has:
                                                       listed (dry run), removed with --yes (after the user's ok;
                                                       values are never shown)
  envrun --system                                      the system env names the project uses (system_env + remote
                                                       databases): set or missing, never the values
A <repo> is a repo alias or name from .claude/angon.config.json. Dotenv syntax: KEY=VALUE, optional `export `,
quotes, # comments; no interpolation.
"""
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

PROJECT_DIR = None  # set by main(); dbmcp sets it before it uses this module
EXAMPLES = (".env.example", ".env.sample", ".env.template")
DB_ENV_KEYS = ("url_env", "host_env", "port_env", "name_env", "user_env", "password_env")


def die(msg, code=2):
    print(f"envrun: {msg}", file=sys.stderr)
    sys.exit(code)


def parse(path):
    values = {}
    if not path.exists():
        return values
    for lineno, raw in enumerate(path.read_text().splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            die(f"{os.path.relpath(path, PROJECT_DIR)}:{lineno}: expected KEY=VALUE")
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        values[key] = value
    return values


def config():
    try:
        return json.loads((PROJECT_DIR / ".claude/angon.config.json").read_text())
    except (OSError, ValueError):
        return {}


def repos(cfg=None):
    out = {}
    for r in (cfg or config()).get("repos", []):
        alias = r.get("alias") or r["name"]
        out[alias] = out[r["name"]] = {"alias": alias, "name": r["name"], "path": r.get("path", r["name"])}
    return out


def resolve(name):
    known = repos()
    if name not in known:
        die(f"unknown repo '{name}' (repos: {', '.join(sorted({v['alias'] for v in known.values()})) or 'none'})")
    return known[name]


def dotenv(repo):
    return PROJECT_DIR / repo["path"] / ".env"


def repo_values(repo):
    """<repo>/.env with <repo>/.env.local layered over it (a missing file counts as empty)."""
    return {**parse(dotenv(repo)), **parse(dotenv(repo).with_name(".env.local"))}


def db_names(spec):
    return [spec[k] for k in DB_ENV_KEYS if spec.get(k)]


def db_values(spec, cfg=None):
    """(values, source) for a database spec: a local database reads its repo's .env (env_repo, else owner_repo)
    over the process env; a remote one reads only the process (system) env."""
    if not spec.get("local"):
        return dict(os.environ), "system env"
    repo = repos(cfg).get(spec.get("env_repo") or spec.get("owner_repo") or "")
    if not repo:
        return dict(os.environ), "system env"
    return {**os.environ, **repo_values(repo)}, f"{repo['path']}/.env"


def system_names(cfg):
    """{name: what uses it} for the system env: system_env keys and remote databases."""
    out = {name: f"system_env.{key}" for key, name in (cfg.get("system_env") or {}).items()}
    for db, spec in (cfg.get("databases") or {}).items():
        if isinstance(spec, dict) and not spec.get("local"):
            for n in db_names(spec):
                out.setdefault(n, f"database {db}")
    return out


def example(repo):
    for name in EXAMPLES:
        p = PROJECT_DIR / repo["path"] / name
        if p.exists():
            return p, parse(p)
    return None


def git_ignored(repo, rel):
    return subprocess.run(["git", "-C", str(PROJECT_DIR / repo["path"]), "check-ignore", "-q", rel],
                          capture_output=True).returncode == 0


def sync(repo):
    found = example(repo)
    if found is None:
        die(f"no .env.example found in {repo['path']}/", 1)
    ex_path, ex = found
    target = dotenv(repo)
    if not git_ignored(repo, ".env"):
        die(f"{repo['path']}/.env is not ignored by git: add `.env` to {repo['path']}/.gitignore first "
            f"(values must never be committed)", 1)
    created = not target.exists()
    if created:
        target.touch(mode=0o600)
    own = parse(target)
    missing = [k for k in ex if k not in own]
    filled, lines = [], target.read_text().splitlines()
    for i, raw in enumerate(lines):  # `KEY=` lines left empty get the example's default
        key = raw.strip()[7:].lstrip() if raw.strip().startswith("export ") else raw.strip()
        key = key[:-1].strip() if key.endswith("=") else ""
        if key and key in ex and ex[key] and not own.get(key):
            lines[i], filled = f"{key}={shlex.quote(ex[key])}", filled + [key]
    if filled:
        target.write_text("\n".join(lines) + "\n")
    if missing:
        with target.open("a") as f:
            if not created:
                f.write(f"\n# added from {ex_path.name} — local defaults; replace where needed\n")
            for k in missing:
                f.write(f"{k}={shlex.quote(ex[k]) if ex[k] else ''}\n")
    empty = [k for k in ex if not ex[k] and not own.get(k)]
    rel = os.path.relpath(target, PROJECT_DIR)
    print(f"{rel}: {'created; ' if created else ''}added {missing or 'nothing'}; filled empty {filled or 'nothing'}"
          + (f"; still empty (real secrets — the user fills them in): {empty}" if empty else ""))
    return 0


def prune(repo, apply):
    found = example(repo)
    if found is None:
        die(f"no .env.example found in {repo['path']}/", 1)
    target = dotenv(repo)
    extra = [k for k in parse(target) if k not in found[1]]
    rel = os.path.relpath(target, PROJECT_DIR)
    if not extra:
        print(f"{rel}: nothing to prune")
        return 0
    if not apply:
        print(f"{rel}: not in {found[0].name}: {extra} — rerun with --yes to remove them (ask the user first)")
        return 0
    keep = []
    for raw in target.read_text().splitlines():
        line = raw.strip()
        line = line[7:].lstrip() if line.startswith("export ") else line
        if "=" in line and not line.startswith("#") and line.split("=", 1)[0].strip() in extra:
            continue
        keep.append(raw)
    target.write_text("\n".join(keep) + "\n")
    print(f"{rel}: removed {extra}")
    return 0


def main(argv=None, project_dir=None):
    global PROJECT_DIR
    PROJECT_DIR = Path(project_dir)
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if argv[0] == "--system":
        names = system_names(config())
        if not names:
            print("no system env names configured (system_env, remote databases)")
            return 0
        missing = [n for n in names if not os.environ.get(n)]
        for n, used in names.items():
            print(f"{n}: {'<set>' if os.environ.get(n) else 'MISSING'} ({used})")
        if missing:
            print("The user exports the missing ones in ~/.bashrc (`export NAME=...`) and restarts Claude Code; "
                  "values never go into chat or any file.")
        return 1 if missing else 0
    if argv[0] == "--prune":
        if len(argv) not in (2, 3) or (len(argv) == 3 and argv[2] != "--yes"):
            die("usage: envrun --prune <repo> [--yes]")
        return prune(resolve(argv[1]), len(argv) == 3)
    if argv[0] in ("--names", "--check", "--sync"):
        if len(argv) != 2:
            die(f"usage: envrun {argv[0]} <repo>")
        mode, repo = argv[0], resolve(argv[1])
        if mode == "--sync":
            return sync(repo)
        values = parse(dotenv(repo))
        if mode == "--names":
            for k in sorted(values):
                print(f"{k}={'<set>' if values[k] else '<empty>'}")
            for k, v in sorted(parse(dotenv(repo).with_name(".env.local")).items()):
                print(f"{k}={'<set>' if v else '<empty>'} (.env.local)")
            return 0
        found = example(repo)
        if found is None:
            die(f"no .env.example found in {repo['path']}/", 1)
        ex_path, ex = found
        missing = [k for k in ex if k not in values]
        empty = [k for k in ex if k in values and not values[k]]
        extra = [k for k in values if k not in ex]
        print(f"{repo['alias']}: {len(ex)} names in {os.path.relpath(ex_path, PROJECT_DIR)}; "
              f"{'no .env yet (run --sync); ' if not dotenv(repo).exists() else ''}"
              f"missing {missing or 'none'}; empty {empty or 'none'}; not in example {extra or 'none'}")
        if missing:
            print(f"Missing names: run `envrun --sync {argv[1]}` (fills them with the example's local defaults); the "
                  f"user fills in a real secret in {repo['path']}/.env themselves, never in chat.")
        return 1 if missing else 0

    if "--" not in argv:
        die("usage: envrun <repo> [<repo> ...] -- <command> [args...]")
    split = argv.index("--")
    names, command = argv[:split], argv[split + 1:]
    if not names or not command:
        die("usage: envrun <repo> [<repo> ...] -- <command> [args...]")
    env = dict(os.environ)
    for n in names:
        env.update(repo_values(resolve(n)))
    try:
        os.execvpe(command[0], command, env)
    except FileNotFoundError:
        die(f"command not found: {command[0]}", 127)

