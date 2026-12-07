"""Regression and unit tests for N-BE agent fixes."""

import asyncio
import json
from pathlib import Path
import threading
import time

from fastapi.testclient import TestClient
import pytest

from backend.agent.llm import BudgetError, OpenRouterError, UsageLedger
from backend.agent.loop import PHASE_LABELS, _observation, run_audit
from backend.agent.replay import load_latest, replay_events, restore_evidence, save_run
from backend.agent.report import build_report
from backend.agent.smoke import _OfflineClient
from backend.agent.verifier import Verifier
from backend.analytics.evidence import REGISTRY
from backend.analytics.tools import run_tool
from backend.api.main import app


LEAK_RUN_PATH = Path(__file__).resolve().parents[2] / "backend" / ".runs" / "leak_20261202T115210.381927Z.json"


def _leak_evidence_and_hypotheses() -> tuple[dict[str, dict], dict, dict[str, dict]]:
    if LEAK_RUN_PATH.is_file():
        saved = json.loads(LEAK_RUN_PATH.read_text(encoding="utf-8"))
        evidence = saved["evidence"]
        report_ev = [e for e in saved["events"] if e["kind"] == "report"][-1]["report"]
        hypotheses = {h["id"]: h for h in report_ev["hypotheses"]}
    else:
        ev_list = [
            run_tool("scan_anomalies", {}),
            run_tool("compare_kpi", {"entity_type": "machine", "entity_id": "M202", "kpi": "scrap_rate"}),
            run_tool("daily_series", {"entity_type": "machine", "entity_id": "M202", "kpi": "scrap_rate"}),
            run_tool("correlate_check", {"machine_id": "M202", "kpi": "scrap_rate"}),
            run_tool("scrap_crosstab", {"machine_id": "M202", "dims": ["material_lot_id", "shift", "operator_id"]}),
            run_tool("logs_search", {"date_from": "2026-11-14", "date_to": "2026-11-27", "machine_id": "M202"}),
            run_tool("kitagawa_decompose", {"line_id": "L2", "kpi": "scrap_rate"}),
            run_tool("material_trace", {"material_lot_id": "LT-40250"}),
        ]
        evidence = {item["evidence_id"]: item for item in ev_list}
        hypotheses = {
            "h1": {"id": "h1", "text": "M202-də brak artımı material partiyası ilə bağlıdır.",
                   "status": "supported", "evidence_ids": [ev_list[4]["evidence_id"]]},
            "h2": {"id": "h2", "text": "Növbə və operator fərqi brak artımını izah edir.",
                   "status": "ruled_out", "reason": "LT-40250 bütün növbələrdə yüksəkdir.",
                   "evidence_ids": [ev_list[4]["evidence_id"]]},
        }
    candidate = {"entity_type": "machine", "entity_id": "M202", "kpi": "scrap_rate", "delta": 0.0228}
    return evidence, candidate, hypotheses


def _find_ev_id(evidence: dict[str, dict], tool: str, predicate=None) -> str:
    for key, item in evidence.items():
        if item["tool"] == tool and (predicate is None or predicate(item)):
            return key
    raise AssertionError(f"Missing evidence for tool {tool}")


def test_leak_regression_zero_citation_and_plain_number_failures():
    """Replay leak run's evidence with realistic model finish arguments and expect 0 failures."""
    evidence, candidate, hypotheses = _leak_evidence_and_hypotheses()
    cmp_id = _find_ev_id(
        evidence, "compare_kpi",
        lambda it: it["args"].get("window_a", "baseline") == "baseline" and it["result"].get("delta", 0) > 0,
    )
    xtab_id = _find_ev_id(evidence, "scrap_crosstab")
    corr_id = _find_ev_id(evidence, "correlate_check")
    mat_id = _find_ev_id(evidence, "material_trace")
    logs_id = _find_ev_id(evidence, "logs_search")
    kita_id = _find_ev_id(evidence, "kitagawa_decompose")

    draft = {
        "headline": "M202-də brak artıb",
        "verdict_plain": "LT-40250 partiyasında 9.42% brak qeydə alınıb.",
        "what_happened": {
            "text": "M202-də brak dərəcəsi 1.49%-dən 3.77%-ə yüksəlib (+2.28 faiz bəndi).",
            # Test non-canonical citation forms that previously caused false failures.
            "claims": [f"{cmp_id}#/result/delta", f"[{cmp_id}]"],
        },
        "possible_cause": {
            "text": (
                "LT-40250 partiyasında brak 9.42% təşkil edir və hidravlik sızma qüsurları "
                "+2.05pp artıb. L2-də məhsul çeşidi təsiri 0.00pp, daxili sürət təsiri isə +1.16 faiz bəndidir."
            ),
            "confidence": "partial",
            "claims": [
                f"{xtab_id}: LT-40250 rate",
                corr_id.rsplit("-", 1)[-1],  # short 8-char hash
                f"Material trace ({mat_id})",
                logs_id,
                f"{kita_id}#/result/rate_effect",
            ],
        },
        "next_steps": [
            {
                "action": "LT-40250 qalığını karantinə alın və SUP-131 partiyasını təkrar yoxlayın.",
                "owner": "Keyfiyyət",
                "why": "LT-40250 partiyası 9.42% brak göstərir.",
                "claims": [xtab_id, mat_id],
            },
            {
                "action": "2026-11-24 təmirindən sonra M202 sızma sınağı stendini təkrar yoxlayın.",
                "owner": "Texniki xidmət",
                "why": "Hidravlik sızma qüsurları artıb.",
                "claims": [logs_id, corr_id],
            },
        ],
        "business": "M202-də brak dərəcəsi +2.28 faiz bəndi yüksəlib, əsas itki LT-40250 partiyasındadır.",
        "unknowns": [
            "LT-40250 partiyasının M201-də fərqli nəticə verməsi əlavə yoxlama tələb edir.",
            "Tədbirlərin təsiri hələ müstəqil sınaqdan keçməyib.",
        ],
        "unknowns_claims": [mat_id, xtab_id],
    }

    report = build_report(
        draft, evidence=evidence, candidate=candidate, hypotheses=hypotheses,
        model="fixture-model", cost_usd=0.02, tool_calls=12,
    )
    assert report["verification"]["failed"] == []
    assert report["headline"] == "M202-də brak artıb"
    assert report["verdict_badge"]["level"] == "qismən"
    assert "9.42%" in report["verdict_badge"]["plain"]
    assert "1.49%" in report["what_happened"]["text"]
    assert report["what_happened"]["claims"] == [cmp_id]
    assert "9.42%" in report["possible_cause"]["text"]
    assert len(report["next_steps"]) == 2
    assert report["next_steps"][0]["owner"] == "Keyfiyyət"
    assert report["next_steps"][1]["owner"] == "Texniki xidmət"
    assert len(report["unknowns_list"]) == 2
    assert isinstance(report["unknowns"], str)
    assert report["kpi_card"]["label"] == "Brak dərəcəsi"
    assert report["kpi_card"]["baseline"] == pytest.approx(1.49, abs=0.02)
    assert report["kpi_card"]["current"] == pytest.approx(3.77, abs=0.02)
    assert report["kpi_card"]["delta"] == pytest.approx(2.28, abs=0.02)
    assert report["kpi_card"]["better_when"] == "lower"
    assert report["kpi_card"]["period_labels"] == {"baseline": "7 sen–1 noy", "current": "2–29 noy"}


def test_verifier_per_field_fallback_and_rejects_external_id_and_headline_digits():
    evidence, candidate, hypotheses = _leak_evidence_and_hypotheses()
    cmp_id = _find_ev_id(
        evidence, "compare_kpi",
        lambda it: it["args"].get("window_a", "baseline") == "baseline" and it["result"].get("delta", 0) > 0,
    )
    xtab_id = _find_ev_id(evidence, "scrap_crosstab")

    draft = {
        "headline": "M202-də brak 3.77% artıb",  # digits -> must reject and fall back
        "what_happened": {
            "text": "M202-də brak 1.49%-dən 3.77%-ə qalxıb.",
            "claims": [cmp_id],
        },
        "possible_cause": {
            "text": "LT-40250 partiyasında brak 9.42%-dir.",
            "confidence": "partial",
            "claims": [xtab_id],
        },
        "business": "M202-də brak 99.99% artıb.",  # fabricated number -> ONLY business falls back
        "next_steps": [
            {
                "action": "LT-40250 partiyasını karantinə alın.",
                "owner": "Keyfiyyət",
                "why": "Brak payı 9.42% təşkil edir.",
                "claims": [xtab_id],
            },
            {
                "action": "88.8% azalma əldə edin.",  # fabricated -> ONLY this field falls back
                "owner": "İstehsalat",
                "why": "Yoxlama üçün.",
                "claims": ["E-fake-00000000"],  # external citation -> must fail
            },
        ],
    }

    report = build_report(
        draft, evidence=evidence, candidate=candidate, hypotheses=hypotheses,
        model="test", cost_usd=0.0, tool_calls=5,
    )
    # Valid fields stay intact.
    assert report["what_happened"]["text"] == "M202-də brak 1.49%-dən 3.77%-ə qalxıb."
    assert report["possible_cause"]["text"] == "LT-40250 partiyasında brak 9.42%-dir."
    assert report["next_steps"][0]["action"] == "LT-40250 partiyasını karantinə alın."
    # Failing fields fall back deterministically.
    assert report["headline"] == "M202-də brak artıb"
    assert report["business"] is None
    assert "88.8%" not in report["next_steps"][1]["action"]
    assert any("headline" in item for item in report["verification"]["failed"])
    assert any("business" in item for item in report["verification"]["failed"])
    assert any("outside this audit" in item for item in report["verification"]["failed"])


def test_what_happened_fallback_from_scan_candidate_when_no_compare_kpi():
    scan = run_tool("scan_anomalies", {})
    evidence = {scan["evidence_id"]: scan}
    candidate = {"entity_type": "line", "entity_id": "L1", "kpi": "units_per_run_hour", "delta": -2.45}
    report = build_report(
        {}, evidence=evidence, candidate=candidate, hypotheses={},
        model="test", cost_usd=0.0, tool_calls=1,
    )
    assert "L1" in report["what_happened"]["text"]
    assert "17.1" in report["what_happened"]["text"]
    assert report["kpi_card"]["label"] == "İş saatına məhsul"
    assert report["kpi_card"]["unit"] == "ədəd/saat"
    assert report["kpi_card"]["better_when"] == "higher"
    assert report["headline"] == "L1-də iş saatına məhsul azalıb"


def test_verifier_unsigned_negative_delta_and_az_dates():
    cmp_ev = run_tool("compare_kpi", {"entity_type": "machine", "entity_id": "M102", "kpi": "availability"})
    verifier = Verifier({cmp_ev["evidence_id"]: cmp_ev})
    text = verifier.text(
        "test",
        "2–29 noyabr dövründə M102-də əlçatanlıq 14.29 faiz bəndi azalıb.",
        [cmp_ev["evidence_id"]],
    )
    assert text is not None
    assert verifier.failed == []


def test_ceo_report_fields_mix_cooling_leak_packing():
    # 1) MIX: Kitagawa + WhatIf -> segments (SKUs), drivers (mix/rate), impact, supported
    cmp_mix = run_tool("compare_kpi", {"entity_type": "line", "entity_id": "L1", "kpi": "units_per_run_hour"})
    kita_mix = run_tool("kitagawa_decompose", {"line_id": "L1", "kpi": "units_per_run_hour"})
    whatif_mix = run_tool("whatif", {"scenario": "restore_mix", "line_id": "L1", "weight": 1.0})
    mix_ev = {item["evidence_id"]: item for item in (cmp_mix, kita_mix, whatif_mix)}
    mix_hyps = {
        "h1": {"id": "h1", "text": "L1 azalması çeşid dəyişikliyi ilə bağlıdır.", "status": "supported",
               "evidence_ids": [kita_mix["evidence_id"]]},
        "h2": {"id": "h2", "text": "Daxili sürət itkisi əsas səbəbdir.", "status": "ruled_out",
               "reason": "Daxili sürət effekti müsbətdir.", "evidence_ids": [kita_mix["evidence_id"]]},
    }
    mix_report = build_report(
        None, evidence=mix_ev,
        candidate={"entity_type": "line", "entity_id": "L1", "kpi": "units_per_run_hour", "delta": -2.45},
        hypotheses=mix_hyps, model="test", cost_usd=0.0, tool_calls=3,
    )
    assert mix_report["verdict_badge"]["level"] == "təsdiqləndi"
    assert len(mix_report["segments"]) == 3
    assert mix_report["segments_total"]["label"] == "Cəmi"
    assert len(mix_report["drivers"]) == 2
    assert mix_report["drivers"][0]["label"] == "Məhsul çeşidi (mix) təsiri"
    assert mix_report["drivers"][0]["direction"] == "adverse"
    assert len(mix_report["ruled_out"]) == 1
    assert mix_report["impact"] is not None
    assert mix_report["impact"]["evidence_id"] == whatif_mix["evidence_id"]
    assert "needed_data" not in mix_report

    # 2) LEAK without Kitagawa: scrap_crosstab -> top adverse lot vs Digər partiyalar
    cmp_leak = run_tool("compare_kpi", {"entity_type": "machine", "entity_id": "M202", "kpi": "scrap_rate"})
    xtab_leak = run_tool("scrap_crosstab", {"machine_id": "M202", "dims": ["material_lot_id", "shift"]})
    leak_ev = {item["evidence_id"]: item for item in (cmp_leak, xtab_leak)}
    leak_report = build_report(
        None, evidence=leak_ev,
        candidate={"entity_type": "machine", "entity_id": "M202", "kpi": "scrap_rate", "delta": 0.0228},
        hypotheses={}, model="test", cost_usd=0.0, tool_calls=2,
    )
    assert len(leak_report["segments"]) == 2
    assert leak_report["segments"][0]["label"] == "LT-40250"
    assert leak_report["segments"][1]["label"] == "Digər partiyalar"
    assert leak_report["segments_total"]["label"] == "Cəmi"
    assert leak_report["impact"] is None

    # 3) COOLING: downtime_breakdown + lmdi_oee -> drivers, no segments
    cmp_cool = run_tool("compare_kpi", {"entity_type": "machine", "entity_id": "M102", "kpi": "availability"})
    dt_cool = run_tool("downtime_breakdown", {"machine_id": "M102"})
    cool_ev = {item["evidence_id"]: item for item in (cmp_cool, dt_cool)}
    cool_report = build_report(
        None, evidence=cool_ev,
        candidate={"entity_type": "machine", "entity_id": "M102", "kpi": "availability", "delta": -0.1429},
        hypotheses={}, model="test", cost_usd=0.0, tool_calls=2,
    )
    assert "segments" not in cool_report
    assert "segments_total" not in cool_report
    assert cool_report["drivers"][0]["label"].startswith("DT-COOL")
    assert cool_report["drivers"][0]["direction"] == "adverse"

    # Also test LMDI OEE drivers
    lmdi_ev = run_tool("lmdi_oee", {"entity_type": "machine", "entity_id": "M102"})
    oee_report = build_report(
        None, evidence={lmdi_ev["evidence_id"]: lmdi_ev},
        candidate={"entity_type": "machine", "entity_id": "M102", "kpi": "oee", "delta": -0.10},
        hypotheses={}, model="test", cost_usd=0.0, tool_calls=1,
    )
    assert len(oee_report["drivers"]) == 3
    assert {d["label"] for d in oee_report["drivers"]} == {"Əlçatanlıq", "Performans", "Keyfiyyət"}

    # 4) PACKING: insufficient -> needed_data + müəyyən edilmədi
    cmp_pack = run_tool("compare_kpi", {"entity_type": "machine", "entity_id": "M302", "kpi": "performance"})
    corr_pack = run_tool("correlate_check", {"machine_id": "M302", "kpi": "performance"})
    pack_ev = {item["evidence_id"]: item for item in (cmp_pack, corr_pack)}
    pack_report = build_report(
        None, evidence=pack_ev,
        candidate={"entity_type": "machine", "entity_id": "M302", "kpi": "performance", "delta": -0.0408},
        hypotheses={}, model="test", cost_usd=0.0, tool_calls=2,
    )
    assert pack_report["possible_cause"]["confidence"] == "insufficient"
    assert pack_report["verdict_badge"]["level"] == "müəyyən edilmədi"
    assert 1 <= len(pack_report["needed_data"]) <= 3


def test_azerbaijani_observations_text_az_and_tool_error_debug_flag():
    # Direct observation checks across all tools
    daily = run_tool("daily_series", {"entity_type": "machine", "entity_id": "M202", "kpi": "scrap_rate"})
    obs_daily = _observation(daily, None)
    assert "günlük KPI müşahidəsi alındı" in obs_daily

    kita = run_tool("kitagawa_decompose", {"line_id": "L1", "kpi": "units_per_run_hour"})
    obs_kita = _observation(kita, None)
    assert "Məhsul çeşidi (mix) təsiri" in obs_kita
    assert "sürət təsiri" in obs_kita

    class _ErrorThenFinishClient(_OfflineClient):
        async def complete(self, audit_id, messages, tools, *, timeout, tool_choice="required"):
            turn = self._turns.get(audit_id, 0)
            if turn == 0:
                self._turns[audit_id] = 1
                # Trigger an intentional tool error (restore_mix without weight)
                return {
                    "role": "assistant", "content": None,
                    "tool_calls": [
                        self._call(1, "whatif", {"scenario": "restore_mix", "line_id": "L1"}),
                        self._call(2, "compare_kpi", {"entity_type": "line", "entity_id": "L1", "kpi": "units_per_run_hour"}),
                        self._call(3, "propose_hypothesis", {"id": "h1", "text": "L1 azalması çeşid dəyişikliyi ilə bağlıdır."}),
                        self._call(4, "propose_hypothesis", {"id": "h2", "text": "L1 azalması daxili sürət itkisi ilə bağlıdır."}),
                        self._call(5, "kitagawa_decompose", {"line_id": "L1", "kpi": "units_per_run_hour"}),
                    ],
                }
            return await super().complete(audit_id, messages, tools, timeout=timeout, tool_choice=tool_choice)

    queue: asyncio.Queue = asyncio.Queue()
    outcome = asyncio.run(run_audit("mix", queue, audit_id="test-az", client=_ErrorThenFinishClient()))
    events = []
    while not queue.empty():
        events.append(queue.get_nowait())

    phases = [e for e in events if e["kind"] == "phase"]
    assert all(e["label"] == PHASE_LABELS[e["phase"]] for e in phases)

    tool_errors = [e for e in events if e["kind"] == "observation" and e["text"].startswith("Tool error:")]
    assert len(tool_errors) == 1
    assert all(e.get("debug") is True for e in tool_errors)

    normal_obs = [e for e in events if e["kind"] == "observation" and not e.get("debug")]
    assert len(normal_obs) >= 3
    for ev in normal_obs:
        assert ev["text_az"] == ev["text"]
        assert any(ch in ev["text"] for ch in "əıöüşçğƏIÖÜŞÇĞ")
    assert outcome.completed


def test_replay_registers_saved_evidence_in_registry_after_restart(tmp_path: Path):
    cmp_ev = run_tool("compare_kpi", {"entity_type": "machine", "entity_id": "M202", "kpi": "scrap_rate"})
    legacy_id = "E-custom_legacy-1234abcd"
    legacy_ev = {
        "evidence_id": legacy_id,
        "tool": "compare_kpi",
        "args": {"entity_type": "machine", "entity_id": "M202", "kpi": "scrap_rate"},
        "source": {"files": ["production_runs.csv"], "rows": 10, "filters": {}},
        "result": {"kpi": "scrap_rate", "delta": 0.0228},
        "entities": [{"type": "machine", "id": "M202"}],
    }
    evidence = {cmp_ev["evidence_id"]: cmp_ev, legacy_id: legacy_ev}
    events = [
        {"t": 0, "kind": "observation", "text": "test", "text_az": "test", "evidenceId": cmp_ev["evidence_id"]},
        {"t": 1, "kind": "report", "report": {"replay": False}, "replay": False},
    ]
    save_run("leak", "audit-replay-1", events, evidence, directory=tmp_path)
    loaded = load_latest("leak", directory=tmp_path)
    assert loaded is not None

    # Simulate server restart by wiping in-memory REGISTRY.
    REGISTRY.clear()
    client = TestClient(app)
    assert client.get(f"/api/evidence/{cmp_ev['evidence_id']}").status_code == 404

    count = restore_evidence(loaded)
    assert count == 2
    assert client.get(f"/api/evidence/{cmp_ev['evidence_id']}").status_code == 200
    resp_legacy = client.get(f"/api/evidence/{legacy_id}")
    assert resp_legacy.status_code == 200
    assert resp_legacy.json()["evidence_id"] == legacy_id

    # Also verify replay_events restores automatically.
    REGISTRY.clear()
    async def drain():
        out = []
        async for ev in replay_events(loaded):
            out.append(ev)
        return out
    streamed = asyncio.run(drain())
    assert streamed[-1]["replay"] is True
    assert client.get(f"/api/evidence/{cmp_ev['evidence_id']}").status_code == 200


def test_ledger_allows_three_concurrent_slots_and_enforces_budget(tmp_path: Path):
    ledger = UsageLedger(directory=tmp_path)
    barrier = threading.Barrier(3, timeout=3.0)
    entered = threading.Event()
    release = threading.Event()
    errors: list[Exception] = []
    held_count = 0
    lock = threading.Lock()

    def worker():
        nonlocal held_count
        try:
            with ledger.request_slot(timeout=3.0):
                with lock:
                    held_count += 1
                barrier.wait()
                entered.set()
                release.wait(timeout=3.0)
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(3)]
    for t in threads:
        t.start()

    assert entered.wait(timeout=3.0), f"3 concurrent slots did not enter simultaneously: {errors}"
    assert held_count == 3

    # A 4th concurrent request must time out while all 3 slots are occupied.
    t0 = time.monotonic()
    with pytest.raises(OpenRouterError, match="Timed out waiting for an OpenRouter request slot"):
        with ledger.request_slot(timeout=0.12):
            pass
    assert time.monotonic() - t0 >= 0.08

    release.set()
    for t in threads:
        t.join(timeout=3.0)
    assert not errors

    # Atomic budget check still blocks once spend exceeds $2.50.
    ledger.record("a1", "test-model", {"id": "c1", "usage": {"cost": 2.60}})
    with pytest.raises(BudgetError):
        with ledger.request_slot(timeout=1.0):
            pass
