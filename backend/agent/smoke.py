"""Run the live model probe (or offline fake-client smoke) and audit checks."""

import argparse
import asyncio
import json
import uuid

from .llm import OpenRouter, OpenRouterError
from .loop import INCIDENTS, run_audit
from .replay import DEMO_RUNS_DIR, save_run


class _OfflineLedger:
    def total(self, audit_id: str | None = None) -> float:
        return 0.0


class _OfflineClient:
    """Deterministic offline fake client that drives real analytics tools without API spend."""

    model = "offline-fake"

    def __init__(self):
        self.ledger = _OfflineLedger()
        self._turns: dict[str, int] = {}

    @staticmethod
    def _call(idx: int, name: str, args: dict) -> dict:
        return {
            "id": f"call_{idx}",
            "type": "function",
            "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)},
        }

    async def complete(self, audit_id: str, messages: list[dict], tools: list[dict], *, timeout: float,
                       tool_choice: str | dict = "required") -> dict:
        turn = self._turns.get(audit_id, 0)
        self._turns[audit_id] = turn + 1

        seed_text = messages[1]["content"]
        seed = json.loads(seed_text.split("Investigate this scanned candidate. ", 1)[1])
        entity_type, entity_id, kpi = seed["entity_type"], seed["entity_id"], seed["kpi"]

        tool_results: dict[str, dict] = {}
        for msg in messages:
            if msg.get("role") == "tool":
                try:
                    data = json.loads(msg["content"])
                    if isinstance(data, dict) and "evidence_id" in data:
                        tool_results[data["tool"]] = data
                except ValueError:
                    pass

        if turn == 0:
            calls = [
                self._call(1, "focus", {"entities": [{"type": entity_type, "id": entity_id}],
                                        "camera": entity_type, "reason": f"{entity_id} yoxlanılır."}),
                self._call(2, "compare_kpi", {"entity_type": entity_type, "entity_id": entity_id, "kpi": kpi}),
                self._call(3, "propose_hypothesis", {"id": "h1", "text": f"{entity_id} üzrə əsas əməliyyat amili dəyişib."}),
                self._call(4, "propose_hypothesis", {"id": "h2", "text": f"{entity_id} üzrə alternativ səbəb təsir edib."}),
            ]
            if entity_type == "line":
                calls.append(self._call(5, "kitagawa_decompose", {"line_id": entity_id, "kpi": kpi}))
                calls.append(self._call(6, "whatif", {"scenario": "restore_mix", "line_id": entity_id, "weight": 1.0}))
            else:
                calls.append(self._call(5, "correlate_check", {"machine_id": entity_id, "kpi": kpi}))
                if kpi == "availability":
                    calls.append(self._call(6, "downtime_breakdown", {"machine_id": entity_id}))
                    calls.append(self._call(7, "whatif", {"scenario": "restore_availability", "machine_id": entity_id}))
                elif kpi == "scrap_rate":
                    calls.append(self._call(6, "scrap_crosstab", {"machine_id": entity_id, "dims": ["material_lot_id", "shift"]}))
            return {"role": "assistant", "content": None, "tool_calls": calls}

        cmp_ev = tool_results.get("compare_kpi")
        cmp_id = cmp_ev["evidence_id"] if cmp_ev else seed["scan_evidence_id"]
        diag_ids = [ev["evidence_id"] for name, ev in tool_results.items() if name != "compare_kpi"]
        correlate_ev = tool_results.get("correlate_check")
        no_corr = bool(correlate_ev and not correlate_ev["result"].get("changed"))

        if turn == 1:
            if no_corr:
                calls = [
                    self._call(10, "update_hypothesis", {"id": "h1", "status": "ruled_out", "evidence_ids": diag_ids,
                                                         "reason": "Əlaqəli siqnallar baza həddini aşmayıb."}),
                    self._call(11, "update_hypothesis", {"id": "h2", "status": "abstain", "evidence_ids": diag_ids,
                                                         "reason": "Mövcud qeydlər səbəbi müəyyən etmir."}),
                ]
            else:
                calls = [
                    self._call(10, "update_hypothesis", {"id": "h1", "status": "supported", "evidence_ids": diag_ids,
                                                         "reason": "Diaqnostik sübutlar bu ehtimalı dəstəkləyir."}),
                    self._call(11, "update_hypothesis", {"id": "h2", "status": "ruled_out", "evidence_ids": diag_ids,
                                                         "reason": "Alternativ amil əsas dəyişikliyi izah etmir."}),
                ]
            return {"role": "assistant", "content": None, "tool_calls": calls}

        conf = "insufficient" if no_corr else ("supported" if "kitagawa_decompose" in tool_results else "partial")
        args = {
            "headline": f"{entity_id}-də göstərici dəyişib",
            "verdict_plain": "Səbəb mövcud qeydlərdə müəyyən edilmədi." if no_corr else "Əsas amil diaqnostik sübutlarla göstərildi.",
            "what_happened": {"text": f"{entity_id} üzrə göstərici baza dövrünə nisbətən dəyişib.", "claims": [cmp_id]},
            "possible_cause": {
                "text": "Yoxlanan əməliyyat siqnalları baza həddini aşmayıb." if no_corr else "Diaqnostik alətlər müşahidə olunan əsas amili göstərir.",
                "confidence": conf,
                "claims": diag_ids,
            },
            "next_steps": [{
                "action": f"{entity_id} üzrə yerində əlavə yoxlama aparın.",
                "owner": "Texniki xidmət" if kpi == "availability" else ("Keyfiyyət" if kpi == "scrap_rate" else "Planlama"),
                "why": "Müşahidə olunan dəyişikliyi təsdiqləmək üçün.",
                "claims": diag_ids or [cmp_id],
            }],
            "unknowns": ["Müşahidə əsaslı qiymətləndirmə əlavə sahə yoxlaması tələb edir."],
            "unknowns_claims": diag_ids or [cmp_id],
        }
        if no_corr:
            args["needed_data"] = ["Dəzgahın dövr vaxtı qeydləri", "Növbə üzrə yerində müşahidə"]
        return {"role": "assistant", "content": None, "tool_calls": [self._call(20, "finish", args)]}


async def probe(client: OpenRouter) -> None:
    name = "probe"
    tools = [{
        "type": "function",
        "function": {
            "name": name, "description": "Confirm that function calling returns a structured call.",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
    }]
    probe_id = f"probe-{uuid.uuid4().hex}"
    response = await client.complete(
        probe_id, [{"role": "user", "content": "Call the probe function."}],
        tools, timeout=15, tool_choice={"type": "function", "function": {"name": name}},
    )
    calls = response.get("tool_calls") or []
    if len(calls) != 1 or calls[0]["function"]["name"] != name:
        raise RuntimeError("OpenRouter did not return the requested function call.")
    print(json.dumps({"probe": client.model, "cost_usd": client.ledger.total(probe_id)}), flush=True)


async def main(probe_only: bool, incident_keys: list[str], *, offline: bool = False, save_demo: bool = False) -> int:
    if offline:
        client = _OfflineClient()
    else:
        client = OpenRouter()
        try:
            client.check_ready()
            await probe(client)
        except (OpenRouterError, RuntimeError) as exc:
            print(json.dumps({"error": str(exc), "ledger_total_usd": client.ledger.total()}), flush=True)
            return 1
        if probe_only:
            return 0

    okay = True
    for key in incident_keys or INCIDENTS:
        audit_id = uuid.uuid4().hex
        queue = asyncio.Queue()
        outcome = await run_audit(key, queue, audit_id=audit_id, client=client)
        events = []
        while not queue.empty():
            events.append(queue.get_nowait())
        path = None
        if outcome.completed and save_demo:
            path = save_run(key, audit_id, events, outcome.evidence, directory=DEMO_RUNS_DIR)
        elif outcome.completed and not offline:
            path = save_run(key, audit_id, events, outcome.evidence)
        report = outcome.report
        called = [event["tool"] for event in events if event["kind"] == "tool_call"]
        observed = [event["evidenceId"] for event in events if event["kind"] == "observation" and event.get("evidenceId")]
        changed = [
            [event["id"], event["status"]] for event in events
            if event["kind"] == "hypothesis" and event["status"] != "open"
        ]
        confidence = report["possible_cause"]["confidence"]
        passed = bool(
            outcome.completed and len(observed) > 1 and changed
            and not report["verification"]["failed"]
            and (key != "packing" or confidence == "insufficient")
        )
        okay &= passed
        print(json.dumps({
            "incident": key, "passed": passed, "tools": called, "hypothesis_changes": changed,
            "confidence": confidence, "headline": report.get("headline"),
            "cost_usd": report["cost_usd"], "error": outcome.error,
            "verification_failures": report["verification"]["failed"], "saved": path.name if path else None,
        }, ensure_ascii=False), flush=True)
    print(json.dumps({"ledger_total_usd": client.ledger.total(), "offline": offline}), flush=True)
    return 0 if okay else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe-only", action="store_true")
    parser.add_argument("--offline", action="store_true", help="Run with an offline fake client (no API calls).")
    parser.add_argument("--save-demo", action="store_true", help="Write replay files from the bundled mock client.")
    parser.add_argument("incidents", nargs="*", metavar="incident")
    options = parser.parse_args()
    if options.save_demo and not options.offline:
        parser.error("--save-demo requires --offline")
    for incident in options.incidents:
        if incident not in INCIDENTS:
            parser.error(f"unknown incident {incident}")
    raise SystemExit(asyncio.run(main(options.probe_only, options.incidents, offline=options.offline, save_demo=options.save_demo)))
