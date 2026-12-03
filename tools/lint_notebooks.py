"""Lint the notebooks Fabric writes to Git (`fabric/<name>.Notebook/notebook-content.py`) with ruff.

Why a wrapper. A notebook's Git file is Python with comment markers, except for two things ruff cannot
know about:
  - Line magics are written as they are typed: `%run nb_lib_common` is a bare line, which is not
    Python, so ruff would stop at a syntax error. (Cell magics such as `%%configure` are written as
    `# MAGIC` comments and are already safe.) Seen in T029, Dec 3, 2026.
  - Names the notebook never defines: Fabric's session globals (`spark`, `notebookutils`, ...) and every
    name a `%run` brings in from the notebook it runs.
So each file is passed to ruff on stdin with its magic lines turned into comments (line numbers do not
move), under its real path so `ruff.toml` and its per-file rules still apply, and with those names
declared as builtins. Everything else ruff reports as usual.

This is part of the `lint` job of CI (task T075). Run: `python tools/lint_notebooks.py` from the repo
root. Exit 0 = clean, 1 = ruff found something, 2 = a `%run` names a notebook that is not in fabric/.
"""
from __future__ import annotations

import ast
import re
import subprocess
import sys
from pathlib import Path

# Globals a Fabric PySpark session provides without an import.
FABRIC_GLOBALS = ("spark", "sc", "sqlContext", "notebookutils", "mssparkutils", "display")
RUN_RE = re.compile(r"^%run\s+([A-Za-z0-9_]+)\s*$")


def notebook_files(root: Path) -> list[Path]:
    return sorted((root / "fabric").glob("*.Notebook/notebook-content.py"))


def neutralise_magics(text: str) -> str:
    """Turn every line that starts with '%' into a comment; keep all line numbers."""
    return "\n".join(("# " + line) if line.startswith("%") else line for line in text.split("\n"))


def run_targets(text: str) -> list[str]:
    """Names of the notebooks a file pulls in with `%run <name>`."""
    return [m.group(1) for line in text.splitlines() if (m := RUN_RE.match(line.strip()))]


def top_level_names(source: str) -> set[str]:
    """Functions, classes, assignments and imports at module level of (neutralised) notebook code."""
    names: set[str] = set()
    for node in ast.parse(source).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                names.update(n.id for n in ast.walk(t) if isinstance(n, ast.Name))
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names.update((a.asname or a.name).split(".")[0] for a in node.names)
    return names


def names_from_runs(root: Path, text: str, seen: frozenset[str] = frozenset()) -> set[str]:
    """Every name the `%run` chain of a notebook defines (Fabric allows nesting; recursion is refused)."""
    names: set[str] = set()
    for target in run_targets(text):
        if target in seen:
            continue
        path = root / "fabric" / f"{target}.Notebook" / "notebook-content.py"
        if not path.is_file():
            raise FileNotFoundError(f"%run {target}: no {path.relative_to(root).as_posix()}")
        sub = path.read_text(encoding="utf-8")
        names |= top_level_names(neutralise_magics(sub))
        names |= names_from_runs(root, sub, seen | {target})
    return names


def lint_file(root: Path, path: Path, ruff: str = "ruff") -> subprocess.CompletedProcess:
    text = path.read_text(encoding="utf-8")
    builtins = sorted(set(FABRIC_GLOBALS) | names_from_runs(root, text))
    cmd = [
        ruff, "check", "--output-format", "concise",
        "--config", f"builtins = {builtins!r}".replace("'", '"'),
        "--stdin-filename", path.relative_to(root).as_posix(), "-",
    ]
    return subprocess.run(cmd, cwd=root, input=neutralise_magics(text), text=True, capture_output=True)


def main(argv: list[str] | None = None) -> int:
    root = Path(argv[0] if argv else ".").resolve()
    files = notebook_files(root)
    worst = 0
    for path in files:
        try:
            res = lint_file(root, path)
        except FileNotFoundError as exc:
            print(f"{path.relative_to(root).as_posix()}: {exc}")
            worst = 2
            continue
        if res.returncode != 0:
            sys.stdout.write(res.stdout or res.stderr)
            worst = max(worst, 1)
    print(f"lint_notebooks: {len(files)} notebook files checked" + ("" if worst == 0 else ", problems above"))
    return worst


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
