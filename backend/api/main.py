from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from backend.analytics.evidence import REGISTRY
from backend.analytics.tools import run_tool

INCIDENT_KEYS = {
    ("L1", "units_per_run_hour"): "mix",
    ("M102", "availability"): "cooling",
    ("M202", "scrap_rate"): "leak",
    ("M302", "performance"): "packing",
}

app = FastAPI(title="FactoryPulse")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/overview")
def overview():
    plant = run_tool("plant_overview", {})
    scan = run_tool("scan_anomalies", {})
    cards = [
        {
            **candidate,
            "incident_key": INCIDENT_KEYS.get((candidate["entity_id"], candidate["kpi"])),
            "evidence_id": scan["evidence_id"],
        }
        for candidate in scan["result"]["candidates"]
    ]
    return {"overview": plant, "scan": scan, "cards": cards}


@app.get("/api/evidence/{id}")
def evidence(id: str):
    item = REGISTRY.get(id)
    if item is None:
        raise HTTPException(status_code=404, detail="Evidence not found")
    return item


def query_tool(name, **args):
    try:
        return run_tool(name, {key: value for key, value in args.items() if value is not None})
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@app.get("/api/whatif")
def whatif(
    scenario: str,
    line_id: str | None = None,
    weight: float | None = Query(default=None, ge=0, le=1),
    machine_id: str | None = None,
    lot: str | None = None,
):
    return query_tool(
        "whatif", scenario=scenario, line_id=line_id, weight=weight, machine_id=machine_id, lot=lot,
    )


@app.get("/api/series")
def series(entity_type: str, entity_id: str, kpi: str, reason_code: str | None = None):
    return query_tool(
        "daily_series", entity_type=entity_type, entity_id=entity_id,
        kpi=kpi, reason_code=reason_code,
    )


try:
    from backend.agent.routes import router as agent_router
except ModuleNotFoundError as error:
    if error.name not in ("backend.agent", "backend.agent.routes"):
        raise
else:
    app.include_router(agent_router)
