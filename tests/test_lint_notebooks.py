"""Tests for tools/lint_notebooks.py (task T075), on made-up notebook files in a temporary repo."""
import importlib.util
import shutil
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("lint_notebooks", REPO_ROOT / "tools" / "lint_notebooks.py")
lint_notebooks = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lint_notebooks)

HEADER = "# Fabric notebook source\n\n# METADATA ********************\n\n# META {}\n\n"
LIB = HEADER + "# CELL ********************\n\nimport re\n\nLIMIT = 3\n\n\ndef helper(x):\n    return re.escape(x)\n"
USER = (
    HEADER
    + "# PARAMETERS CELL ********************\n\nrun_id = \"manual\"\n\n"
    + "# CELL ********************\n\n%run nb_lib\n\n"
    + "# CELL ********************\n\n# MAGIC %%configure\n"
    + "df = spark.range(LIMIT)\nnotebookutils.notebook.exit(helper(run_id))\n"
)

needs_ruff = pytest.mark.skipif(shutil.which("ruff") is None, reason="ruff not installed")


def _nb(root: Path, name: str, text: str) -> Path:
    p = root / "fabric" / f"{name}.Notebook" / "notebook-content.py"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def test_magic_lines_become_comments_and_lines_do_not_move():
    text = "a = 1\n%run nb_lib\n# MAGIC %%configure\nb = 2\n"
    out = lint_notebooks.neutralise_magics(text)
    assert out.splitlines() == ["a = 1", "# %run nb_lib", "# MAGIC %%configure", "b = 2"]
    compile(out, "x", "exec")


def test_run_targets_and_their_names_are_collected(tmp_path):
    _nb(tmp_path, "nb_lib", LIB)
    assert lint_notebooks.run_targets(USER) == ["nb_lib"]
    assert lint_notebooks.names_from_runs(tmp_path, USER) == {"re", "LIMIT", "helper"}


def test_nested_and_circular_runs_end(tmp_path):
    _nb(tmp_path, "nb_a", HEADER + "%run nb_b\n\nA = 1\n")
    _nb(tmp_path, "nb_b", HEADER + "%run nb_a\n\nB = 2\n")
    assert lint_notebooks.names_from_runs(tmp_path, "%run nb_a\n") == {"A", "B"}


def test_missing_run_target_is_reported(tmp_path):
    with pytest.raises(FileNotFoundError, match="nb_nowhere"):
        lint_notebooks.names_from_runs(tmp_path, "%run nb_nowhere\n")


@needs_ruff
def test_clean_notebook_passes_and_undefined_name_fails(tmp_path):
    shutil.copy(REPO_ROOT / "ruff.toml", tmp_path / "ruff.toml")
    _nb(tmp_path, "nb_lib", LIB)
    _nb(tmp_path, "nb_user", USER)
    assert lint_notebooks.main([str(tmp_path)]) == 0
    _nb(tmp_path, "nb_bad", HEADER + "# CELL ********************\n\nx = not_defined_anywhere\n")
    assert lint_notebooks.main([str(tmp_path)]) == 1


@needs_ruff
def test_missing_run_target_fails_main(tmp_path):
    shutil.copy(REPO_ROOT / "ruff.toml", tmp_path / "ruff.toml")
    _nb(tmp_path, "nb_user", USER)  # nb_lib is not there
    assert lint_notebooks.main([str(tmp_path)]) == 2
