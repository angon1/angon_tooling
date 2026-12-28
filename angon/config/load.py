"""Loading and validating `.claude/angon.config.json`: one accessor per config section, each dies with one error."""
import json
import re
from pathlib import Path

from angon.config.base import CONFIG_REL, WORK_DIRS, die
from angon.contracts import registry
from angon.tasks.gate import RESERVED
from angon.tasks.store import TaskError, base_branch, git_root, stacked_tasks


SCHEMA_VERSION = 3
MIGRATE_FROM_1 = """the config is schema_version 1; schema 2 changed the env model and added the layout. Edit a copy
(notes/angon.config.draft.json), then `angon.py apply-config notes/angon.config.draft.json` and render:
  1. "schema_version": 2
  2. databases: delete every "env_alias". A local database reads its variables from its repo's .env
     (owner_repo, or "env_repo"); a remote one (local: false) only from the system env (export in ~/.bashrc).
  3. move the values from envs/*.env into each repo's gitignored .env yourself, then delete envs/
     (`.claude/angon/bin/envrun --sync <repo>` creates a repo's .env from its .env.example).
  4. optional: "system_env": {"<key>": "<ENV_VAR_NAME>"} for remote resources (QA/staging, external API keys);
     "layout": {...} when tasks/notes/docs live in a repo; "workflow": "trunk" on a repo without task branches;
     "commit_format": "[{task_id}] {short description}" (GitHub links "#0001" to PR/issue #1)."""


MIGRATE_FROM_2 = """the config is schema_version 2; schema 3 replaced "modules" by packages and components and
renamed two repo keys (stack profiles are now stacks). A project with angon_local/ moves it to the new layout first
(CHANGELOG "Migration from 0.6.0", step 2). Then edit a copy (notes/angon.config.draft.json):
  1. "schema_version": 3
  2. "modules" -> "packages": [] and "components": <the same list> (renders the same set), or name packages
     and presets from angon_tooling/packages.json instead (e.g. "packages": ["recommended"])
  3. in every repo: "profiles" -> "stacks" (the knowledge files, now stacks/<name>.md)
  4. in every repo: "stack" -> "tech" (the detected technology tokens)
and run `angon.py apply-config notes/angon.config.draft.json`, then render right away.
Details: CHANGELOG "Migration from 0.6.0" (step 3)."""
MODULES_RENAMED = ("'modules' is now 'packages' and 'components' (schema 3, ADR 0021): \"packages\": [] plus "
                   "\"components\" with the same list renders the same; or name packages and presets from "
                   "angon_tooling/packages.json (CHANGELOG \"Migration from 0.6.0\")")
RENAMED_REPO_KEYS = {"profiles": "stacks", "stack": "tech"}  # schema 2 -> 3
REMOVED_HUD_KEYS = ("usage_warn_at", "usage_warn_at_high_context", "usage_warn_at_weekly")  # task #0145


# role -> default model. Aliases make Claude Code use the newest model of that family, so no ID goes stale.
MODEL_ROLES = {
    "coordinator": "opus",    # .claude/settings.json "model": the session in project_dir (null = the user's own choice)
    "specialists": "sonnet",  # angon-<alias>-specialist per repo + angon-db-specialist
    "helpers": "haiku",       # angon-code-searcher, angon-log-reader
}
MODEL_ALIASES = ("opus", "sonnet", "haiku", "fable")
MODEL_ID_RE = re.compile(r"^claude-[a-z0-9][a-z0-9.-]*(\[1m\])?$")  # a pinned ID, e.g. claude-sonnet-5-5
SPEC_FRAMEWORKS = ("openspec", "speckit")  # repos[].spec: the repo's own spec-driven setup, detected by spec_scan()


def load_config(project_dir, path=None, partial=False):
    """The validated config. `partial` (init-step reading a draft): an absent project_name, packages or repos is
    not fatal."""
    path = path or project_dir / CONFIG_REL
    if not path.exists():
        die(f"{path} not found — run the angon-init skill first")
    try:
        cfg = json.loads(path.read_text())
    except ValueError as exc:
        die(f"{path} is not valid JSON: {exc}")
    if cfg.get("schema_version") == 1:
        die(MIGRATE_FROM_1)
    if cfg.get("schema_version") == 2:
        die(MIGRATE_FROM_2)
    if cfg.get("schema_version") != SCHEMA_VERSION:
        die(f"unsupported schema_version {cfg.get('schema_version')!r} (expected {SCHEMA_VERSION})")
    if "modules" in cfg:
        die(MODULES_RENAMED)
    for key in REMOVED_HUD_KEYS:
        if key in (cfg.get("hud") or {}):
            die(f"hud.{key} was removed: the usage warn levels are fixed (5h 90 %, 85 % above 200k context, weekly "
                f"90 %); delete the key (CHANGELOG, task #0145)")
    for key, empty in (("project_name", ""), ("packages", []), ("repos", [])):
        if key not in cfg:
            if not partial:
                die(f"config is missing '{key}'")
            cfg[key] = empty
    for key, what in (("packages", "package or preset names (packages.json; [] for none)"),
                      ("components", "component names")):
        value = cfg.get(key, [])
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            die(f"{key} must be a list of {what}")
    conv_git = (cfg.get("conventions") or {}).get("git", DEFAULT_GIT_LEVEL)
    if conv_git not in GIT_LEVELS:
        die(f"conventions.git must be one of {', '.join(GIT_LEVELS)} (the project's default git level; a repo's "
            f"own `git` overrides it), not {conv_git!r}")
    work_mode = (cfg.get("conventions") or {}).get("work_mode", DEFAULT_WORK_MODE)
    if work_mode not in WORK_MODES:
        die(f"conventions.work_mode must be one of {', '.join(WORK_MODES)} (where work comes from), not {work_mode!r}")
    conv_base = (cfg.get("conventions") or {}).get("base_branch")
    if conv_base is not None and not (isinstance(conv_base, str) and conv_base):
        die("conventions.base_branch must be a non-empty branch name (absent: main)")
    try:
        stacked_tasks(cfg)
    except TaskError as exc:
        die(str(exc))
    for r in cfg["repos"]:
        r.setdefault("git", conv_git)  # in memory only: apply-config and export-setup write the file as written
        for old, new in RENAMED_REPO_KEYS.items():
            if old in r:
                die(f"repo '{r['name']}': '{old}' is now '{new}' (schema 3, CHANGELOG \"Migration from 0.6.0\")")
        if r.get("workflow", "branches") not in ("branches", "trunk"):
            die(f"repo '{r['name']}': workflow must be 'branches' (task branches, default) or 'trunk' (work on "
                f"the base branch)")
        if git_level(r) not in GIT_LEVELS:
            die(f"repo '{r['name']}': git must be one of {', '.join(GIT_LEVELS)} (how much git the agents do "
                f"without asking; default commit)")
        if r.get("base_branch") is not None and not (isinstance(r["base_branch"], str) and r["base_branch"]):
            die(f"repo '{r['name']}': base_branch must be a non-empty branch name (or null: conventions.base_branch)")
        if r.get("lint_command") is not None and not isinstance(r["lint_command"], str):
            die(f"repo '{r['name']}': lint_command must be a command string (or null)")
        if r.get("model") is not None:
            check_model(r["model"], f"repo '{r['name']}': model")
        if r.get("spec") not in (None, "none") + SPEC_FRAMEWORKS:
            die(f"repo '{r['name']}': spec must be one of {', '.join(SPEC_FRAMEWORKS)} (or none)")
    if not isinstance((cfg.get("openspec") or {}).get("command", "openspec"), str):
        die('openspec.command must be a command string (e.g. "openspec" or "npx -y @fission-ai/openspec@1.14.1")')
    parts(project_dir, cfg)
    worktrees(cfg)
    close_checks(cfg)
    system_env(cfg)
    env_access(cfg)
    layout(cfg)
    models(cfg)
    contracts(cfg)
    claude_md_words_soft_limit(cfg)
    hud_cost_warn_usd(cfg)
    hud_prs(cfg)
    return cfg


CHECK_NAME_RE = re.compile(r"^[a-z][a-z0-9-]{0,30}$")


def parts(project_dir, cfg):
    """Monorepo parts (ADR 0026): stop on repo paths that are equal or nested, or on parts of one git root with
    different base branches (fresh-main and PRs use one base per root); set each repo's derived `git_root` (in
    memory only)."""
    seen = []
    for r in cfg["repos"]:
        path = Path(r.get("path", r["name"])).parts
        for name, other in seen:
            short = min(len(path), len(other))
            if path[:short] == other[:short]:
                die(f"repo '{r['name']}' ({'/'.join(path)}) and repo '{name}' ({'/'.join(other)}): repo paths "
                    f"overlap (equal, or one inside the other); every repo, monorepo parts included, needs a "
                    f"path of its own")
        seen.append((r["name"], path))
        r["git_root"] = git_root(project_dir, "/".join(path))
    bases = {}
    for r in cfg["repos"]:
        bases.setdefault(r["git_root"], []).append((r["name"], base_branch(cfg, r["name"])))
    for root, named in bases.items():
        if len({base for _, base in named}) > 1:
            die(f"parts of git root '{root}' have different base branches: "
                f"{', '.join(f'{name} ({base})' for name, base in named)}; one git repo has one base branch, so "
                f"set the same repos[].base_branch (or conventions.base_branch) on all of them")


def worktrees(cfg):
    """repos[].worktrees (ADR 0029): an int >= 2, not on a trunk repo, the same on every part of one git root, and no
    two worktree roots with one dir name (their slot names would collide)."""
    for r in cfg["repos"]:
        n = r.get("worktrees")
        if n is None:
            continue
        if not isinstance(n, int) or n < 2:  # True is 1: rejected too; null = absent
            die(f"repo '{r['name']}': worktrees must be an integer >= 2 (tasks at once on its git root, each in its "
                f"own worktree; absent = one at a time)")
        if r.get("workflow") == "trunk":
            die(f"repo '{r['name']}': a trunk repo (workflow \"trunk\") works on the base branch and cannot have "
                f"worktrees")
    by_root = {}
    for r in cfg["repos"]:
        by_root.setdefault(r["git_root"], []).append((r["name"], r.get("worktrees")))
    for root, named in by_root.items():
        if len({n for _, n in named}) > 1:
            die(f"parts of git root '{root}' have different worktrees: "
                f"{', '.join(f'{name} ({n or 'none'})' for name, n in named)}; set the same repos[].worktrees on all "
                f"of them")
    names = {}  # slots are worktrees/<root dir name>-<k>: two roots with one dir name would share them
    for root, named in by_root.items():
        if named[0][1]:
            other = names.setdefault(Path(root).name, root)
            if other != root:
                die(f"git roots '{other}' and '{root}' both have worktrees and the dir name '{Path(root).name}': "
                    f"their slots worktrees/{Path(root).name}-<k> would collide; rename one dir or drop "
                    f"repos[].worktrees on one of them")


def close_checks(cfg):
    """Validate repos[].close_checks and repos[].test_paths (ADR 0017); every finding in one error."""
    findings = []
    for r in cfg["repos"]:
        where = f"repo '{r['name']}'"
        checks = r.get("close_checks", [])
        if not isinstance(checks, list):
            findings.append(f"{where}: close_checks must be a list of {{name, command, paths}}")
            checks = []
        names = []
        for i, c in enumerate(checks):
            at = f"{where}: close_checks[{i}]"
            if not isinstance(c, dict):
                findings.append(f"{at} must be an object {{name, command, paths}}")
                continue
            name = c.get("name")
            if not isinstance(name, str) or not CHECK_NAME_RE.match(name):
                findings.append(f"{at}: name must match [a-z][a-z0-9-]{{0,30}}")
            elif name in RESERVED:
                findings.append(f"{at}: name '{name}' is reserved ({', '.join(RESERVED)})")
            elif name in names:
                findings.append(f"{at}: name '{name}' is used twice")
            names.append(name)
            if not isinstance(c.get("command"), str) or not c["command"].strip():
                findings.append(f"{at}: command must be a non-empty command string")
            if "paths" in c and not (isinstance(c["paths"], list) and all(isinstance(g, str) for g in c["paths"])):
                findings.append(f"{at}: paths must be a list of globs (absent: any change)")
        paths = r.get("test_paths", [])
        if not (isinstance(paths, list) and all(isinstance(g, str) for g in paths)):
            findings.append(f"{where}: test_paths must be a list of globs ([] turns the test-paths check off)")
    if findings:
        die("close checks are invalid:\n  " + "\n  ".join(findings))


def contracts(cfg):
    """Validate the optional contract registry (ADR 0013); every finding in one error."""
    findings = registry.validate(cfg)
    if findings:
        die("contracts: the registry is invalid:\n  " + "\n  ".join(findings))


DEFAULT_CLAUDE_MD_WORDS_SOFT_LIMIT = 3000  # above a `recommended` render (about 2600 words), task #0132


def claude_md_words_soft_limit(cfg):
    """core.claude_md_words_soft_limit: render warns (never fails) when CLAUDE.md has more words."""
    value = (cfg.get("core") or {}).get("claude_md_words_soft_limit", DEFAULT_CLAUDE_MD_WORDS_SOFT_LIMIT)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        die(f"core.claude_md_words_soft_limit must be a positive integer (the soft word limit of CLAUDE.md; "
            f"default {DEFAULT_CLAUDE_MD_WORDS_SOFT_LIMIT}), not {value!r}")
    return value


def hud_cost_warn_usd(cfg):
    """hud.cost_warn_usd: the session cost (USD) at which the HUD shows it bold red; null or absent: no warn level."""
    value = (cfg.get("hud") or {}).get("cost_warn_usd")
    if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0):
        die(f"hud.cost_warn_usd must be a positive number (USD; the HUD shows the session cost yellow from 70 % of it "
            f"and bold red at or over it; null for none), not {value!r}")


def hud_prs(cfg):
    """hud.pr_authors: the authors whose PRs the HUD shows (null or absent: all); hud.max_prs: how many PR lines;
    hud.show_failed_checks: whether a PR line names the failed checks; hud.short_pr_links: whether it starts with a
    linked number instead of the URL."""
    hud = cfg.get("hud") or {}
    authors = hud.get("pr_authors")
    if authors is not None and not (isinstance(authors, list) and authors
                                    and all(isinstance(a, str) and a.strip() for a in authors)):
        die(f'hud.pr_authors must be a non-empty list of GitHub logins and/or "@me" (the HUD shows only their PRs; '
            f"null for all), not {authors!r}")
    limit = hud.get("max_prs", 3)
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
        die(f"hud.max_prs must be an integer >= 0 (how many PR lines the HUD shows; default 3, 0 hides them), "
            f"not {limit!r}")
    checks = hud.get("show_failed_checks", False)
    if not isinstance(checks, bool):
        die(f"hud.show_failed_checks must be true or false (whether the HUD's PR lines name the failed checks; "
            f"default false), not {checks!r}")
    short = hud.get("short_pr_links", False)
    if not isinstance(short, bool):
        die(f"hud.short_pr_links must be true or false (whether the HUD's PR lines show a linked number instead of the "
            f"URL; default false), not {short!r}")


def models(cfg):
    """{role: model} from `models`, defaults from MODEL_ROLES. The old `specialists.model` still counts."""
    raw = cfg.get("models") or {}
    if not isinstance(raw, dict):
        die('models must be a map {"coordinator": ..., "specialists": ..., "helpers": ...}')
    unknown = sorted(set(raw) - set(MODEL_ROLES))
    if unknown:
        die(f"models: unknown role(s) {', '.join(unknown)} (known: {', '.join(MODEL_ROLES)})")
    legacy = (cfg.get("specialists") or {}).get("model")
    out = {}
    for role, default in MODEL_ROLES.items():
        value = raw.get(role, legacy or default) if role == "specialists" else raw.get(role, default)
        if role == "coordinator" and value is None:
            out[role] = None
            continue
        out[role] = check_model(value, f"models.{role}", subagent=role != "coordinator")
    return out


def check_model(value, where, subagent=True):
    if not (value in MODEL_ALIASES or (subagent and value == "inherit")
            or (isinstance(value, str) and MODEL_ID_RE.match(value))):
        die(f"{where}: {value!r} is not {', '.join(MODEL_ALIASES)}, "
            + ("inherit (the coordinator's model)" if subagent else "null (the user's own model)")
            + " or a model ID (claude-...)")
    return value


SYSTEM_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,40}$")


def system_env(cfg):
    """{key: ENV_VAR_NAME} for remote resources whose values live in the user's system env (never in files)."""
    raw = cfg.get("system_env") or {}
    if not isinstance(raw, dict):
        die("system_env must be a map {\"<key>\": \"<ENV_VAR_NAME>\"}")
    for key, name in raw.items():
        if not SYSTEM_KEY_RE.match(key):
            die(f"system_env: key {key!r} must match {SYSTEM_KEY_RE.pattern}")
        if not isinstance(name, str) or not ENV_NAME_RE.match(name):
            die(f"system_env.{key}: {name!r} is not an env var NAME (values never go in the config)")
    return raw


DEFAULT_ENV_ACCESS = "forbidden"
ENV_ACCESS = {  # strictest first; the env guard reads the same values (ADR 0007)
    "forbidden": "no env file is open: values only through `envrun`",
    "local": "only the repo's gitignored `.env.local` may be read and written; `.env` stays closed",
    "allowed": "the repo's env files may be read and edited, its values printed",
}


def env_access(cfg):
    """(default, {repo name: mode}) from `env.access` and `repos[].env_access` (default forbidden)."""
    raw = cfg.get("env", {})
    allowed = ", ".join(ENV_ACCESS)
    if not isinstance(raw, dict) or set(raw) - {"access"}:
        die(f'env must be a map {{"access": ...}} with one of {allowed}')
    default = raw.get("access", DEFAULT_ENV_ACCESS)
    if default not in ENV_ACCESS:
        die(f"env.access: {default!r} is not one of {allowed}")
    modes = {}
    for r in cfg["repos"]:
        modes[r["name"]] = r.get("env_access", default)
        if modes[r["name"]] not in ENV_ACCESS:
            die(f"repo '{r['name']}': env_access {modes[r['name']]!r} is not one of {allowed}")
    return default, modes


def env_access_list(cfg):
    """The access line of the env section of CLAUDE.md: the project default, each repo's mode, and what each mode in
    use means (task #0139: one line per mode, not per repo)."""
    default, modes = env_access(cfg)
    if all(m == default for m in modes.values()):
        line = f"- Env access: `{default}` for the project and every repo (also the process env, env files outside repos)."
    else:
        repos = ", ".join(f"`{r.get('path', r['name'])}/` `{modes[r['name']]}`" for r in cfg["repos"])
        line = (f"- Env access: project default `{default}` (also the process env, env files outside repos); "
                f"{repos}.")
    used = {default, *modes.values()}
    return "\n".join([line] + [f"  - `{m}`: {text}" for m, text in ENV_ACCESS.items() if m in used])


def env_deny_rules(cfg):
    """Permission deny rules for Read of `.env`: one global rule unless a repo is `allowed`, then per other repo."""
    _, modes = env_access(cfg)
    if "allowed" not in modes.values():
        return ["Read(./**/.env)"]
    return [f"Read(./{r.get('path', r['name'])}/**/.env)" for r in cfg["repos"] if modes[r["name"]] != "allowed"]


def layout(cfg):
    """Validated `layout`: where tasks/, notes/, docs/ really live. home = a repo (alias or name) holding them,
    or None (plain dirs in project_dir). With a home, project_dir/<dir> is a symlink into it, so every path
    in the tooling stays tasks/, notes/, docs/."""
    raw = cfg.get("layout") or {}
    if not isinstance(raw, dict) or set(raw) - {"home", "dirs", "tracked", "status_page", "keep_in_project_dir"}:
        die("layout: allowed keys are home, dirs, tracked, status_page, keep_in_project_dir")
    keep = raw.get("keep_in_project_dir") or []
    if not isinstance(keep, list) or not all(isinstance(k, str) and k and "/" not in k for k in keep):
        die("layout.keep_in_project_dir must be a list of top-level names in project_dir (no paths)")
    home = None
    if raw.get("home"):
        home = next((r for r in cfg["repos"] if raw["home"] in (r["name"], repo_alias(r))), None)
        if not home:
            die(f"layout.home {raw['home']!r} is not a repo name or alias")
    dirs = {d: d for d in WORK_DIRS}
    for d, rel in (raw.get("dirs") or {}).items():
        if d not in WORK_DIRS:
            die(f"layout.dirs: {d!r} is not one of {', '.join(WORK_DIRS)}")
        if not home:
            die("layout.dirs needs layout.home (the repo the dirs live in)")
        if not rel or Path(rel).is_absolute() or ".." in Path(rel).parts:
            die(f"layout.dirs.{d} must be a relative path inside the home repo")
        dirs[d] = rel
    tracked = raw.get("tracked") or []
    if tracked and not home:
        die("layout.tracked needs layout.home: project_dir itself is not versioned")
    if set(tracked) - set(WORK_DIRS):
        die(f"layout.tracked: only {', '.join(WORK_DIRS)}")
    page = raw.get("status_page") or "tasks/STATUS.md"
    if not page.endswith(".md") or Path(page).is_absolute() or ".." in Path(page).parts \
            or Path(page).parts[0] not in WORK_DIRS:
        die("layout.status_page must be a .md path under tasks/, notes/ or docs/")
    return {"home": home, "dirs": dirs, "tracked": tracked, "status_page": page, "keep_in_project_dir": keep}


DB_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,30}$")
DB_COMPONENT_ENVS = ("host_env", "port_env", "name_env", "user_env", "password_env")
DB_REQUIRED_COMPONENTS = ("host_env", "name_env", "user_env")
ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def databases(cfg):
    """Validated `databases` config with defaults filled in: [(name, spec)]. Holds env var NAMES only."""
    raw = cfg.get("databases")
    if not isinstance(raw, dict) or not raw:
        die("the db component needs a non-empty 'databases' map in the config")
    repo_names = {r["name"] for r in cfg["repos"]} | {repo_alias(r) for r in cfg["repos"]}
    out = []
    for name, spec in raw.items():
        where = f"databases.{name}"
        if not DB_NAME_RE.match(name):
            die(f"{where}: name must match {DB_NAME_RE.pattern} (it names the MCP servers)")
        spec = {"engine": "postgres", "local": False, "access": "read_only",
                "map": f"docs/db/{name}/schema.md", **spec}
        if spec["engine"] != "postgres":
            die(f"{where}: engine {spec['engine']!r} is not supported (postgres only)")
        if "env_alias" in spec:
            die(f"{where}: 'env_alias' was removed in schema 2 (there is no envs/ dir any more): a local database "
                f"reads its variables from its repo's .env (owner_repo, or env_repo), a remote one from the "
                f"system env")
        if spec["access"] not in ("read_only", "read_write"):
            die(f"{where}: access must be read_only or read_write")
        if spec["access"] == "read_write" and spec["local"] is not True:
            die(f"{where}: read_write is allowed only for a local database ('local': true); use a read-only "
                f"endpoint or a SELECT-only role for remote ones")
        components = [k for k in DB_COMPONENT_ENVS if spec.get(k)]
        if spec.get("url_env") and components:
            die(f"{where}: use either 'url_env' or the component *_env names, not both")
        if not spec.get("url_env"):
            missing = [k for k in DB_REQUIRED_COMPONENTS if not spec.get(k)]
            if missing:
                die(f"{where}: set 'url_env', or the component names {', '.join(missing)} "
                    f"(port_env and password_env are optional)")
        for key in ("url_env",) + DB_COMPONENT_ENVS:
            if spec.get(key) and not ENV_NAME_RE.match(spec[key]):
                die(f"{where}.{key}: {spec[key]!r} is not an env var NAME (values never go in the config)")
        if not str(spec["map"]).startswith("docs/") or ".." in Path(spec["map"]).parts or not spec["map"].endswith(".md"):
            die(f"{where}.map must be a .md path under docs/")
        if spec.get("owner_repo") and spec["owner_repo"] not in repo_names:
            die(f"{where}.owner_repo {spec['owner_repo']!r} is not a repo name or alias")
        if spec["local"]:
            src = spec.get("env_repo") or spec.get("owner_repo")
            if not src:
                die(f"{where}: a local database needs 'owner_repo' (or 'env_repo'): the repo whose .env holds its "
                    f"variables")
            repo = next((r for r in cfg["repos"] if src in (r["name"], repo_alias(r))), None)
            if not repo:
                die(f"{where}.env_repo {src!r} is not a repo name or alias")
            spec["env_file"] = f"{repo.get('path', repo['name'])}/.env"
        elif spec.get("env_repo"):
            die(f"{where}: a remote database reads only the system env (the user exports the variables in "
                f"~/.bashrc); drop 'env_repo'")
        else:
            spec["env_file"] = None
        out.append((name, spec))
    maps = [s["map"] for _, s in out]
    if len(set(maps)) != len(maps):
        die("databases: every database needs its own map path")
    return out


GIT_LEVELS = ("ask", "commit", "push")  # meaning: GIT_LEVEL_TEXT in angon/render/context.py ("Git rules")
DEFAULT_GIT_LEVEL = "commit"
WORK_MODES = ("roadmap", "tickets")  # conventions.work_mode (task #0325): tickets = Mode B lines in CLAUDE.md
DEFAULT_WORK_MODE = "roadmap"
DEFAULT_LANGUAGE = "English"


def git_level(repo):
    return repo.get("git", DEFAULT_GIT_LEVEL)


def repo_alias(repo):
    return repo.get("alias") or repo["name"]
