import importlib.util
import json
import os
import re
import socket
import sys

import pytest

from conftest import TOOLING, TWO_REPOS, git_repo, run

DATABASES = {
    "local": {"engine": "postgres", "local": True, "access": "read_write",
              "url_env": "DATABASE_URL", "owner_repo": "api"},
    "prod": {"engine": "postgres", "local": False, "access": "read_only",
             "host_env": "PROD_DB_HOST", "port_env": "PROD_DB_PORT", "name_env": "PROD_DB_NAME",
             "user_env": "PROD_DB_USER", "password_env": "PROD_DB_PASSWORD", "owner_repo": "api"},
}
MODULES = ["core", "tasks", "env", "db", "permissions", "session-status"]


def load(path, name):
    from importlib.machinery import SourceFileLoader
    loader = SourceFileLoader(name, str(path))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(module)
    return module


@pytest.fixture
def proj(project):
    git_repo(project.root / "svc-api", {"app/main.py": "x = 1\n"})
    git_repo(project.root / "svc-web")
    project.config(modules=MODULES, repos=TWO_REPOS, databases=DATABASES)
    project.angon("render")
    return project


def env_file(proj, db, text):
    """local: the owner repo's .env; prod (remote): the system env the dbmcp process starts with."""
    if db == "local":
        (proj.root / "svc-api/.env").write_text(text)
    else:
        proj.sysenv = {k: v.strip("'") for k, v in (line.split("=", 1) for line in text.splitlines())}


def dbmcp(proj, *args, path_dir=None):
    env = dict(getattr(proj, "sysenv", {}))
    if path_dir:
        env["PATH"] = f"{path_dir}{os.pathsep}{os.environ['PATH']}"
    return run([sys.executable, str(proj.root / ".claude/angon/bin/dbmcp"), *args], env=env, check=False)


def fake_bin(tmp_path, name):
    """A fake executable that records its argv and DATABASE_URI as JSON."""
    d = tmp_path / "fakebin"
    d.mkdir(exist_ok=True)
    out = tmp_path / f"{name}.json"
    script = d / name
    script.write_text(f"#!{sys.executable}\nimport json, os, sys\n"
                      f"json.dump({{'argv': sys.argv[1:], 'uri': os.environ.get('DATABASE_URI'), 'cwd': os.getcwd()}},"
                      f" open({str(out)!r}, 'w'))\n")
    script.chmod(0o755)
    return d, out


@pytest.fixture
def pg_port():
    """A local TCP listener standing in for a running Postgres (dbmcp only probes host:port)."""
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen()
    yield sock.getsockname()[1]
    sock.close()


# ---------------------------------------------------------------- render

def test_render_specialist_servers_permissions_and_index(proj):
    agent = proj.read(".claude/agents/angon-db-specialist.md")
    front = agent.split("---")[1]
    assert re.findall(r"^  - ([\w-]+):$", front, re.M) == ["angon-local_ro", "angon-local_rw", "angon-prod_ro"]
    args = [json.loads(m) for m in re.findall(r"^      args: (.*)$", front, re.M)]
    assert args[0] == ["-c", 'exec "${CLAUDE_PROJECT_DIR:-.}/.claude/angon/bin/dbmcp" serve local']
    assert args[1][1].endswith("serve local --rw") and args[2][1].endswith("serve prod")
    assert "disallowedTools: Edit, Write, NotebookEdit" in front and "{{" not in agent

    perms = json.loads(proj.read(".claude/settings.json"))["permissions"]
    assert {"mcp__angon-local_ro__*", "mcp__angon-prod_ro__*", "Bash(.claude/angon/bin/dbmcp check *)"} <= set(perms["allow"])
    assert [a for a in perms["ask"] if a.startswith("mcp__")] == ["mcp__angon-local_rw__*"]  # + git level rules
    assert not any("_rw" in a for a in perms["allow"])

    index = proj.read("docs/db/README.md")
    assert "GENERATED" in index and "| system env: PROD_DB_HOST, PROD_DB_PORT" in index
    assert "| `local` | postgres | `svc-api/.env`: DATABASE_URL | read_write | yes | api | `docs/db/local/schema.md` |" in index
    assert "not a Postgres installed in the system" in index
    claude = proj.read("CLAUDE.md")
    assert "## Databases" in claude and "`angon-local_rw` (writes ask the user)" in claude
    assert "published port — not a Postgres installed in the system); values from `svc-api/.env`" in claude
    assert "`prod` — read_only, remote: values from the system env (exported by the user)" in claude
    assert proj.exists(".claude/skills/angon-update-db-map/SKILL.md")
    assert "docs/db/README.md" in json.loads(proj.read(".claude/angon/manifest.json"))["files"]


def test_db_without_permissions_module_still_asks_for_writes(project):
    project.config(modules=["core", "env", "db"], repos=TWO_REPOS, databases=DATABASES)
    project.angon("render")
    perms = json.loads(project.read(".claude/settings.json"))["permissions"]
    assert perms["ask"] == ["mcp__angon-local_rw__*"]


@pytest.mark.parametrize("change, error", [
    ({"prod": {**DATABASES["prod"], "access": "read_write"}}, "read_write is allowed only for a local"),
    ({"local": {**DATABASES["local"], "local": "yes"}}, "read_write is allowed only for a local"),
    ({"x": {}}, "set 'url_env', or the component names host_env, name_env, user_env"),
    ({"x": {"url_env": "U", "host_env": "H"}}, "either 'url_env' or the component"),
    ({"x": {"url_env": "postgresql://u:p@h/db"}}, "is not an env var NAME"),
    ({"Bad-Name": {"url_env": "U"}}, "name must match"),
    ({"x": {"url_env": "U", "env_alias": "e"}}, "'env_alias' was removed in schema 2"),
    ({"x": {"url_env": "U", "local": True}}, "a local database needs 'owner_repo' (or 'env_repo')"),
    ({"x": {"url_env": "U", "local": True, "env_repo": "nope"}}, "env_repo 'nope' is not a repo"),
    ({"x": {"url_env": "U", "env_repo": "api"}}, "a remote database reads only the system env"),
    ({"x": {"url_env": "U", "engine": "mysql"}}, "not supported"),
    ({"x": {"url_env": "U", "map": ".claude/x.md"}}, "under docs/"),
    ({"x": {"url_env": "U", "owner_repo": "nope"}}, "is not a repo name or alias"),
    ({"x": {"url_env": "U", "map": "docs/db/local/schema.md"}}, "its own map path"),
])
def test_databases_config_validation(project, change, error):
    project.config(modules=MODULES, repos=TWO_REPOS, databases={**DATABASES, **change})
    out = project.angon("render", check=False)
    assert out.returncode == 1 and error in out.stderr


def test_db_module_requires_databases(project):
    project.config(modules=MODULES, repos=TWO_REPOS)
    assert "needs a non-empty 'databases' map" in project.angon("render", check=False).stderr


# ---------------------------------------------------------------- dbmcp

def test_check_reports_missing_names_without_values(proj, pg_port):
    out = dbmcp(proj, "check", "prod")
    assert out.returncode == 1
    assert "nothing was done against the database" in out.stdout and "~/.bashrc" in out.stdout
    assert "export PROD_DB_HOST='<hostname or IP>'\n" in out.stdout
    assert "export PROD_DB_PASSWORD='<password, may be empty>'   (optional)" in out.stdout
    assert "Already set" not in out.stdout
    assert "read-only endpoint" in out.stdout  # remote
    env_file(proj, "db_prod", f"PROD_DB_HOST=127.0.0.1\nPROD_DB_PORT={pg_port}\nPROD_DB_NAME=app\n"
                              "PROD_DB_USER=reader\nPROD_DB_PASSWORD=s3cr3t-value\n")
    out = dbmcp(proj, "check", "prod")
    assert out.returncode == 0 and "all env var names are set" in out.stdout
    assert "accepts connections" in out.stdout
    assert "s3cr3t" not in out.stdout + out.stderr and "127.0.0.1" not in out.stdout
    assert dbmcp(proj, "check", "nope").returncode == 2
    listing = dbmcp(proj, "list").stdout
    assert "local: postgres, read_write, local, env from svc-api/.env (DATABASE_URL)" in listing
    assert "prod: postgres, read_only, remote, env from system env" in listing


def test_serve_builds_uri_and_enforces_modes(proj, tmp_path, pg_port):
    fake, out = fake_bin(tmp_path, "uvx")
    env_file(proj, "db_prod", f"PROD_DB_HOST=127.0.0.1\nPROD_DB_PORT={pg_port}\nPROD_DB_NAME=app\n"
                              "PROD_DB_USER=read er\nPROD_DB_PASSWORD='p@ss:w/rd'\n")
    assert dbmcp(proj, "serve", "prod", path_dir=fake).returncode == 0
    got = json.loads(out.read_text())
    assert got["uri"] == f"postgresql://read%20er:p%40ss%3Aw%2Frd@127.0.0.1:{pg_port}/app"
    assert got["argv"] == ["--with", "mcp<2", "postgres-mcp@0.3.0", "--access-mode=restricted"]

    refused = dbmcp(proj, "serve", "prod", "--rw", path_dir=fake)
    assert refused.returncode == 2 and "not a local read_write database" in refused.stderr

    missing = dbmcp(proj, "serve", "local", path_dir=fake)
    assert missing.returncode == 1 and "DATABASE_URL=postgresql://" in missing.stderr
    assert "svc-api/.env" in missing.stderr and "envrun --sync" in missing.stderr

    env_file(proj, "db_local", f"DATABASE_URL=postgresql://u:p@localhost:{pg_port}/app\n")
    assert dbmcp(proj, "serve", "local", "--rw", path_dir=fake).returncode == 0
    assert json.loads(out.read_text())["argv"][-1] == "--access-mode=unrestricted"

    env_file(proj, "db_local", "DATABASE_URL=postgresql://u:p@prod.example.com:5432/app\n")
    refused = dbmcp(proj, "serve", "local", "--rw", path_dir=fake)
    assert refused.returncode == 2 and "does not look local" in refused.stderr
    assert "warning: configured as local" in dbmcp(proj, "check", "local").stdout


def test_map_runs_dbmap_with_uri(proj, tmp_path, pg_port):
    fake, out = fake_bin(tmp_path, "uv")
    env_file(proj, "db_local", f"DATABASE_URL=postgresql+psycopg://u:p@localhost:{pg_port}/app\n")
    assert dbmcp(proj, "map", "local", path_dir=fake).returncode == 0
    got = json.loads(out.read_text())
    assert got["uri"] == f"postgresql://u:p@localhost:{pg_port}/app" and got["cwd"] == str(proj.root)
    assert got["argv"][:5] == ["run", "--no-project", "--quiet", "--with", "psycopg[binary]>=3.2"]
    assert got["argv"][-2:] == ["local", str(proj.root / "docs/db/local/schema.md")]


def test_compose_host_and_stopped_server_are_explained(proj, tmp_path, pg_port):
    fake, out = fake_bin(tmp_path, "uv")
    env_file(proj, "db_local", "DATABASE_URL=postgresql+psycopg://u:s3cr3t@angon-test-compose-db:5432/app\n")
    for result in (dbmcp(proj, "check", "local"), dbmcp(proj, "map", "local", path_dir=fake)):
        text = result.stdout + result.stderr
        assert result.returncode == 1 and "looks like a compose service name" in text and "localhost" in text
        assert "s3cr3t" not in text
    assert not out.exists()

    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        closed = free.getsockname()[1]
    env_file(proj, "db_local", f"DATABASE_URL=postgresql://u:s3cr3t@localhost:{closed}/app\n")
    result = dbmcp(proj, "check", "local")
    assert result.returncode == 1 and f"localhost:{closed}" in result.stdout and "make up" in result.stdout
    assert "s3cr3t" not in result.stdout + result.stderr


def test_looks_local():
    m = load(TOOLING / "components/db/bin/dbmcp", "dbmcp")
    assert all(m.looks_local(h) for h in ("localhost", "127.0.0.1", "::1", "[::1]", "db", "host.docker.internal"))
    assert not any(m.looks_local(h) for h in ("db.example.com", "10.0.0.5", "", None))


# ---------------------------------------------------------------- dbmap (pure parts)

CATALOG = dict(
    relations=[("public", "thought", "r", 120, "One golden thought"), ("public", "tag", "r", -1, None),
               ("audit", "event", "r", 3, None), ("public", "recent", "v", 0, None)],
    columns=[("public", "thought", 1, "id", "bigint", True, None, None, "a", ""),
             ("public", "thought", 2, "text", "text", True, None, "1-500 chars", "", ""),
             ("public", "thought", 3, "tags", "text[]", True, "'{}'::text[]", None, "", ""),
             ("public", "thought", 4, "mood", "mood", False, None, None, "", ""),
             ("public", "tag", 1, "thought_id", "bigint", True, None, None, "", ""),
             ("public", "tag", 2, "name", "text", True, None, None, "", ""),
             ("audit", "event", 1, "id", "integer", True, None, None, "", ""),
             ("public", "recent", 1, "id", "bigint", False, None, None, "", "")],
    constraints=[("public", "thought", "thought_pkey", "p", ["id"], None, None, [], " ", ""),
                 ("public", "tag", "tag_pkey", "p", ["thought_id", "name"], None, None, [], " ", ""),
                 ("public", "tag", "tag_thought_fk", "f", ["thought_id"], "public", "thought", ["id"], "c", ""),
                 ("public", "thought", "len", "c", ["text"], None, None, [], " ",
                  "CHECK (char_length(text) <= 500)")],
    indexes=[("public", "thought", "thought_day_idx", False,
              "CREATE INDEX thought_day_idx ON public.thought USING btree (day) WHERE (day IS NOT NULL)")],
    enums=[("public", "mood", ["good", "great"])],
)


def dbmap():
    return load(TOOLING / "components/db/bin/dbmap.py", "dbmap")


def test_dbmap_model_and_markdown():
    m = dbmap()
    model = m.build_model("local", "18.0", "abc123", **CATALOG)
    assert list(model["tables"]) == ["audit.event", "recent", "tag", "thought"]
    t = model["tables"]["thought"]
    assert t["primary_key"] == ["id"] and t["columns"][0]["default"] == "identity"
    assert model["tables"]["tag"]["foreign_keys"] == [
        {"columns": ["thought_id"], "ref_table": "thought", "ref_columns": ["id"], "on_delete": "cascade"}]
    assert t["indexes"][0] == {"name": "thought_day_idx", "unique": False, "method": "btree", "columns": "day",
                               "include": None, "where": "(day IS NOT NULL)"}
    md = m.render_md(model, "docs/db/local/schema.md")
    assert "alembic revision: `abc123`" in md and "`docs/db/local/schema.json`" in md
    assert "## thought ~120 rows — One golden thought" in md
    assert "- id bigint ! =identity PK" in md and "- text text ! — 1-500 chars" in md
    assert "- tags text[] ! ='{}'::text[]" in md and "- mood mood\n" in md
    assert "- thought_id bigint ! → thought.id (on delete cascade)" in md
    assert "PK (thought_id, name)" in md and "IDX thought_day_idx btree (day) WHERE (day IS NOT NULL)" in md
    assert "## tag ~? rows" in md and "## recent (view)\n" in md and "## audit.event ~3 rows" in md
    assert "- mood: good, great" in md


def test_dbmap_diff_summary():
    m = dbmap()
    old = m.build_model("local", "18.0", "abc", **CATALOG)
    assert m.diff_summary(None, old) == "first map: 4 tables/views, 1 enums"
    assert m.diff_summary(old, old) == "no schema changes"
    cat = {**CATALOG, "relations": CATALOG["relations"][:2] + [("public", "user", "r", 0, None)],
           "columns": [c for c in CATALOG["columns"] if c[3] != "mood"]
           + [("public", "thought", 5, "day", "date", True, None, None, "", ""),
              ("public", "user", 1, "id", "int", True, None, None, "", "")]}
    cat["columns"] = [c if c[3] != "text" else c[:4] + ("varchar(500)",) + c[5:] for c in cat["columns"]]
    new = m.build_model("local", "18.0", "def", **cat)
    summary = m.diff_summary(old, new)
    assert "added: user" in summary and "removed: audit.event, recent" in summary
    assert "thought: +day, -mood, ~text (text→varchar(500))" in summary
    assert "alembic revision: abc → def" in summary


def test_dbmap_requires_uri(tmp_path):
    out = run([sys.executable, str(TOOLING / "components/db/bin/dbmap.py"), "local", str(tmp_path / "s.md")],
              env={"DATABASE_URI": ""}, check=False)
    assert out.returncode == 2 and "dbmcp map" in out.stderr


# ---------------------------------------------------------------- session status

def migration(repo, rev, down):
    d = repo / "alembic/versions"
    d.mkdir(parents=True, exist_ok=True)
    (repo / "alembic/env.py").write_text("")
    down_src = "None" if down is None else repr(down)
    (d / f"{rev}_m.py").write_text(f'revision: str = "{rev}"\ndown_revision: Union[str, None] = {down_src}\n')


def test_session_status_flags_db_maps(proj):
    out = proj.hook("session_status.py", {}).stdout
    assert "db local: never mapped (run /angon-update-db-map local)" in out
    api = proj.root / "svc-api"
    migration(api, "a1", None)
    migration(api, "b2", "a1")
    for name, rev in (("local", "a1"), ("prod", "b2")):
        (proj.root / f"docs/db/{name}").mkdir(parents=True, exist_ok=True)
        (proj.root / f"docs/db/{name}/schema.json").write_text(json.dumps({"alembic_revision": rev}))
    out = proj.hook("session_status.py", {}).stdout
    assert "db local: map at alembic revision a1, migrations head in svc-api is b2" in out
    assert "db prod" not in out


def test_alembic_heads_branches(tmp_path):
    m = load(TOOLING / "components/session-status/hooks/session_status.py", "session_status")
    assert m.alembic_heads(str(tmp_path)) is None
    migration(tmp_path, "a", None)
    migration(tmp_path, "b", "a")
    migration(tmp_path, "c", "a")
    assert m.alembic_heads(str(tmp_path)) == ["b", "c"]
    migration(tmp_path, "d", ("b", "c"))
    assert m.alembic_heads(str(tmp_path)) == ["d"]


# ---------------------------------------------------------------- live Postgres (opt-in)

@pytest.mark.skipif(not os.environ.get("ANGON_TEST_PG_URI"), reason="set ANGON_TEST_PG_URI to a throwaway Postgres")
def test_dbmap_against_live_postgres(tmp_path):
    uri = os.environ["ANGON_TEST_PG_URI"]
    sql = tmp_path / "schema.sql"
    sql.write_text("""
DROP SCHEMA IF EXISTS public CASCADE; DROP SCHEMA IF EXISTS audit CASCADE;
CREATE SCHEMA public; CREATE SCHEMA audit;
CREATE TYPE mood AS ENUM ('good', 'great');
CREATE TABLE thought (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  text text NOT NULL CHECK (char_length(text) <= 500), tags text[] NOT NULL DEFAULT '{}',
  day date NOT NULL, mood mood, created_at timestamptz NOT NULL DEFAULT now());
COMMENT ON TABLE thought IS 'One golden thought';
CREATE INDEX thought_day_idx ON thought (day) WHERE day IS NOT NULL;
CREATE TABLE tag (thought_id bigint REFERENCES thought(id) ON DELETE CASCADE, name text NOT NULL,
  PRIMARY KEY (thought_id, name), UNIQUE (name, thought_id));
CREATE TABLE audit.event (id serial PRIMARY KEY);
CREATE VIEW recent AS SELECT id, text FROM thought;
CREATE TABLE alembic_version (version_num varchar(32) PRIMARY KEY); INSERT INTO alembic_version VALUES ('rev42');
""")
    setup = ("import psycopg, sys\nwith psycopg.connect(sys.argv[1], autocommit=True) as c:\n"
             "    c.execute(open(sys.argv[2]).read())\n")
    uv = ["uv", "run", "--no-project", "--quiet", "--with", "psycopg[binary]>=3.2", "python"]
    run(uv + ["-c", setup, uri, str(sql)])
    out = run(uv + [str(TOOLING / "components/db/bin/dbmap.py"), "local", str(tmp_path / "db/schema.md")],
              env={"DATABASE_URI": uri}, cwd=tmp_path)
    assert "alembic revision rev42" in out.stdout and "first map" in out.stdout
    md = (tmp_path / "db/schema.md").read_text()
    assert "- id bigint ! =identity PK" in md and "CHECK ((char_length(text) <= 500))" in md
    assert "- thought_id bigint ! → thought.id (on delete cascade)" in md
    assert "UQ (name, thought_id)" in md and "IDX thought_day_idx btree (day) WHERE (day IS NOT NULL)" in md
    assert "## audit.event" in md and "## recent (view)" in md and "- mood: good, great" in md
    assert "- created_at timestamp with time zone ! =now()" in md
    model = json.loads((tmp_path / "db/schema.json").read_text())
    assert model["alembic_revision"] == "rev42" and "alembic_version" not in model["tables"]
    assert "- id integer ! =serial PK" in md
    again = run(uv + [str(TOOLING / "components/db/bin/dbmap.py"), "local", str(tmp_path / "db/schema.md")],
                env={"DATABASE_URI": uri}, cwd=tmp_path)
    assert "no schema changes" in again.stdout
