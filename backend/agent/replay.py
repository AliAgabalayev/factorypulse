"""Store completed audits and replay their event timeline."""

import asyncio
from datetime import UTC, datetime
import json
from pathlib import Path
import re

from backend.analytics.evidence import REGISTRY, register

from .llm import RUNS_DIR, write_json

DEMO_RUNS_DIR = RUNS_DIR.with_name(".demo-runs")
KEY_PATTERN = r"[A-Za-z0-9][A-Za-z0-9_:-]{0,119}"


def _validate_key(key: str) -> None:
    if not re.fullmatch(KEY_PATTERN, key):
        raise ValueError("Invalid audit candidate key.")


def save_run(
    key: str, audit_id: str, events: list[dict], evidence: dict[str, dict], *, directory: Path = RUNS_DIR,
) -> Path:
    _validate_key(key)
    if not events or events[-1].get("kind") != "report" or events[-1].get("replay"):
        raise ValueError("Only completed audit runs can be saved.")
    now = datetime.now(UTC)
    path = directory / f"{key}_{now.strftime('%Y%m%dT%H%M%S.%fZ')}.json"
    write_json(path, {
        "audit_id": audit_id,
        "incident_key": key,
        "timestamp": now.isoformat(),
        "events": events,
        "evidence": evidence,
    })
    return path


def load_latest(key: str, *, directory: Path = RUNS_DIR) -> dict | None:
    _validate_key(key)
    # Enforce the exact replay filename format and avoid matching longer candidate IDs.
    mask = re.compile(re.escape(key) + r"_\d{8}T\d{6}\.\d{6}Z\.json\Z")
    for path in sorted(directory.glob(f"{key}_*.json"), reverse=True):
        if mask.fullmatch(path.name):
            return json.loads(path.read_text(encoding="utf-8"))
    if directory == RUNS_DIR:
        return load_latest(key, directory=DEMO_RUNS_DIR)
    return None


def restore_evidence(run: dict) -> int:
    """Re-register saved audit evidence objects in backend.analytics.evidence.REGISTRY."""
    restored = 0
    for key, item in (run.get("evidence") or {}).items():
        if not isinstance(item, dict):
            continue
        source = item.get("source") if isinstance(item.get("source"), dict) else {}
        evidence_id = item.get("evidence_id") or key
        if "tool" in item and "result" in item:
            try:
                registered = register(
                    item["tool"],
                    item.get("args", {}),
                    source.get("files", []),
                    source.get("rows", 0),
                    source.get("filters", {}),
                    item["result"],
                    item.get("entities", []),
                )
                if registered["evidence_id"] != evidence_id:
                    REGISTRY.setdefault(evidence_id, {"evidence_id": evidence_id, **item})
                restored += 1
                continue
            except (KeyError, TypeError, ValueError):
                pass
        if isinstance(evidence_id, str) and evidence_id:
            REGISTRY.setdefault(evidence_id, {"evidence_id": evidence_id, **item})
            restored += 1
    return restored


async def replay_events(run: dict):
    """Yield the archived events at their original offsets from replay start."""
    restore_evidence(run)
    clock = asyncio.get_running_loop()
    start = clock.time()
    for event in run["events"]:
        wait = start + event["t"] / 1000 - clock.time()
        if wait > 0:
            await asyncio.sleep(wait)
        output = {**event, "replay": True, "replay_timestamp": run["timestamp"]}
        if event["kind"] == "report":
            output["report"] = {**event["report"], "replay": True}
        yield output
