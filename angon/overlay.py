"""Digest of a project's angon_local/ overlay: render records it in the manifest, the session status compares it."""
import hashlib
import os


def overlay_digest(root):
    """sha256 over the overlay's files (relative paths + contents, `__pycache__` skipped), or None if `root` is no dir."""
    if not os.path.isdir(root):
        return None
    h = hashlib.sha256()
    files = []
    for base, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        files += [os.path.join(base, n) for n in names]
    for f in sorted(files, key=lambda f: os.path.relpath(f, root)):
        with open(f, "rb") as fh:
            h.update(os.path.relpath(f, root).encode() + b"\0" + fh.read() + b"\0")
    return h.hexdigest()
