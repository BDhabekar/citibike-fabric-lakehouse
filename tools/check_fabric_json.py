"""Check that every `.json` and `.platform` file Fabric wrote under `fabric/` parses as JSON.

Why: Fabric Git integration reads these files when it syncs the workspace. A file broken by a bad
merge or a hand edit fails the sync in the portal, long after the pull request was merged. This is
the `json` job of CI (task T075).

Run: `python tools/check_fabric_json.py` from the repo root. Exit 0 = all parse, 1 = at least one
does not (each printed with the parser's message), 2 = no files found (wrong folder).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path


def fabric_json_files(root: Path) -> list[Path]:
    # `.platform` has no suffix to Python (the whole name is the stem), so it is matched by name.
    return sorted(p for p in (root / "fabric").rglob("*") if p.is_file() and (p.suffix == ".json" or p.name == ".platform"))


def main(argv: list[str] | None = None) -> int:
    root = Path(argv[0] if argv else ".").resolve()
    files = fabric_json_files(root)
    if not files:
        print(f"json: no .json or .platform files under {root / 'fabric'}", file=sys.stderr)
        return 2
    bad = []
    for p in files:
        try:
            # utf-8-sig: Fabric may write a byte-order mark; it is not an error.
            json.loads(p.read_text(encoding="utf-8-sig"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            bad.append(f"{p.relative_to(root).as_posix()}: {exc}")
    if bad:
        print("json: files that do not parse:")
        print("\n".join(bad))
        return 1
    print(f"json: {len(files)} files parse")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
