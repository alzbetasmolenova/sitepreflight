"""Print the CHANGELOG.md section for a version (used by the release workflow).

Usage: python scripts/release_notes.py 0.1.0
"""

import re
import sys
from pathlib import Path


def notes(version: str, changelog: str) -> str:
    pattern = rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## |\Z)"
    match = re.search(pattern, changelog, flags=re.M | re.S)
    if not match:
        raise SystemExit(f"CHANGELOG.md has no section for {version}")
    return match.group(1).strip() + "\n"


if __name__ == "__main__":
    text = Path(__file__).resolve().parent.parent.joinpath("CHANGELOG.md").read_text("utf-8")
    sys.stdout.write(notes(sys.argv[1].removeprefix("v"), text))
