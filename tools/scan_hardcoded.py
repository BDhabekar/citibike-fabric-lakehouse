"""Fail when a URL or coordinate that belongs in the variable library is typed anywhere else.

Why: every environment-specific value lives in `vl_citibike` (docs/conventions.md §3). A pipeline,
notebook or script that types one of them in is pinned to one environment and silently ignores
the library. This scan is the `no-hardcoding` job of CI (task T075).

What it checks. The values are read from the library itself, so a new URL variable is covered
without editing this file:
  - every variable whose name ends in `_url` (and any value-set override of it), and
  - the coordinates `weather_latitude` and `weather_longitude`.
A URL matches when its text appears anywhere in a line (so a longer URL that starts with the base
URL is caught too). A coordinate matches only as a whole number, so `40.78291` or `140.7829` is
not a hit.

Where it looks. Every file Git tracks, except the places that are allowed to hold the values:
the library folder, `docs/`, `tests/`, `backlog/` (planning text) and Markdown files.

Run: `python tools/scan_hardcoded.py` from the repo root. Exit 0 = clean, 1 = hits (each printed
as `path:line: name = value`), 2 = the library could not be read.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

LIBRARY_DIR = "fabric/vl_citibike.VariableLibrary"
COORDINATE_VARS = ("weather_latitude", "weather_longitude")
ALLOWED_PREFIXES = (LIBRARY_DIR + "/", "docs/", "tests/", "backlog/")
ALLOWED_SUFFIXES = (".md",)


def watched_values(repo: Path) -> dict[str, set[str]]:
    """Return {variable name: set of values} for the URL and coordinate variables."""
    lib = repo / LIBRARY_DIR
    variables = json.loads((lib / "variables.json").read_text(encoding="utf-8"))["variables"]
    wanted = {v["name"] for v in variables if v["name"].endswith("_url") or v["name"] in COORDINATE_VARS}
    values: dict[str, set[str]] = {name: set() for name in wanted}
    for v in variables:
        if v["name"] in wanted and str(v.get("value", "")).strip():
            values[v["name"]].add(str(v["value"]).strip())
    for vs in sorted((lib / "valueSets").glob("*.json")):
        for o in json.loads(vs.read_text(encoding="utf-8")).get("variableOverrides", []):
            if o.get("name") in wanted and str(o.get("value", "")).strip():
                values[o["name"]].add(str(o["value"]).strip())
    return {k: v for k, v in values.items() if v}


def patterns(values: dict[str, set[str]]) -> list[tuple[str, str, re.Pattern]]:
    out = []
    for name, vals in sorted(values.items()):
        for val in sorted(vals):
            if name in COORDINATE_VARS:
                # Whole number only: no digit or dot on either side. The sign is dropped so that
                # a longitude written as "73.97 W" style, without its minus, is still caught.
                core = re.escape(val.lstrip("+-"))
                pat = re.compile(rf"(?<![\d.]){core}(?![\d])")
            else:
                pat = re.compile(re.escape(val.rstrip("/")))
            out.append((name, val, pat))
    return out


def is_allowed(path: str) -> bool:
    return path.startswith(ALLOWED_PREFIXES) or path.endswith(ALLOWED_SUFFIXES)


def tracked_files(repo: Path) -> list[str]:
    res = subprocess.run(["git", "ls-files", "-z"], cwd=repo, capture_output=True, check=True)
    return [p for p in res.stdout.decode("utf-8").split("\0") if p]


def scan(repo: Path, files: list[str]) -> list[str]:
    pats = patterns(watched_values(repo))
    hits = []
    for rel in files:
        if is_allowed(rel):
            continue
        path = repo / rel
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError, IsADirectoryError):
            continue  # binary files and files deleted in the working tree
        for no, line in enumerate(text.splitlines(), start=1):
            for name, val, pat in pats:
                if pat.search(line):
                    hits.append(f"{rel}:{no}: {name} = {val}")
    return hits


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", default=".", help="repo root (default: current folder)")
    args = ap.parse_args(argv)
    repo = Path(args.repo).resolve()
    try:
        hits = scan(repo, tracked_files(repo))
    except (OSError, KeyError, json.JSONDecodeError) as exc:
        print(f"no-hardcoding: cannot read {LIBRARY_DIR}: {exc}", file=sys.stderr)
        return 2
    if hits:
        print("no-hardcoding: values from vl_citibike typed outside the library:")
        print("\n".join(hits))
        print("Read the value from vl_citibike instead (docs/conventions.md §3).")
        return 1
    print("no-hardcoding: clean")
    return 0


if __name__ == "__main__":
    sys.exit(main())
