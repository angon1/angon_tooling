"""Planning a render: every output file with its bytes and mode, the seeded files, the database index."""
import json
from pathlib import Path

from angon.components import CODE_DIRS
from angon.config.base import GENERATED_NOTE, TOOLING_ROOT, die
from angon.config.load import databases, repo_alias
from angon.render.context import (add_generated_note, build_context, db_env_names, load_stacks, md_table,
    render_text, repo_context)
from angon.render.overlay import (check_components, component_file, component_tree, load_components, load_packages,
    selected_components)
from angon.render.settings import dynamic_settings, merge_settings
from angon.render.tips import TIPS_MK, hook_summary, tips_mk


LIB_SRC = "angon"  # the library package in the tooling root: copied whole, not a component entry, no angon_local overlay
LIB_DEST = Path(".claude/angon/lib")
RENDERED_ENTRIES = ("skills", "agents", "rules")
RENDERED_SUFFIXES = {".md"}


REPO_PLACEHOLDER = "__repo__"  # in a component file path: rendered once per repo, named by the repo alias


def claude_md_words(text):
    """Words of a rendered CLAUDE.md; `@` import lines do not count (their files load on their own)."""
    return len(" ".join(line for line in text.splitlines() if not line.lstrip().startswith("@")).split())


def claude_md_soft_limit_warning(text, limit):
    """One warning line when CLAUDE.md is over the soft limit (core.claude_md_words_soft_limit), else None."""
    count = claude_md_words(text)
    if count <= limit:
        return None
    sections, name = {}, None
    for line in text.splitlines():
        if line.startswith("## "):
            name = line[3:].strip()
        if name:
            sections[name] = sections.get(name, 0) + claude_md_words(line)
    largest = sorted(sections.items(), key=lambda s: -s[1])[:3]
    return (f"CLAUDE.md has {count} words > core.claude_md_words_soft_limit {limit}: review what can move to "
            f"path-scoped rules or skills (angon_local/); largest sections: "
            + ", ".join(f"{n} {w}" for n, w in largest))


def expand_repos(dest, cfg):
    """A destination path, once per repo alias if it holds __repo__."""
    if REPO_PLACEHOLDER not in dest:
        return [dest]
    return [dest.replace(REPO_PLACEHOLDER, repo_alias(r)) for r in cfg["repos"]]


def plan_outputs(cfg, project_dir):
    """Return ({relative_path: (content_bytes, mode)}, {seed_path: bytes}, enabled components).

    outputs are owned by angon (manifest-tracked, overwritten on every render).
    seeds are created only when missing and then belong to the project (e.g. LLM-maintained maps).
    """
    check_components()
    data = load_packages()
    components = load_components(selected_components(cfg, data), data)
    enabled = [name for name, _, _ in components]
    ctx = build_context(cfg, enabled)
    stacks = load_stacks()
    aliases = [repo_alias(r) for r in cfg["repos"]]
    if len(set(aliases)) != len(aliases):
        die(f"repo aliases must be unique: {aliases}")
    repo_ctxs = [repo_context(ctx, cfg, r, stacks) for r in cfg["repos"]]
    outputs, seeds = {}, {}

    def expand(rel):
        """Yield (relative_path, context) — once, or once per repo if the path holds __repo__."""
        if REPO_PLACEHOLDER in str(rel):
            for rctx in repo_ctxs:
                yield Path(str(rel).replace(REPO_PLACEHOLDER, rctx["repo_alias"])), rctx
        else:
            yield rel, ctx

    def put(rel, data, mode=0o644):
        rel = Path(rel)
        if rel in outputs:
            die(f"two components produce the same file: {rel}")
        outputs[rel] = (data, mode)

    claude_md_parts = []
    settings = {}
    for name, cdir, meta in components:
        fragment = component_file(name, "claude.md")
        if fragment:
            claude_md_parts.append(render_text(fragment.read_text(), ctx, fragment))
        for entry, dest in CODE_DIRS.items():
            for rel_src, src in component_tree(name, entry).items():
                for rel, fctx in expand(Path(dest) / rel_src):
                    if src.suffix in RENDERED_SUFFIXES and entry in RENDERED_ENTRIES:
                        text = add_generated_note(render_text(src.read_text(), fctx, src), name)
                        put(rel, text.encode(), file_mode(src))
                    else:
                        put(rel, src.read_bytes(), file_mode(src))
        for rel_src, spec in meta.get("templates", {}).items():  # ADR 0011: dest and kind declared
            src = component_file(name, f"templates/{rel_src}")
            for rel, fctx in expand(Path(spec["dest"])):
                if spec["kind"] == "managed":
                    put(rel, src.read_bytes(), file_mode(src))
                elif src.suffix in RENDERED_SUFFIXES:
                    seeds[rel] = render_text(src.read_text(), fctx, src).encode()
                else:
                    seeds[rel] = src.read_bytes()
        settings_file = component_file(name, "settings.json")
        if settings_file:
            merge_settings(settings, json.loads(settings_file.read_text()), f"component {name}")

    for src in sorted((TOOLING_ROOT / LIB_SRC).rglob("*.py")):
        if "__pycache__" not in src.parts:
            put(LIB_DEST / LIB_SRC / src.relative_to(TOOLING_ROOT / LIB_SRC), src.read_bytes(), file_mode(src))

    header = GENERATED_NOTE.format(component=", ".join(enabled))
    put("CLAUDE.md", (header + "\n\n" + "\n\n".join(p.strip() for p in claude_md_parts if p.strip()) + "\n").encode())

    hooks = {name: [hook_summary(src.read_text()) for src in component_tree(name, "hooks").values() if src.suffix == ".py"]
             for name in enabled}
    put(TIPS_MK, tips_mk([(name, meta, hooks[name]) for name, _, meta in components],
                         "# " + GENERATED_NOTE.format(component="core")).encode())
    if "db" in enabled:
        put("docs/db/README.md", db_index(databases(cfg)).encode())
    merge_settings(settings, dynamic_settings(cfg, enabled), "config")
    put(".claude/settings.json", (json.dumps(settings, indent=2) + "\n").encode())
    clash = set(outputs) & set(seeds)
    if clash:
        die(f"files both generated and seeded: {sorted(map(str, clash))}")
    return outputs, seeds, enabled


def file_mode(src):
    return 0o755 if src.stat().st_mode & 0o111 else 0o644


def db_index(dbs):
    rows = []
    for name, spec in dbs:
        source = f"`{spec['env_file']}`" if spec["local"] else "system env"
        rows.append((f"`{name}`", spec["engine"], f"{source}: " + ", ".join(db_env_names(spec)),
                     spec["access"], "yes" if spec["local"] else "no", spec.get("owner_repo") or "-",
                     f"`{spec['map']}`"))
    return (GENERATED_NOTE.format(component="db") + "\n\n# Databases\n\n"
            "Connection data lives only in the env (names below): a local database in its repo's gitignored "
            "`.env`, a remote one in the user's system env. Never in config, code or chat.\n"
            "A local database runs on this machine — for a compose database, its container reached from the "
            "host on its published port (not a Postgres installed in the system).\n"
            "Live access: the **angon-db-specialist** agent (MCP `angon-<db>_ro`, plus `angon-<db>_rw` for local read_write — "
            "every write asks the user). Schema maps: `/angon-update-db-map <db>`.\n\n"
            + md_table(["db", "engine", "env (names only)", "access", "local", "owner repo", "schema map"], rows) + "\n")
