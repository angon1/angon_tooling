"""Prompt text hygiene of a rendered instance (tasks #0111, #0112): one source per rule, a word budget for CLAUDE.md,
path-scoped rules files and pointers that resolve."""
import re

import pytest

import golden

SHINGLE = 15  # words: long enough that shared phrasing ("run the repo's test command") is not a copied rule
# Tooling regression ratchet on a fixed fixture (`shop`), not a limit on a user's project (F13 target 1908 words,
# task #0112): lower LIMIT to the measured count whenever a change cuts words; never raise it to fit new text.
LIMIT = 1902


@pytest.fixture(scope="module")
def shop(tmp_path_factory):
    return golden.render_case("shop", tmp_path_factory.mktemp("shop") / "p")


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
    lines = (shop / "CLAUDE.md").read_text().splitlines()
    count = len(" ".join(line for line in lines if not line.lstrip().startswith("@")).split())
    assert count <= LIMIT, f"rendered CLAUDE.md has {count} words, budget {LIMIT}"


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
UNQUOTED_POINTER = re.compile(r'(?<!")\s(?:rule|section|criteria) in CLAUDE\.md')


def test_pointers_resolve(rendered):
    """A `.claude/...md` path a prompt file names exists in the render, a quoted section it points to is a heading
    or a bold label there, and no pointer to CLAUDE.md goes without a quoted name."""
    missing = []
    for path in prompt_files(rendered):
        text, rel = path.read_text(), path.relative_to(rendered).as_posix()
        missing += [f"{rel}: {p}" for p in NAMED_PATH.findall(text) if not (rendered / p).is_file()]
        missing += [f"{rel}: unquoted pointer{m!r}" for m in UNQUOTED_POINTER.findall(text)]
        for name, target in QUOTED_POINTER.findall(text):
            label = re.compile(r"^\s*(?:[-*]\s+)?(?:#+\s+|\*\*)" + re.escape(name), flags=re.M)
            if not ((rendered / target).is_file() and label.search((rendered / target).read_text())):
                missing.append(f'{rel}: "{name}" in {target}')
    assert not missing, "pointers that do not resolve:\n" + "\n".join(missing)
