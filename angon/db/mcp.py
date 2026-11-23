"""Database access for agents, with connection data taken only from the env (never printed).

  dbmcp list               configured databases (names, where the values come from, access, map) — no values
  dbmcp check <db>         are the env var NAMES for <db> set, and does the server answer? (exit 1 with
                           instructions if not)
  dbmcp serve <db> [--rw]  run Postgres MCP Pro on stdio (restricted = read-only; --rw = unrestricted,
                           only for a local read_write database) — used by the angon-db-specialist agent
  dbmcp map <db>           regenerate the schema map (dbmap.py) in a read-only transaction

The URI is built inside this process and passed to the child as DATABASE_URI. A local database's variables
come from its repo's gitignored .env (env_repo, else owner_repo) over the process env; a remote database's
only from the process env, i.e. the user's system env (`export QA_DB_URL=...` in ~/.bashrc). If any variable is missing, nothing is done against the database.
dbmcp runs on the host, never inside a container: the URI must be the host-side address (localhost + the
published port), not a compose service name. A SQLAlchemy driver suffix (postgresql+psycopg://) is dropped.
"""
import json
import os
import re
import socket
import sys
from pathlib import Path
from urllib.parse import quote, urlsplit

from angon.env import envrun as envrun_lib

PROJECT_DIR = None  # set by main()
POSTGRES_MCP = "postgres-mcp@0.3.0"  # crystaldba/postgres-mcp; check for a newer release before bumping
# 0.3.0 does not pin `mcp` and fails to import with mcp 2.x (FastMCP was renamed) — verified 2026-10-01
POSTGRES_MCP_WITH = ("--with", "mcp<2")
PSYCOPG = "psycopg[binary]>=3.2"
COMPONENTS = ("host_env", "port_env", "name_env", "user_env", "password_env")
FORMATS = {
    "url_env": "postgresql://<user>:<password>@<host>:<port>/<dbname>  (URL-encode special characters; host-side "
               "address: for a compose database localhost + its published port, not the service name)",
    "host_env": "<hostname or IP>", "port_env": "<port, default 5432>", "name_env": "<database name>",
    "user_env": "<role name>", "password_env": "<password, may be empty>",
}


def die(msg, code=2):
    print(f"dbmcp: {msg}", file=sys.stderr)
    sys.exit(code)


def envrun():
    envrun_lib.PROJECT_DIR = PROJECT_DIR
    return envrun_lib


def full_config():
    try:
        return json.loads((PROJECT_DIR / ".claude/angon.config.json").read_text())
    except (OSError, ValueError) as exc:
        die(f"cannot read .claude/angon.config.json: {exc}")


def config():
    return full_config().get("databases") or {}


def env_values(spec):
    """(values, source): a missing .env just means nothing is set (-> instructions, not an error)."""
    return envrun().db_values(spec, full_config())


def database(name):
    dbs = config()
    if name not in dbs:
        die(f"unknown database '{name}' (configured: {', '.join(sorted(dbs)) or 'none'})")
    return {"local": False, "access": "read_only", "map": f"docs/db/{name}/schema.md", **dbs[name]}


def required_names(spec):
    if spec.get("url_env"):
        return [("url_env", spec["url_env"])]
    return [(k, spec[k]) for k in COMPONENTS if spec.get(k)]


OPTIONAL = ("port_env", "password_env")


def missing_names(spec, values):
    return [(k, n) for k, n in required_names(spec) if k not in OPTIONAL and not values.get(n)]


def instructions(name, spec, values, source):
    missing = missing_names(spec, values)
    optional = [(k, n) for k, n in required_names(spec) if k in OPTIONAL and not values.get(n)]
    lines = [f"database '{name}': env vars missing or empty — nothing was done against the database."]
    if spec.get("local"):
        lines.append(f"Ask the user to add them to {source} (KEY=VALUE lines; `.claude/angon/bin/envrun --sync "
                     f"<repo>` copies the local defaults from .env.example; the user edits the file themselves, "
                     f"values never go into chat or any other file):")
        lines += [f"  {n}={FORMATS[k]}" for k, n in missing]
        lines += [f"  {n}={FORMATS[k]}   (optional)" for k, n in optional]
    else:
        lines.append("This is a remote database: its values come only from the system env. Ask the user to export "
                     "them in ~/.bashrc and restart Claude Code (the env is read when it starts); values never go "
                     "into chat or any file:")
        shape = lambda k: FORMATS[k].split("  (")[0]  # the value's shape only; the note is about local URLs
        lines += [f"  export {n}='{shape(k)}'" for k, n in missing]
        lines += [f"  export {n}='{shape(k)}'   (optional)" for k, n in optional]
    present = [n for _, n in required_names(spec) if values.get(n)]
    if present:
        lines.append("Already set: " + ", ".join(present))
    lines.append(f"Then verify: .claude/angon/bin/dbmcp check {name}")
    if not spec.get("local"):
        lines.append("This is a remote database: prefer a read-only endpoint or role (e.g. an Aurora reader "
                     "endpoint, an RDS/Cloud SQL/Azure read replica, or a role with SELECT-only grants).")
    return "\n".join(lines)


def build_uri(spec, values):
    if spec.get("url_env"):
        # SQLAlchemy-style driver suffix (postgresql+psycopg://, postgres+asyncpg://) -> plain libpq scheme
        return re.sub(r"^postgres(?:ql)?\+[\w-]+://", "postgresql://", values[spec["url_env"]])
    get = lambda key: values.get(spec.get(key) or "", "")
    user, password = quote(get("user_env"), safe=""), quote(get("password_env"), safe="")
    auth = user + (f":{password}" if password else "")
    host = get("host_env")
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"  # IPv6 literal
    return f"postgresql://{auth}@{host}:{get('port_env') or '5432'}/{quote(get('name_env'), safe='')}"


def looks_local(host):
    # limit: a dotless host passes (a compose service like `db`), even one that resolves to a remote server
    host = (host or "").strip("[]").lower()
    return (host in ("localhost", "::1", "host.docker.internal") or host.startswith("127.")
            or (host != "" and "." not in host and ":" not in host))  # a compose service name like `db`


def resolves(host):
    try:
        socket.getaddrinfo(host, None)
        return True
    except (socket.gaierror, UnicodeError):
        return False


def reachability(name, spec, uri):
    """None if host:port accepts a TCP connection, else what the user must fix (never contains the password)."""
    parts = urlsplit(uri)
    host, port = parts.hostname or "localhost", parts.port or 5432
    where = f"`{host}:{port}`" if spec["local"] else "the configured host"
    if "." not in host and ":" not in host and host != "localhost" and not resolves(host):
        return (f"database '{name}': host `{host}` does not resolve on this machine — it looks like a compose "
                f"service name. dbmcp runs on the host, not inside the compose network, so "
                f"the database URL needs the host-side address: localhost and the port the container "
                f"publishes (e.g. postgresql://<user>:<password>@localhost:<DB_HOST_PORT>/<dbname>). The owner "
                f"repo's .env.example usually has this form. Ask the user to change it, then run "
                f"`.claude/angon/bin/dbmcp check {name}`.")
    try:
        socket.create_connection((host, port), timeout=3).close()
        return None
    except OSError as exc:
        hint = ("Is the database container running? Start the stack (e.g. `make up`, or `docker compose up -d "
                "db` through envrun) and check that the port is published." if spec["local"] else
                "Check the network path (VPN, bastion, security group) and the port.")
        return f"database '{name}': nothing accepts connections on {where} ({exc.strerror or exc}). {hint}"


def connect_env(name, probe=True):
    """-> (spec, env for the child process with DATABASE_URI) or exit 1 with instructions."""
    spec = database(name)
    values, source = env_values(spec)
    missing = missing_names(spec, values)
    if missing:
        die(instructions(name, spec, values, source), 1)
    uri = build_uri(spec, values)
    problem = probe and reachability(name, spec, uri)
    if problem:
        die(problem, 1)
    return spec, {**values, "DATABASE_URI": uri}


def main(argv=None, project_dir=None):
    global PROJECT_DIR
    PROJECT_DIR = Path(project_dir)
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd, args = argv[0], argv[1:]
    if cmd == "list":
        for name, spec in sorted(config().items()):
            spec = database(name)
            source = env_values(spec)[1]
            print(f"{name}: {spec.get('engine', 'postgres')}, {spec['access']}, "
                  f"{'local' if spec['local'] else 'remote'}, env from {source} "
                  f"({', '.join(n for _, n in required_names(spec))}), map {spec['map']}")
        return 0
    if not args:
        die(f"usage: dbmcp {cmd} <db>")
    name = args[0]
    if cmd == "check":
        spec = database(name)
        values, source = env_values(spec)
        missing = missing_names(spec, values)
        if missing:
            print(instructions(name, spec, values, source))
            return 1
        uri = build_uri(spec, values)
        host = urlsplit(uri).hostname
        print(f"database '{name}': all env var names are set ({', '.join(n for _, n in required_names(spec))}); "
              f"access {spec['access']}, {'local' if spec['local'] else 'remote'}.")
        if spec["local"] and not looks_local(host):
            print("warning: configured as local, but the host does not look local; --rw will be refused.")
        if not spec["local"] and spec["access"] == "read_only":
            print("Remote database: make sure the credentials are a read-only endpoint/role.")
        problem = reachability(name, spec, uri)
        if problem:
            print(problem)
            return 1
        print("The server accepts connections.")
        return 0
    if cmd == "serve":
        rw = "--rw" in args[1:]
        spec, env = connect_env(name, probe=False)
        if rw:
            host = urlsplit(env["DATABASE_URI"]).hostname
            if spec["access"] != "read_write" or spec["local"] is not True:
                die(f"database '{name}' is not a local read_write database; --rw refused")
            if not looks_local(host):
                die(f"database '{name}' is marked local but its host does not look local; --rw refused")
        problem = reachability(name, spec, env["DATABASE_URI"])
        if problem:
            die(problem, 1)
        mode = "unrestricted" if rw else "restricted"
        command = ["uvx", *POSTGRES_MCP_WITH, POSTGRES_MCP, f"--access-mode={mode}"]
        os.execvpe(command[0], command, env)
    if cmd == "map":
        spec, env = connect_env(name)
        command = ["uv", "run", "--no-project", "--quiet", "--with", PSYCOPG, "python",
                   str(PROJECT_DIR / ".claude/angon/bin/dbmap.py"), name, str(PROJECT_DIR / spec["map"])]
        os.chdir(PROJECT_DIR)
        os.execvpe(command[0], command, env)
    die(f"unknown command '{cmd}' (list, check, serve, map)")

