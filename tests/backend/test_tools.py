import json
from datetime import date, timedelta
from math import sqrt
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.analytics import tools
from backend.analytics.evidence import REGISTRY
from backend.analytics.kpi import kitagawa
from backend.analytics.tools import TOOL_SPECS, run_tool


@pytest.fixture(scope="module")
def oracle():
    path = Path(__file__).resolve().parents[2] / "evaluation/kaspia_v1/oracle_metrics.json"
    return json.loads(path.read_text(encoding="utf-8"))


def assert_close(actual, expected):
    if isinstance(expected, dict):
        expected = expected["value"]
    assert actual == pytest.approx(float(expected), abs=1e-6, rel=0)


@pytest.mark.parametrize(("entity_type", "entity_id"), [("line", "L1"), ("machine", "M102")])
def test_kpis(oracle, entity_type, entity_id):
    for kpi in oracle["kpis"]["baseline"][entity_type][entity_id]["kpis"]:
        result = run_tool(
            "compare_kpi", {"entity_type": entity_type, "entity_id": entity_id, "kpi": kpi}
        )["result"]
        values = [oracle["kpis"][period][entity_type][entity_id]["kpis"][kpi]
                  for period in ("baseline", "current")]
        for period, expected in zip(("baseline", "current"), values):
            assert_close(result[period]["value"], expected)
        assert_close(result["delta"], float(values[1]["value"]) - float(values[0]["value"]))


@pytest.mark.parametrize("kpi", ["units_per_run_hour", "scrap_rate"])
def test_kitagawa_oracle(oracle, kpi):
    result = run_tool("kitagawa_decompose", {"line_id": "L1", "kpi": kpi})["result"]
    expected = oracle["kitagawa"][f"L1_{kpi}_by_sku"]
    for key in ("R0", "R1", "delta", "rate_effect", "mix_effect", "residual"):
        assert_close(result[key], expected[key])
    assert abs(result["residual"]) < 1e-9
    for sku, row in expected["segments"].items():
        assert_close(result["segments"][sku]["mix_term_centred"], row["mix_term_centred"])
    if kpi == "scrap_rate":
        assert_close(result["z"], oracle["l1"]["scrap_two_prop_current_vs_baseline"]["line:L1"]["z"])


@pytest.mark.parametrize(("entity_type", "entity_id"), [("line", "L1"), ("machine", "M102")])
def test_lmdi(oracle, entity_type, entity_id):
    result = run_tool("lmdi_oee", {"entity_type": entity_type, "entity_id": entity_id})["result"]
    expected = oracle["lmdi"][f"{entity_id}_oee"]
    for key in ("V0", "V1", "delta", "residual"):
        assert_close(result[key], expected[key])
    assert result["OEE0"] == result["V0"]
    assert result["OEE1"] == result["V1"]
    assert abs(result["residual"]) < 1e-9
    for key, value in expected["effects"].items():
        assert_close(result["effects"][key], value)


def test_downtime(oracle):
    result = run_tool("downtime_breakdown", {"machine_id": "M102"})["result"]
    for period in ("baseline", "current"):
        for key, values in oracle["downtime"][period].items():
            machine, _, code = key.split("|")
            if machine == "M102":
                for metric, expected in values.items():
                    assert_close(result["by_reason_code"][code][period][metric], expected)
    assert result["by_reason_code"]["DT-COOL"]["first_date_of_increase"] == (
        oracle["onsets"]["F2_first_dt_cool_m102_current"]
    )
    assert result["first_date_of_increase"] == result["by_reason_code"]["DT-COOL"]["first_date_of_increase"]


def test_scrap_crosstab(oracle):
    result = run_tool("scrap_crosstab", {
        "machine_id": "M202", "dims": ["material_lot_id", "shift", "operator_id"],
    })["result"]
    reference = oracle["f4_m202_scrap"]
    for table, key in [
        ("shift", "by_shift"), ("operator_id", "by_operator"), ("material_lot_id", "by_lot"),
        ("material_lot_id|shift", "lot_x_shift"),
        ("material_lot_id|operator_id", "lot_x_operator"), ("shift|operator_id", "shift_x_operator"),
    ]:
        actual = result["tables"][table]
        expected = reference["current"][key]
        assert actual.keys() == expected.keys()
        for group, values in expected.items():
            for metric, value in values.items():
                assert_close(actual[group][metric], value)
    hot_lot = reference["hot_lot"]
    for dim, key, test in [
        ("material_lot_id", hot_lot, "hot_lot_vs_other_lots"),
        ("shift", "S3", "S3_vs_other_shifts"),
        ("operator_id", "OP-207", "OP207_vs_other_operators"),
    ]:
        assert_close(result["tables"][dim][key]["z_vs_rest"], reference["z_tests"][test]["z"])


def test_kitagawa_hand_fixture():
    baseline = {"A": (800, 8), "B": (200, 20)}
    current = {"A": (600, 3), "B": (400, 36)}
    result = kitagawa(baseline, current)
    for key, value in {"delta": 0.011, "rate_effect": -0.0065, "mix_effect": 0.0175,
                       "residual": 0}.items():
        assert_close(result[key], value)
    assert result["simpson_reversal"]
    assert result["rate_opposes_delta"]
    assert_close(result["segments"]["A"]["mix_term_centred"], 0.0052)
    assert_close(result["segments"]["B"]["mix_term_centred"], 0.0123)


def test_kitagawa_abstains_without_a_denominator():
    result = kitagawa({}, {"A": (600, 3)})
    assert result["delta"] is None
    assert result["residual"] is None
    assert result["simpson_reversal"] is False


def test_calibration_uses_ratios_of_sums_and_baseline_split(monkeypatch):
    weeks = [(100, 1000)] * 4 + [(8, 10)] * 4
    monkeypatch.setattr(tools, "bootstrap_draws", lambda: [[*range(8), 4, 5, 6, 7]])
    expected = (32 / 40 - 432 / 4040) * sqrt(8 / 7)
    assert_close(tools.calibrated_threshold(weeks), expected)

    monkeypatch.setattr(tools, "bootstrap_draws", lambda: [[0] * 12])
    assert_close(tools.calibrated_threshold(weeks), 0.7)
    assert tools.calibrated_threshold([(0, 0)] * 8) is None


def test_scan_uses_baseline_blocks_and_registers_ranked_candidates():
    assert len({spec["function"]["name"] for spec in TOOL_SPECS}) == 12
    evidence = run_tool("scan_anomalies", {})
    assert REGISTRY[evidence["evidence_id"]] == evidence
    assert run_tool("scan_anomalies", {})["evidence_id"] == evidence["evidence_id"]
    scan = evidence["result"]
    method = scan["method"]
    start, end = method["baseline"]
    assert method["block_weeks"] == 1
    assert method["baseline_blocks_per_draw"] == 8
    assert method["current_blocks_per_draw"] == 4
    assert len(method["eligible_blocks"]) == 8
    assert method["eligible_blocks"][0][0] == start
    assert method["eligible_blocks"][-1][1] == end
    for offset, (a, b) in enumerate(method["eligible_blocks"]):
        monday = date.fromisoformat(start) + timedelta(weeks=offset)
        assert monday.weekday() == 0
        assert date.fromisoformat(a) == monday
        assert date.fromisoformat(b) == monday + timedelta(days=6)

    candidates = scan["candidates"]
    ranking = [(bool(row.get("derivative_of")), row["severity"] is None, -(row["severity"] or 0))
               for row in candidates]
    assert ranking == sorted(ranking)
    by_id = {row["candidate_id"]: row for row in candidates}
    for row in scan["candidates"]:
        assert abs(row["delta"]) > row["threshold"]
        assert row["threshold"] == scan["thresholds"][row["entity_id"]][row["kpi"]]
        if parent := row.get("derivative_of"):
            assert parent in by_id
    assert by_id["L1:availability"]["derivative_of"] == "M102:availability"
    assert by_id["M102:oee"]["derivative_of"] == "M102:availability"


def test_scan_root_candidates_and_threshold_floors():
    scan = run_tool("scan_anomalies", {})["result"]
    root_ids = {row["candidate_id"] for row in scan["candidates"] if not row.get("derivative_of")}
    assert {"M102:availability", "M202:scrap_rate", "M302:performance", "L1:units_per_run_hour"} <= root_ids

    overview = run_tool("plant_overview", {})["result"]
    for record in overview["entities"]:
        by_kpi = scan["thresholds"][record["entity"]["id"]]
        for kpi, metric in record["kpis"].items():
            if kpi in ("units_per_run_hour", "good_per_planned_hour"):
                floor = 0.03 * metric["baseline"]
            else:
                floor = 0.005 if kpi == "scrap_rate" else 0.015
            assert by_kpi[kpi] >= floor


def test_severity_sort_puts_missing_scores_last():
    rows = [
        {"candidate_id": "missing", "severity": None},
        {"candidate_id": "lower", "severity": 1.2},
        {"candidate_id": "higher", "severity": 2.0},
    ]
    assert [row["candidate_id"] for row in sorted(rows, key=tools.severity_order)] == [
        "higher", "lower", "missing",
    ]


def test_overview_maps_root_cards_to_incident_keys():
    from backend.api.main import app

    with TestClient(app) as client:
        response = client.get("/api/overview")
    assert response.status_code == 200
    cards = {row["candidate_id"]: row for row in response.json()["cards"] if row["incident_key"]}
    assert {key: row["incident_key"] for key, row in cards.items()} == {
        "L1:units_per_run_hour": "mix",
        "M102:availability": "cooling",
        "M202:scrap_rate": "leak",
        "M302:performance": "packing",
    }
    assert all(not row.get("derivative_of") for row in cards.values())


def make_run(sku="A", lot="other", produced=100, scrap=0, day="2026-11-02"):
    return {
        "sku_id": sku, "material_lot_id": lot, "machine_id": "M202", "line_id": "L2", "date": day,
        "planned_busy_min": 60, "run_min": 60, "short_stop_count": 0,
        "produced_units": produced, "scrap_units": scrap, "good_units": produced - scrap,
        "ideal_x_produced": produced * 0.3, "ideal_x_good": (produced - scrap) * 0.3,
    }


def test_remove_lot_preserves_sku_volume(monkeypatch):
    monkeypatch.setattr(tools, "production", lambda: [
        make_run(lot="excluded", produced=60, scrap=30),
        make_run(lot="other-a", produced=40, scrap=4),
        make_run(sku="B", lot="other-b", produced=100, scrap=1),
    ])
    result = tools.whatif("remove_lot", machine_id="M202", lot="excluded")["result"]
    assert_close(result["current"], 35 / 200)
    assert_close(result["projected"], (4 + 6 + 1) / 200)


def test_whatif_abstains_without_required_denominators(monkeypatch):
    monkeypatch.setattr(tools, "production", lambda: [
        make_run(lot="excluded"), make_run(produced=0), make_run(sku="B"),
    ])
    for scenario, args in (
        ("restore_mix", {"line_id": "L2", "weight": 0.5}),
        ("restore_availability", {"machine_id": "M202"}),
        ("remove_lot", {"machine_id": "M202", "lot": "excluded"}),
    ):
        result = tools.whatif(scenario, **args)["result"]
        assert result["projected"] is None
        assert result["delta"] is None
        assert result["abstention"]

    unchanged = tools.whatif("restore_mix", line_id="L2", weight=0)["result"]
    assert unchanged["projected"] == unchanged["current"]


def test_correlate_check_requires_adverse_change_and_three_observations(monkeypatch):
    dates = [date(2026, 9, 7) + timedelta(weeks=week) for week in range(12)]
    runs = [make_run(day=day.isoformat()) for day in dates]
    monkeypatch.setattr(tools, "production", lambda: runs)
    monkeypatch.setattr(tools, "read_rows", lambda name: {"quality_rejects": []}[name])
    monkeypatch.setattr(tools, "log_rows", lambda source: {"work_orders": [
        {"machine_id": "M202", "date": runs[8]["date"], "wo_type": "PM"},
    ]}[source])

    def event(day, reason, incident):
        return {"machine_id": "M202", "date": day, "reason_code": reason,
                "incident_id": incident, "duration_min": 10}

    events = [event(row["date"], "decreased", f"{i}-{stop}")
              for i, row in enumerate(runs) for stop in range(2 if i < 8 else 1)]
    events += [event(runs[8]["date"], "sparse", str(i // 2)) for i in range(4)]
    monkeypatch.setattr(tools, "downtime", lambda: events)
    result = tools.correlate_check("M202", "availability")["result"]
    checks = {row["key"]: row for row in result["checks"]}
    assert checks.keys() == {"decreased", "sparse", "short_stop_count"}
    assert checks["decreased"]["delta"] < 0
    assert checks["decreased"]["observation_counts"]["current"] == 4
    assert checks["sparse"]["observation_counts"]["current"] == 2
    assert not result["changed"]
    assert result["no_structured_correlate_changed"]
    assert set(result["checks_not_covered"]) == {"log text", "mix", "lot", "operator"}

    events.append(event(runs[8]["date"], "sparse", "third incident"))
    changed = tools.correlate_check("M202", "availability")["result"]
    assert not changed["no_structured_correlate_changed"]
    assert [row["key"] for row in changed["changed"]] == ["sparse"]
