"""Command line entry of the angon library: `python3 -m angon`."""
import argparse
from pathlib import Path


def version():
    """Content of the VERSION file next to the package, or "unknown" when there is none (rendered instance)."""
    path = Path(__file__).resolve().parent.parent / "VERSION"
    return path.read_text().strip() if path.exists() else "unknown"


def main(argv=None):
    """Run the CLI; return the exit code."""
    parser = argparse.ArgumentParser(prog="angon", description="angon_tooling library")
    parser.add_argument("--version", action="version", version=version())
    parser.parse_args(argv)
    return 0
