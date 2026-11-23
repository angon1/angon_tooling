"""ADR 0010 step 3 (task #0128): no path of the old `modules/` layout and no `module.json` outside history, recorded
test data and the migration error. The concept word "module" is checked at the end (task #0137)."""
import re

from conftest import TOOLING

ALLOWED = (  # history, recorded data, the migration error and its tests
    "CHANGELOG.md", "docs/decisions/", "docs/baselines/", "docs/features/render.md", "tests/golden/tasks_project/",
    "tests/golden/render_playground.json", "tests/golden/render_shop.json", "tests/evals_samples/",
    "tests/test_golden_render.py", "tests/test_render.py", "tests/test_layout_names.py", "angon/render/overlay.py",
)
SKIP_DIRS = {".git", "__pycache__", "dist", ".pytest_cache"}


def old_layout_hits(root, names):
    path_re = re.compile(r"(?<![\w-])modules/(?:%s|<module>|\*)(?![\w-])" % "|".join(map(re.escape, names)))
    hits = []
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if not p.is_file() or SKIP_DIRS & set(p.relative_to(root).parts) or rel.startswith(ALLOWED):
            continue
        if p.name == "module.json":
            hits.append(rel)
            continue
        try:
            text = p.read_text()
        except UnicodeDecodeError:
            continue
        hits += [f"{rel}:{n}" for n, line in enumerate(text.splitlines(), 1)
                 if path_re.search(line) or "module.json" in line or "angon_local/modules" in line]
    return hits


def test_no_old_layout_names_in_the_tree():
    names = sorted(p.parent.name for p in (TOOLING / "components").glob("*/component.json"))
    assert len(names) >= 16
    assert old_layout_hits(TOOLING, names) == []


def test_old_layout_scan_flags_planted_names(tmp_path):
    for rel, text in {"a/module.json": "{}", "b.md": "see modules/tasks/bin/x\n", "c.py": "x = 'node_modules/tasks'\n",
                      "d.md": "angon_local/modules/x\n", "CHANGELOG.md": "modules/tasks/\n"}.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text)
    assert old_layout_hits(tmp_path, ["tasks"]) == ["a/module.json", "b.md:1", "d.md:1"]


# ADR 0010 step 4 (task #0130): "profile" is retired; stacks live in stacks/ and repos[].stacks
PROFILE_ALLOWED = ALLOWED + (
    "docs/features/config.md", "angon/config/load.py",  # the schema-2 migration error and its scenario
    "angon/guards/env.py", "docs/features/env-guard.md",  # docker compose --profiles
    "components/ops/skills/angon-ops-setup/SKILL.md",  # docker compose profiles
    "tests/test_overlay.py",  # recorded data: the pinned digest was taken over a tree with profiles/p.md
)
PROFILE_RE = re.compile(r"\bprofiles?\b", re.IGNORECASE)


def profile_hits(root):
    hits = []
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if not p.is_file() or SKIP_DIRS & set(p.relative_to(root).parts) or rel.startswith(PROFILE_ALLOWED):
            continue
        try:
            text = p.read_text()
        except UnicodeDecodeError:
            continue
        hits += [f"{rel}:{n}" for n, line in enumerate(text.splitlines(), 1) if PROFILE_RE.search(line)]
    return hits


def test_profile_is_not_used_outside_history():
    assert not (TOOLING / "profiles").exists() and (TOOLING / "stacks").is_dir()
    assert profile_hits(TOOLING) == []


# task #0137 (ADR 0021): an angon component is a component, never a "module". Narrow on purpose: only angon
# phrasings are flagged (a component name next to "module", the old key and template variable, the generated
# header); Python modules, node_modules and a project's own modules are another meaning and pass.
MODULE_ALLOWED = (
    "CHANGELOG.md", "docs/decisions/", "docs/baselines/", "tests/golden/", "tests/evals_samples/",
    "tests/test_layout_names.py", "tests/test_golden_render.py",  # history: comments of earlier tasks
    "angon/config/load.py", "tests/test_render.py", "docs/features/config.md",  # the schema-3 migration and its tests
    "angon/render/overlay.py",  # the old angon_local/modules/ layout stop
)
MODULE_PHRASES = re.compile(r"\(module: |enabled modules|\{\{\s*modules\s*\}\}|available_modules|angon modules|`modules`"
                            r"|modules to enable", re.IGNORECASE)
MODULE_KEY = re.compile(r"""["']modules["']""")  # the old config/manifest key, in the library


def module_hits(root, names):
    alt = "|".join(sorted(map(re.escape, names), key=len, reverse=True))
    named = re.compile(r"(?<![\w-])`?(?:%s)`?\s+modules?\b|\bmodules?\s+`?(?:%s)(?![\w-])" % (alt, alt), re.IGNORECASE)
    hits = []
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if not p.is_file() or SKIP_DIRS & set(p.relative_to(root).parts) or rel.startswith(MODULE_ALLOWED):
            continue
        try:
            text = p.read_text()
        except UnicodeDecodeError:
            continue
        hits += [f"{rel}:{n}" for n, line in enumerate(text.splitlines(), 1)
                 if named.search(line) or MODULE_PHRASES.search(line)
                 or (rel.startswith("angon/") and MODULE_KEY.search(line))]
    return hits


def test_no_angon_module_phrasing_outside_history():
    names = sorted(p.parent.name for p in (TOOLING / "components").glob("*/component.json"))
    assert module_hits(TOOLING, names) == []


def test_module_scan_flags_planted_phrasings_only(tmp_path):
    planted = {
        "a.md": "the `docs` module adds ADRs\n",          # hit
        "b.md": "Enabled modules: core, tasks.\n",        # hit
        "c.md": "with module `ops`\n",                    # hit
        "d.md": "<!-- GENERATED by angon_tooling (module: core) -->\n",  # hit
        "angon/x.py": 'cfg.get("modules")\n',            # hit: the old key in the library
        "e.md": "main modules/packages and what each owns; tests/test_<module>.py\n",  # another meaning
        "f.py": "import sys\nsys.modules['x']\nnode_modules/tasks\n",                # another meaning
        "g.md": "the tasks-guard module\n",                # not a component name
        "CHANGELOG.md": "the `docs` module\n",             # history
    }
    for rel, text in planted.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text)
    assert module_hits(tmp_path, ["docs", "ops", "tasks", "core"]) == [
        "a.md:1", "angon/x.py:1", "b.md:1", "c.md:1", "d.md:1"]
