"""Prompt text hygiene of a rendered instance (task #0111): one source per rule, a word budget for CLAUDE.md."""
import re

import pytest

import golden

SHINGLE = 15  # words: long enough that shared phrasing ("run the repo's test command") is not a copied rule
# Ratchet towards 1908 words (F13, task #0112): lower LIMIT to the measured count whenever a change cuts words.
LIMIT = 4380


@pytest.fixture(scope="module")
def shop(tmp_path_factory):
    return golden.render_case("shop", tmp_path_factory.mktemp("shop") / "p")


def prompt_files(root):
    claude = root / ".claude"
    return [root / "CLAUDE.md", *sorted(claude.glob("skills/*/SKILL.md")), *sorted(claude.glob("agents/*.md")),
            *sorted(claude.glob("rules/*.md"))]


def group(root, path):
    """One group for the specialist agents and repo rules: they render the same repo context on purpose.

    Known exception, kept for now: the profile rules sit in both the agent and the repo rule of a repo.
    """
    rel = path.relative_to(root).as_posix()
    return "per-repo" if re.fullmatch(r"\.claude/(agents/angon-\w+-specialist|rules/angon-repo-\w+)\.md", rel) else rel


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
