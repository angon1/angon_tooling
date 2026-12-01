"""The discover command: scans project_dir's repos and proposes a config (used by the angon-init skill)."""
import json
import re
import subprocess
from collections import Counter
from pathlib import Path

from angon.config.base import COMMIT_PATTERNS, CONFIG_REL, ENV_EXAMPLES, LOCAL_DIR, MANIFEST_REL, TOOLING_ROOT
from angon.render import overlay
from angon.render.context import load_stacks, suggest_stacks
from angon import packages
from angon.render.overlay import available_components, component_meta, load_packages, use_local_overlay


STACK_MARKERS = {
    "pyproject.toml": "python", "requirements.txt": "python", "setup.py": "python",
    "package.json": "node", "tsconfig.json": "typescript", "vite.config.ts": "vite", "vite.config.js": "vite",
    "Dockerfile": "docker", "docker-compose.yml": "docker-compose", "compose.yaml": "docker-compose",
    "go.mod": "go", "Cargo.toml": "rust", "pom.xml": "java", "build.gradle": "java",
    "alembic.ini": "alembic", ".github/workflows": "github-actions",
    "uv.lock": "uv", "poetry.lock": "poetry", "Pipfile": "pipenv",
}
NON_REPO_DIRS = {"tasks", "notes", "docs", ".claude", "infra", "envs", LOCAL_DIR}


DESCRIPTION_HINTS = ("description", "blueprint", "brief", "spec", "readme")


DB_MARKERS = ("alembic.ini", "migrations", "alembic", "prisma/schema.prisma", "db/migrate", "flyway.conf")


PROJECT_MANIFESTS = ("pyproject.toml", "requirements.txt", "setup.py", "package.json", "go.mod", "Cargo.toml",
                     "pom.xml", "build.gradle")
SUBPROJECT_SKIP = {"node_modules", "venv", "dist", "build", "vendor", "__pycache__", "site-packages"}


def subprojects(repo):
    """Subdirs with their own project manifest (a monorepo's backend/, frontend/, ...): first-level dirs, and the
    children of a first-level dir without a manifest (apps/*, packages/*, services/*). Never nested."""
    found = []
    for d in source_dirs(repo):
        if has_manifest(d):
            found.append(d)
        else:
            found += [c for c in source_dirs(d) if has_manifest(c)]
    return found


def source_dirs(path):
    return [d for d in sorted(path.iterdir()) if d.is_dir() and not d.name.startswith(".")
            and d.name not in SUBPROJECT_SKIP]


def has_manifest(path):
    return any((path / m).is_file() for m in PROJECT_MANIFESTS)


def guess_test_command(sub):
    """A test command for a subproject from its manifest and lockfile, run in its dir; None when unknown."""
    if (sub / "package.json").is_file():
        try:
            scripts = json.loads((sub / "package.json").read_text()).get("scripts", {})
        except ValueError:
            scripts = {}
        if "test" not in scripts:
            return None
        runner = "pnpm" if (sub / "pnpm-lock.yaml").exists() else "yarn" if (sub / "yarn.lock").exists() else "npm"
        return f"{runner} test"
    if any((sub / m).is_file() for m in ("pyproject.toml", "requirements.txt", "setup.py")):
        return "uv run pytest" if (sub / "uv.lock").exists() else \
            "poetry run pytest" if (sub / "poetry.lock").exists() else "pytest"
    for manifest, command in (("go.mod", "go test ./..."), ("Cargo.toml", "cargo test"), ("pom.xml", "mvn test")):
        if (sub / manifest).is_file():
            return command
    if (sub / "build.gradle").is_file():
        return "./gradlew test" if (sub / "gradlew").exists() else "gradle test"
    return None


def propose_parts(repo, stacks):
    """Monorepo parts (ADR 0026, task #0172): one entry per subproject when there are >= 2, else []. The name is
    `<repo>-<leaf>`, or `<repo>-<container>-<leaf>` for leaves whose names collide."""
    subs = subprojects(repo)
    if len(subs) < 2:
        return []
    leaves = [d.name for d in subs]
    parts = []
    for d in subs:
        rel = d.relative_to(repo)
        name = "-".join(rel.parts) if leaves.count(d.name) > 1 else d.name
        tech = stack_markers(d)
        parts.append({"name": f"{repo.name}-{name}", "path": f"{repo.name}/{rel.as_posix()}", "tech": tech,
                      "suggested_stacks": suggest_stacks(tech, stacks), "test_command": guess_test_command(d)})
    return parts


def detect_stack(repo):
    """Stack of the repo root plus its subprojects (one level down), root tokens first."""
    found = stack_markers(repo)
    for sub in subprojects(repo):
        found += [t for t in stack_markers(sub) if t not in found]
    return found


def stack_markers(repo):
    found = []
    for marker, stack in STACK_MARKERS.items():
        if (repo / marker).exists() and stack not in found:
            found.append(stack)
    pkg = repo / "package.json"
    if pkg.exists():
        try:
            deps = json.loads(pkg.read_text())
            names = {**deps.get("dependencies", {}), **deps.get("devDependencies", {})}
            found += [s for s in ("react", "vue", "svelte", "next", "vite") if s in names and s not in found]
        except json.JSONDecodeError:
            pass
    for f in ("pyproject.toml", "requirements.txt"):
        p = repo / f
        if p.exists():
            text = p.read_text(errors="ignore").lower()
            found += [s for s in ("fastapi", "django", "flask", "sqlalchemy", "pytest", "alembic") if s in text and s not in found]
            if "[tool.poetry]" in text and "poetry" not in found:
                found.append("poetry")
    return found


def description_candidates(project_dir):
    """Markdown/text files in notes/ that look like a project description or blueprint."""
    notes = project_dir / "notes"
    if not notes.is_dir():
        return []
    return sorted(str(p.relative_to(project_dir)) for p in notes.iterdir()
                  if p.is_file() and p.suffix.lower() in (".md", ".txt", "")
                  and any(h in p.name.lower() for h in DESCRIPTION_HINTS))


def project_claude_files(project_dir):
    """The project_dir CLAUDE.md when render did not write it (not in the manifest): the user's own rules, which
    adopt offers to move into CLAUDE.local.md before render backs the file up and replaces it."""
    manifest = project_dir / MANIFEST_REL
    owned = json.loads(manifest.read_text()).get("files", []) if manifest.exists() else []
    return [f for f in ("CLAUDE.md",) if (project_dir / f).is_file() and f not in owned]


# repo files Claude Code ignores when it runs from project_dir, with where a copy goes (probes: settings.json on Claude
# Code 2.1.302, task #0177; .mcp.json and .claude/agents/ on 2.1.332, task #0183; a repo's CLAUDE.md and
# .claude/rules/ do load, so they are not listed)
REPO_CLAUDE_TARGETS = {
    ".claude/settings.json": "config `permissions`, hooks/env in angon_local/components/<name>/settings.json",
    ".mcp.json": "project_dir/.mcp.json",
    ".claude/agents/": "angon_local/components/<name>/agents/",
}


def repo_claude_warning(repo, label):
    """One line naming the repo's Claude files that do not apply under angon and their targets, else None."""
    found = [f"{rel} (copy to {target})" for rel, target in REPO_CLAUDE_TARGETS.items() if (repo / rel).exists()]
    if found:
        return (f"{label}: not applied when claude runs from project_dir (Claude Code 2.1.302-2.1.332): "
                f"{'; '.join(found)}; the repo files stay as they are")


def suggest_mode(configured, repos, descriptions):
    """The init-step mode rule: init (a config, a draft with facts, or a description) / adopt (code, nothing
    configured) / start (nothing)."""
    if configured:
        return "init"
    if any(not r["empty"] for r in repos):
        return "adopt"
    return "init" if descriptions else "start"


def git_out(repo, *args):
    proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    return proc.stdout.strip() if proc.returncode == 0 else ""


def infer_commit_convention(subjects):
    counts = {name: sum(1 for s in subjects if re.match(rx, s)) for name, (rx, _) in COMMIT_PATTERNS.items()}
    best = max(counts, key=counts.get) if subjects else None
    dominant = best if best and counts[best] >= 0.6 * len(subjects) else None
    proposed = COMMIT_PATTERNS[dominant][1] if dominant else None
    if proposed and "{key}" in proposed:  # the project key of the ticket subjects: {ticket} is the number (ADR 0024)
        hits = [s for s in subjects if re.match(COMMIT_PATTERNS[dominant][0], s)]
        keys = Counter(re.match(r"\[?([A-Z][A-Z0-9]+)-", s)[1] for s in hits)
        seps = Counter(": " if re.match(r"\[?[A-Z][A-Z0-9]+-[0-9]+\]?:", s) else " " for s in hits)  # the separator after the ticket
        proposed = proposed.replace("{key}", keys.most_common(1)[0][0])
        proposed = re.sub(r"(?<=[}\]])(: | )(?=\{short description\})", seps.most_common(1)[0][0], proposed)
    return {
        "sampled": len(subjects),
        "matches": {k: v for k, v in counts.items() if v},
        "dominant": dominant,
        "proposed_commit_format": proposed,
        "examples": subjects[:5],
    }


def infer_branches(repo):
    refs = git_out(repo, "branch", "-a", "--format=%(refname:short)").splitlines()
    names = sorted({n.removeprefix("origin/") for n in refs if n and n not in ("origin", "HEAD", "origin/HEAD")})
    prefixes = {}
    for n in names:
        if "/" in n:
            prefixes[n.split("/")[0]] = prefixes.get(n.split("/")[0], 0) + 1
    base = git_out(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD").removeprefix("origin/")
    if not base:
        base = next((b for b in ("main", "master", "develop", "trunk") if b in names), "") or \
            git_out(repo, "branch", "--show-current")
    return {"base_branch": base or None, "prefixes": dict(sorted(prefixes.items(), key=lambda kv: -kv[1])),
            "examples": [n for n in names if "/" in n][:8], "count": len(names)}


def infer_commands(repo):
    """Where test/lint/run commands are declared — the scanning agent reads these, not the whole repo."""
    found = {}
    workflows = repo / ".github/workflows"
    if workflows.is_dir():
        found["ci_workflows"] = sorted(str(p.relative_to(repo)) for p in workflows.glob("*.y*ml"))
    for name in (".gitlab-ci.yml", "azure-pipelines.yml", "Jenkinsfile", ".pre-commit-config.yaml", "tox.ini",
                 "noxfile.py", "justfile", "Taskfile.yml"):
        if (repo / name).exists():
            found.setdefault("other_files", []).append(name)
    makefile = repo / "Makefile"
    if makefile.exists():
        found["make_targets"] = re.findall(r"^([A-Za-z0-9_.-]+):(?!=)", makefile.read_text(errors="ignore"), re.M)[:30]
    pkg = repo / "package.json"
    if pkg.exists():
        try:
            found["npm_scripts"] = json.loads(pkg.read_text()).get("scripts", {})
        except ValueError:
            pass
    pyproject = repo / "pyproject.toml"
    if pyproject.exists():
        found["pyproject_tools"] = sorted(set(re.findall(r"^\[tool\.([a-z0-9_-]+)", pyproject.read_text(errors="ignore"), re.M)))
    return found


def infer_all_commands(repo):
    """infer_commands for the root, plus `subprojects`: the same per monorepo subproject."""
    found = infer_commands(repo)
    subs = {sub.relative_to(repo).as_posix(): infer_commands(sub) for sub in subprojects(repo)}
    subs = {name: cmds for name, cmds in subs.items() if cmds}
    if subs:
        found["subprojects"] = subs
    return found


def env_convention(repo):
    """How a repo keeps its config (names of files only, never their contents): the angon default is a
    gitignored .env + .env.example; anything else found here is kept as that repo's own convention."""
    names = {p.name for p in repo.iterdir() if p.name.startswith(".env") or p.name in (".envrc", "secrets.yaml")}
    example = next((n for n in ENV_EXAMPLES if n in names), None)
    ignored = subprocess.run(["git", "-C", str(repo), "check-ignore", "-q", ".env"], capture_output=True).returncode == 0
    other = sorted(n for n in names if n not in ENV_EXAMPLES and n != ".env")
    compose_env_files = []
    for c in ("compose.yaml", "compose.yml", "docker-compose.yml", "docker-compose.yaml"):
        if (repo / c).is_file():
            compose_env_files += re.findall(r"^\s*env_file:\s*(\S.*)$", (repo / c).read_text(errors="ignore"), re.M)
    return {"example": example, "dotenv_ignored": ignored, "other_files": other,
            "compose_env_file": compose_env_files,
            "matches_default": bool(example) and ignored and not [n for n in other if n == ".envrc"]}


def spec_scan(repo):
    """The repo's spec-driven setup, read only: OpenSpec (openspec/) or Spec Kit (.specify/), or None."""
    def dirs(path, skip=()):
        return sorted(p.name for p in path.iterdir() if p.is_dir() and p.name not in skip) if path.is_dir() else []
    op = repo / "openspec"
    if op.is_dir():
        return {"framework": "openspec", "specs": dirs(op / "specs"),
                "active_changes": dirs(op / "changes", ("archive",)), "store": (repo / ".openspec-store").is_dir()}
    if (repo / ".specify").is_dir():
        return {"framework": "speckit", "features": dirs(repo / "specs"),
                "constitution": (repo / ".specify/memory/constitution.md").is_file()}
    return None


def db_scan(repo):
    """Database hints, cheap enough for every discover: migration/schema markers in the repo and its subprojects,
    database images in its compose files."""
    compose = [p for p in ("compose.yaml", "compose.yml", "docker-compose.yml", "docker-compose.yaml") if (repo / p).exists()]
    db_services = []
    for c in compose:
        text = (repo / c).read_text(errors="ignore")
        db_services += [db for db in ("postgres", "mysql", "mariadb", "mongo", "redis") if f"image: {db}" in text
                        or f"image: \"{db}" in text or f"image: docker.io/library/{db}" in text]
    return {"markers": [str(Path(d) / m) for d in ["."] + [s.name for s in subprojects(repo)] for m in DB_MARKERS
                        if (repo / d / m).exists()], "compose_services": sorted(set(db_services))}


def deep_scan(repo):
    tracked = git_out(repo, "ls-files").splitlines()
    size = sum((repo / f).stat().st_size for f in tracked if (repo / f).is_file())
    claude = [p for p in ("CLAUDE.md", "CLAUDE.local.md", ".claude", "AGENTS.md", ".cursorrules") if (repo / p).exists()]
    return {
        "commits": infer_commit_convention(git_out(repo, "log", "-50", "--format=%s").splitlines()),
        "branches": infer_branches(repo),
        "commands": infer_all_commands(repo),
        "docs": sorted(p.name for p in repo.iterdir() if p.suffix.lower() in (".md", ".rst") and p.is_file())
                + (["docs/"] if (repo / "docs").is_dir() else []),
        "claude_files": claude,  # reported only, never modified
        "env": env_convention(repo),
        "size": {"tracked_files": len(tracked), "tracked_kb": size // 1024},
    }


def ci_commands(repo):
    """Shell lines of the `run:` steps in .github/workflows/*.y*ml, file order; a `run: |` block gives each line."""
    out = []
    for wf in sorted((repo / ".github/workflows").glob("*.y*ml")) if (repo / ".github/workflows").is_dir() else []:
        block = None  # indent of the `run:` key of the open block
        for line in wf.read_text(errors="ignore").splitlines():
            indent = len(line) - len(line.lstrip())
            if block is not None:
                if not line.strip() or indent > block:
                    out += [line.strip()] if line.strip() else []
                    continue
                block = None
            m = re.match(r"^(\s*)(?:-\s+)?run:\s*(.*)$", line)
            if m:
                value = m.group(2).strip()
                if value in ("|", ">", "|-", ">-"):
                    block = len(m.group(1))
                elif value:
                    out.append(value.strip("'\""))
    return out


def generate_command(repo, path):
    """The first CI command that names the file's stem (`openapi` for openapi.json), not a git command, with a
    `--check` flag dropped: the provider's generate (ADR 0013 section 4 runs it and diffs)."""
    stem = Path(path).name.removesuffix(".json")
    for cmd in ci_commands(repo):
        if stem in cmd and not cmd.startswith("git "):
            return re.sub(r"\s+--check\b", "", cmd)
    return None


def codegen_command(repo, path):
    """`npm run <script>` for the first root package.json script whose command names the copy's path."""
    try:
        scripts = json.loads((repo / "package.json").read_text()).get("scripts", {})
    except (OSError, ValueError):
        return None
    return next((f"npm run {name}" for name, cmd in scripts.items() if path in str(cmd)), None)


def first_added(repo, path):
    """Unix time of the oldest commit that added `path`, or None."""
    times = git_out(repo, "log", "--diff-filter=A", "--format=%ct", "--", path).split()
    return int(times[-1]) if times else None


def slug_id(text):
    """A registry id (`[a-z][a-z0-9-]{0,40}`) from a repo name or file stem."""
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return (s if s[:1].isalpha() else f"c-{s}")[:41].rstrip("-")


def contract_proposal(repos):
    """Propose a `contracts` registry from files with the same committed bytes in several repos (repos: {name:
    path}). JSON with a top-level `openapi` key → `openapi`, other .json → `file`; provider = the only repo
    with a generate command (openapi), else the repo that added its path first. Returns (contracts, skipped)."""
    blobs = {}  # blob sha -> [(repo, path)]
    for name, path in repos.items():
        for line in git_out(path, "ls-tree", "-r", "HEAD").splitlines():
            meta, rel = line.split("\t", 1)
            mode, kind, sha = meta.split()
            if kind == "blob" and mode != "120000" and sha != EMPTY_BLOB:
                blobs.setdefault(sha, []).append((name, rel))
    contracts, skipped = {}, []
    for sha, where in blobs.items():
        holders = sorted(where)
        names = [r for r, _ in holders]
        if len(set(names)) < 2:
            continue
        paths = [f"{r}/{p}" for r, p in holders]
        twice = sorted({r for r in names if names.count(r) > 1})
        if len({p for _, p in holders}) == 1:
            skipped.append({"paths": paths, "reason": "same path in every repo"})
        elif not all(p.endswith(".json") for _, p in holders):
            skipped.append({"paths": paths, "reason": "not a .json file"})
        elif twice:
            skipped.append({"paths": paths, "reason": f"several copies in {', '.join(twice)}"})
        else:
            r0, p0 = holders[0]
            try:
                doc = json.loads(subprocess.run(["git", "-C", str(repos[r0]), "cat-file", "blob", sha],
                                                capture_output=True, text=True).stdout)
            except ValueError:
                doc = None
            kind = "openapi" if isinstance(doc, dict) and "openapi" in doc else "file"
            gens = {r: generate_command(repos[r], p) for r, p in holders} if kind == "openapi" else {}
            pool = [h for h in holders if gens.get(h[0])] or holders
            if len(pool) == 1:
                first = [pool[0][0]]
            else:
                added = {r: first_added(repos[r], p) for r, p in pool}
                oldest = min((t for t in added.values() if t is not None), default=None)
                first = [r for r, t in added.items() if t == oldest and t is not None]
            if len(first) != 1:
                skipped.append({"paths": paths, "reason": "provider unclear: added at the same time"})
                continue
            provider = first[0]
            source = dict(holders)[provider]
            entry = {"type": kind, "provider": provider, "source": source}
            if gens.get(provider):
                entry["generate"] = gens[provider]
            entry["consumers"] = []
            for r, p in holders:
                if r != provider:
                    con = {"repo": r, "copy": p}
                    codegen = codegen_command(repos[r], p)
                    entry["consumers"].append({**con, "codegen": codegen} if codegen else con)
            cid = slug_id(provider if kind == "openapi" else Path(source).name.removesuffix(".json"))
            unique, n = cid, 2
            while unique in contracts:
                unique, n = f"{cid[:38]}-{n}", n + 1
            contracts[unique] = entry
    return dict(sorted(contracts.items())), sorted(skipped, key=lambda s: s["paths"])


EMPTY_BLOB = "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391"


def scan_repos(project_dir, stacks, deep=False):
    """(repo entries, names of the other dirs) of project_dir's top-level git repos; `deep` adds deep_scan."""
    repos, other = [], []
    for d in sorted(p for p in project_dir.iterdir() if p.is_dir() and not p.name.startswith(".")):
        if d.resolve() == TOOLING_ROOT.resolve() or (d.name in NON_REPO_DIRS and not (d / ".git").exists()):
            continue
        if "merge=angon-task" in ((d / ".gitattributes").read_text(errors="ignore")
                                  if (d / ".gitattributes").is_file() else ""):
            continue  # the team repo of the shared task layer (ADR 0031), not a code repo
        if (d / ".git").exists():
            stack = detect_stack(d)
            is_empty = not any(p for p in d.iterdir() if p.name != ".git")
            subs = {sub.relative_to(d).as_posix(): stack_markers(sub) for sub in subprojects(d)}
            parts = propose_parts(d, stacks)
            repos.append({"name": d.name, "path": d.name, "empty": is_empty, "tech": stack,
                          "suggested_stacks": suggest_stacks(stack, stacks),
                          "has_tests_dir": (d / "tests").is_dir() or any((d / n / "tests").is_dir() for n in subs),
                          "spec": spec_scan(d),
                          "db": db_scan(d) if not is_empty else {"markers": [], "compose_services": []},
                          **({"subprojects": subs} if subs else {}),
                          **({"parts": parts} if parts else {}),
                          **({"root_manifest": True} if parts and has_manifest(d) else {})})
            warning = repo_claude_warning(d, d.name)
            if warning:
                repos[-1]["claude_warning"] = warning
            if deep and not is_empty:
                repos[-1]["deep"] = deep_scan(d)
        else:
            other.append(d.name)
    return repos, other


def cmd_discover(args):
    project_dir = Path(args.project_dir).resolve()
    use_local_overlay(project_dir)
    stacks = load_stacks()
    data = load_packages()
    needs = packages.needs(data, {n: component_meta(n).get("requires", []) for n in available_components()})
    repos, other = scan_repos(project_dir, stacks, args.deep)
    config_exists = (project_dir / CONFIG_REL).exists()
    descriptions = description_candidates(project_dir)
    proposal = {}
    if args.deep:
        found, skipped = contract_proposal({r["name"]: project_dir / r["path"] for r in repos if not r["empty"]})
        proposal = {**({"contracts": found} if found else {}), **({"contracts_skipped": skipped} if skipped else {})}
    print(json.dumps({
        "project_dir": str(project_dir),
        "tooling_root": str(TOOLING_ROOT),
        "config_exists": config_exists,
        "description_candidates": descriptions,
        "project_claude_files": project_claude_files(project_dir),
        "repos": repos,
        "non_repo_dirs": other,
        "available_stacks": {n: s["description"] for n, s in stacks.items()},
        "available_components": {n: component_meta(n).get("description", "") for n in available_components()},
        "available_packages": {n: {**spec, "needs": needs[n]} for n, spec in data["packages"].items()},
        "presets": data["presets"],
        "local_overlay": str(overlay.LOCAL_ROOT.relative_to(project_dir)) if overlay.LOCAL_ROOT else None,
        **proposal,
    }, indent=2))
