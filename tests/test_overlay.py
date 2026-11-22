"""angon.overlay.overlay_digest: one digest of angon_local/ for render (manifest) and the session status (drift)."""
from angon.overlay import overlay_digest

# the value the two former copies (angon.py, session_status.py) gave for this tree before task #0129 merged them
PINNED = "10e3b878b54828c6b3a94092831f6435197fe22b0a24b96cb903b5c4eeb13f80"


def overlay(root):
    for rel, data in {"components/x/y.md": b"a\n", "profiles/p.md": b"b", "components/x/__pycache__/c.pyc": b"zz",
                      "z.txt": b"top\n"}.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(data)
    return root


def test_digest_is_pinned_and_skips_bytecode(tmp_path):
    root = overlay(tmp_path / "angon_local")
    assert overlay_digest(root) == PINNED
    assert overlay_digest(str(root)) == PINNED
    (root / "components/x/__pycache__/d.pyc").write_bytes(b"new")
    assert overlay_digest(root) == PINNED


def test_digest_changes_with_a_file_and_is_none_without_the_dir(tmp_path):
    root = overlay(tmp_path / "angon_local")
    (root / "profiles/p.md").write_bytes(b"c")
    assert overlay_digest(root) != PINNED
    assert overlay_digest(tmp_path / "missing") is None
