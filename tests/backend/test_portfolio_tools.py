import json
from pathlib import Path
import shutil
import subprocess
import sys

from backend.agent import replay

ROOT = Path(__file__).resolve().parents[2]
CSV = ROOT / "data/synthetic/kaspia_v1"


def test_csv_comparison_without_model_or_full_site_schema(tmp_path):
    for table in ("production_runs.csv", "routings.csv"):
        shutil.copy(CSV / table, tmp_path)
    result = subprocess.run(
        [sys.executable, "-m", "scripts.compare_csv", "--data", str(tmp_path),
         "--entity-id", "L1", "--baseline", "2026-09-07", "2026-11-01",
         "--current", "2026-11-02", "2026-11-29"],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=True,
    )
    output = json.loads(result.stdout)
    assert output["result"]["baseline"]["value"] > output["result"]["current"]["value"]
    assert set(output["files"]) == {"production_runs.csv", "routings.csv"}


def test_demo_replays_are_fallback_only(tmp_path, monkeypatch):
    fallback = tmp_path / "mock"
    monkeypatch.setattr(replay, "DEMO_RUNS_DIR", fallback)
    reports = [{"t": 0, "kind": "report", "report": {"replay": False}}]
    replay.save_run("portfolio-test", "demonstration", reports, {}, directory=fallback)
    assert replay.load_latest("portfolio-test")["audit_id"] == "demonstration"
