"""Conformance runner, scorecard and pytest plugin."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from geo_mcp_conformance.checks import CHECKS, check_by_id, checks_for_suite
from geo_mcp_conformance.cli import main
from geo_mcp_conformance.runner import run_command, run_in_process
from geo_mcp_conformance.scorecard import render


def test_suite_is_stable() -> None:
    core = checks_for_suite("core")
    extended = checks_for_suite("extended")
    assert len(core) == 20
    assert len(extended) == 12
    assert len({check.id for check in CHECKS}) == len(CHECKS)
    assert checks_for_suite("all") == list(CHECKS)


def test_checks_reject_silent_wrong_answers() -> None:
    swapped = check_by_id("bbox-flags-swapped-axes")
    assert swapped.evaluate({"ok": True, "result": {"valid": True, "issues": []}})
    metres = check_by_id("bbox-metres-not-degrees")
    assert metres.evaluate({"ok": True, "result": {"valid": True, "issues": []}})
    window = check_by_id("window-oversize-refused")
    assert window.evaluate({"ok": True, "result": {"width": 20, "height": 20, "fetched": False}})
    licence = check_by_id("licence-field-present")
    assert licence.evaluate({"ok": True, "result": {"license": "  ", "present": True}})
    axis = check_by_id("crs-epsg-4326-lat-lon")
    assert axis.evaluate({"ok": True, "result": {"valid": True, "epsg_axis_order": ["lon", "lat"], "stac_axis_order": ["lon", "lat"], "unit": "degree", "crs_type": "geographic", "known": True, "issues": []}})


def test_in_process_core_suite_passes(capsys) -> None:
    scorecard = run_in_process("core")
    assert scorecard.ok is True
    assert scorecard.summary == {"passed": 20, "failed": 0, "errors": 0, "skipped": 0, "total": 20}
    assert scorecard.server["name"] == "eo-data-mcp"
    extended = run_in_process("extended")
    assert extended.ok is True
    assert extended.summary["passed"] == 12
    rendered = render(scorecard, "markdown")
    assert "crs-epsg-4326-lat-lon" in rendered
    assert "| passed |" in rendered
    json.loads(render(scorecard, "json"))
    assert main(["run", "--in-process", "--suite", "core", "--format", "json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["summary"]["passed"] == 20


def test_stdio_core_suite_passes() -> None:
    command = f"{sys.executable} -m eo_data_mcp serve --demo"
    scorecard = run_command(command, "core")
    failed = [(check.id, check.detail) for check in scorecard.checks if check.status != "passed"]
    assert failed == []
    assert scorecard.ok is True


def test_bad_server_is_an_error() -> None:
    scorecard = run_command(f"{sys.executable} -c 'import sys; sys.exit(3)'", "core")
    assert scorecard.ok is False
    assert scorecard.checks[0].status == "error"


def test_tool_map_can_fail_a_check() -> None:
    scorecard = run_in_process("core", tool_map={"validate_crs": "not-a-tool"})
    crs = next(check for check in scorecard.checks if check.id == "crs-epsg-4326-lat-lon")
    assert crs.status == "failed"
    assert "not offered" in crs.detail


def test_list_checks_and_plugin(tmp_path: Path, capsys) -> None:
    assert main(["list-checks", "--suite", "core"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert len(listed) == 20
    assert listed[0]["id"] == "crs-epsg-4326-lat-lon"
    test_file = tmp_path / "test_score.py"
    test_file.write_text(
        "def test_score(conformance_report):\n"
        "    assert conformance_report.ok\n"
        "    assert conformance_report.summary['passed'] == 20\n",
        encoding="utf-8",
    )
    env = dict(os.environ)
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            str(test_file),
            "-p",
            "geo_mcp_conformance.plugin",
            "--mcp-server",
            f"{sys.executable} -m eo_data_mcp serve --demo",
            "--mcp-suite",
            "core",
        ],
        check=False,
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env=env,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
