"""Prompt text hygiene of a rendered instance (tasks #0111, #0112): one source per rule, a word budget for CLAUDE.md,
path-scoped rules files and pointers that resolve."""
import json
import re
import subprocess
import sys

import pytest

import golden
from angon.render.plan import claude_md_words

SHINGLE = 15  # words: long enough that shared phrasing ("run the repo's test command") is not a copied rule
# Tooling regression ratchet on a fixed fixture (`shop`), not a limit on a user's project (F13 target 1908 words,
# task #0112): lower LIMIT to the measured count whenever a change cuts words; never raise it to fit new text.
LIMIT = 1764  # task #0175: the angon-feedback row paid for by trimming core text
# The same ratchet on the shop fixture with the recommended preset plus the status line (env, ops, hud), task #0139.
RECOMMENDED_LIMIT = 2005  # +2 task #0164 (`patterns` in the GENERATED note and the enabled list); -1 task #0175
ENV_SECTION_LIMIT = 110  # words of "Environment variables" incl. the access list; the rest loads on demand (#0139)
# The same ratchet on the angon-init skill (task #0149: 2337 words before init-step); lower it, never raise it.
INIT_SKILL_WORDS = 1058


@pytest.fixture(scope="module")
def shop(tmp_path_factory):
    return golden.render_case("shop", tmp_path_factory.mktemp("shop") / "p")


@pytest.fixture(scope="module")
def recommended(tmp_path_factory):
    root = golden.render_case("shop", tmp_path_factory.mktemp("recommended") / "p")
    cfg_path = root / ".claude" / "angon.config.json"
    cfg = json.loads(cfg_path.read_text())
    cfg["packages"] = ["recommended", "statusline"]
    cfg_path.write_text(json.dumps(cfg, indent=2))
    subprocess.run([sys.executable, str(golden.ROOT / "scripts" / "angon.py"), "--project-dir", str(root), "render"],
                   cwd=root, check=True, capture_output=True)
    return root


def section_words(text, heading):
    """Words of the `## <heading>` section of a rendered CLAUDE.md (0 when it is absent)."""
    m = re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", text, flags=re.M | re.S)
    return claude_md_words(m.group(0)) if m else 0


@pytest.fixture(scope="module", params=golden.CASES)
def rendered(request, shop, tmp_path_factory):
    if request.param == "shop":
        return shop
    return golden.render_case(request.param, tmp_path_factory.mktemp(request.param) / "p")


def prompt_files(root):
    claude = root / ".claude"
    return [root / "CLAUDE.md", *sorted(claude.glob("skills/*/SKILL.md")), *sorted(claude.glob("agents/*.md")),
            *sorted(claude.glob("rules/*.md"))]


def group(root, path):
    """Specialist agents form one group and repo rules another: files of one kind render the same template on
    purpose. An agent and a repo rule are separate, so a rule copied into both fails (task #0132)."""
    rel = path.relative_to(root).as_posix()
    if re.fullmatch(r"\.claude/agents/angon-\w+-specialist\.md", rel):
        return "specialist agents"
    return "repo rules" if re.fullmatch(r"\.claude/rules/angon-repo-\w+\.md", rel) else rel


def words(text):
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)
    return re.sub(r"[*`_#>|]", " ", text).lower().split()


def test_no_rule_block_in_two_rendered_files(shop):
    seen = {}
    for path in prompt_files(shop):
        w = words(path.read_text())
        for i in range(len(w) - SHINGLE + 1):
            seen.setdefault(" ".join(w[i:i + SHINGLE]), set()).add(group(shop, path))
    copies = {}
    for shingle, groups in seen.items():
        if len(groups) > 1:
            copies.setdefault(tuple(sorted(groups)), []).append(shingle)
    assert not copies, "rule text copied instead of pointed to:\n" + "\n".join(
        f"{groups}: {shingles[0]!r} (+{len(shingles) - 1})" for groups, shingles in copies.items())


def test_claude_md_word_budget(shop):
    count = claude_md_words((shop / "CLAUDE.md").read_text())
    assert count <= LIMIT, f"rendered CLAUDE.md has {count} words, budget {LIMIT}"


def test_init_skill_word_budget():
    text = (golden.ROOT / "components/core/skills/angon-init/SKILL.md").read_text()
    assert INIT_SKILL_WORDS <= 2337 and len(text.split()) <= INIT_SKILL_WORDS


def test_claude_md_word_budget_recommended(recommended):
    count = claude_md_words((recommended / "CLAUDE.md").read_text())
    assert count <= RECOMMENDED_LIMIT, f"rendered CLAUDE.md has {count} words, budget {RECOMMENDED_LIMIT}"


def test_env_rules_load_on_demand(recommended):
    """Task #0139: CLAUDE.md keeps the hard env rules; conventions and procedures live in a path-scoped rule."""
    claude = (recommended / "CLAUDE.md").read_text()
    env_words = section_words(claude, "Environment variables")
    assert 0 < env_words <= ENV_SECTION_LIMIT, f"env section has {env_words} words, budget {ENV_SECTION_LIMIT}"
    rule = (recommended / ".claude" / "rules" / "angon-env.md").read_text()
    for moved in ("# dev-only", "Missing variable", "own convention"):
        assert moved in rule and moved not in claude, moved
    assert '"**/.env.example"' in rule
    assert "container's env" in claude  # unguarded: it stays always loaded


def test_hook_carried_rules_are_one_line_in_claude_md(recommended):
    """The usage warning and the session status block carry their own instruction (task #0139)."""
    claude = (recommended / "CLAUDE.md").read_text()
    assert "[angon usage]" not in claude and "first reply" not in claude
    assert section_words(claude, "Session HUD") <= 30 and section_words(claude, "Git guard") <= 40


def test_every_rules_file_is_path_scoped(rendered):
    """An unscoped or unparseable `paths:` block loads the file in every session and escapes the word budget."""
    bad = []
    for path in sorted((rendered / ".claude" / "rules").glob("*.md")):
        m = re.match(r"---\n(.*?)\n---\n", path.read_text(), flags=re.S)
        if not (m and re.fullmatch(r'paths:\n(  - "[^"\n]+"\n?)+', m.group(1))):
            bad.append(path.name)
    assert not bad, f"rules files without a valid, non-empty `paths:` list: {bad}"


# `"<Name>" in <file>` points to a section; `a "<Name>" section in CLAUDE.md` is a condition, not a pointer
QUOTED_POINTER = re.compile(r'(?<!\ba )(?<!\ban )"([^"\n]{2,60})"(?: section)? in `?(CLAUDE\.md|\.claude/[\w./-]+\.md)')
NAMED_PATH = re.compile(r"(?<![\w/.])\.claude/[\w./-]+\.md")
UPSTREAM_PATH = re.compile(r"(?<![\w/.])angon_tooling/([\w./-]*\w)")
UNQUOTED_POINTER = re.compile(r'(?<!")\s(?:rule|section|criteria) in CLAUDE\.md')


def broken_upstream_paths(text, source_root):
    """`angon_tooling/<path>` names in a prompt text that are not in the source tree (placeholders and globs skipped)."""
    return [p for p in UPSTREAM_PATH.findall(text) if "*" not in p and not (source_root / p).exists()]


def test_broken_upstream_path_is_detected():
    assert broken_upstream_paths("see `angon_tooling/scripts/nope_moved.py` and `angon_tooling/<x>/y` and angon_tooling/*.md",
                                 golden.ROOT) == ["scripts/nope_moved.py"]


def test_pointers_resolve(rendered):
    """A `.claude/...md` path a prompt file names exists in the render, a quoted section it points to is a heading
    or a bold label there, and no pointer to CLAUDE.md goes without a quoted name."""
    missing = []
    for path in prompt_files(rendered):
        text, rel = path.read_text(), path.relative_to(rendered).as_posix()
        missing += [f"{rel}: {p}" for p in NAMED_PATH.findall(text) if not (rendered / p).is_file()]
        missing += [f"{rel}: angon_tooling/{p}" for p in broken_upstream_paths(text, golden.ROOT)]
        missing += [f"{rel}: unquoted pointer{m!r}" for m in UNQUOTED_POINTER.findall(text)]
        for name, target in QUOTED_POINTER.findall(text):
            label = re.compile(r"^\s*(?:[-*]\s+)?(?:#+\s+|\*\*)" + re.escape(name), flags=re.M)
            if not ((rendered / target).is_file() and label.search((rendered / target).read_text())):
                missing.append(f'{rel}: "{name}" in {target}')
    assert not missing, "pointers that do not resolve:\n" + "\n".join(missing)
