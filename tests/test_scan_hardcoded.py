"""Tests for tools/scan_hardcoded.py (task T075), on a made-up repo with a made-up library."""
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("scan_hardcoded", REPO_ROOT / "tools" / "scan_hardcoded.py")
scan_hardcoded = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(scan_hardcoded)

URL = "https://example.test/api/v1"
URL_PROD = "https://prod.example.test/api/v1"
LAT, LON = "12.3456", "-65.4321"


def _write(repo: Path, rel: str, text: str) -> None:
    p = repo / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


@pytest.fixture()
def repo(tmp_path):
    lib = scan_hardcoded.LIBRARY_DIR
    variables = [
        {"name": "env_name", "type": "String", "value": "dev"},
        {"name": "some_api_url", "type": "String", "value": URL},
        {"name": "weather_latitude", "type": "String", "value": LAT},
        {"name": "weather_longitude", "type": "String", "value": LON},
        {"name": "backfill_first_month", "type": "String", "value": "202604"},
    ]
    _write(tmp_path, f"{lib}/variables.json", json.dumps({"variables": variables}))
    _write(tmp_path, f"{lib}/valueSets/prod.json",
           json.dumps({"name": "prod", "variableOverrides": [{"name": "some_api_url", "value": URL_PROD}]}))
    _write(tmp_path, "fabric/nb_clean.Notebook/notebook-content.py", "x = lib.some_api_url\n")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    return tmp_path


def _run(repo: Path) -> list[str]:
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    return scan_hardcoded.scan(repo, scan_hardcoded.tracked_files(repo))


def test_reads_url_and_coordinate_values_from_the_library_and_value_sets(repo):
    vals = scan_hardcoded.watched_values(repo)
    assert vals == {"some_api_url": {URL, URL_PROD}, "weather_latitude": {LAT}, "weather_longitude": {LON}}


def test_clean_repo_has_no_hits(repo):
    assert _run(repo) == []


def test_url_typed_in_a_notebook_is_a_hit_with_path_and_line(repo):
    _write(repo, "fabric/nb_bad.Notebook/notebook-content.py", "a = 1\nu = '" + URL + "/archive?x=1'\n")
    assert _run(repo) == [f"fabric/nb_bad.Notebook/notebook-content.py:2: some_api_url = {URL}"]


def test_prod_override_value_is_also_watched(repo):
    _write(repo, "sql/x.sql", f"-- {URL_PROD}\n")
    assert _run(repo) == [f"sql/x.sql:1: some_api_url = {URL_PROD}"]


def test_coordinates_match_whole_numbers_only(repo):
    _write(repo, "kql/a.kql", f"let lat = {LAT};\nlet lon = 65.4321;\nlet other = {LAT}9;\nlet other2 = 1{LAT};\n")
    assert _run(repo) == [
        f"kql/a.kql:1: weather_latitude = {LAT}",
        f"kql/a.kql:2: weather_longitude = {LON}",
    ]


@pytest.mark.parametrize("rel", [
    f"{scan_hardcoded.LIBRARY_DIR}/settings.json",
    "docs/sources.md", "docs/notes.txt", "tests/fixture.py", "backlog/EP01.md", "README.md",
])
def test_allowed_places_are_not_scanned(repo, rel):
    _write(repo, rel, f"{URL} {LAT}\n")
    assert _run(repo) == []


def test_untracked_files_are_not_scanned(repo):
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    _write(repo, "scratch.py", URL + "\n")  # never added to Git
    assert scan_hardcoded.scan(repo, scan_hardcoded.tracked_files(repo)) == []


def test_main_exit_codes(repo, capsys):
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    assert scan_hardcoded.main(["--repo", str(repo)]) == 0
    _write(repo, "tools/bad.py", URL + "\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    assert scan_hardcoded.main(["--repo", str(repo)]) == 1
    assert "tools/bad.py:1" in capsys.readouterr().out
    (repo / scan_hardcoded.LIBRARY_DIR / "variables.json").unlink()
    assert scan_hardcoded.main(["--repo", str(repo)]) == 2
