# FactoryPulse

**Why did the factory’s KPI get worse?**

On the fictional Kaspia production line, every product got faster, yet the line's throughput fell from **17.10 to 14.65 units per running hour** (−14.3%). Production shifted toward a slower product: its share of run time rose from 20.4% to 39.1%. Diagnosing this as slower machines would point a manager toward the wrong investigation.

FactoryPulse is an Industry 4.0 hackathon prototype. Its audit agent uses deterministic Python tools to compare periods, test explanations and attach evidence to a report. The interactive Three.js plant shows where the investigation is focused.

## Reproduce the result

Requires Python 3.12+, [uv](https://docs.astral.sh/uv/), and Node.js (22.12+ recommended). Run from the repository root:

```sh
uv sync --locked
uv run python - <<'PY'
from backend.analytics.tools import kitagawa_decompose
m = kitagawa_decompose("L1", "units_per_run_hour")["result"]
for key in ("R0", "R1", "rate_effect", "mix_effect", "delta"):
    print(f"{key}: {m[key]:.4f}")
PY
```

```text
R0: 17.1002
R1: 14.6487
rate_effect: 0.5316
mix_effect: -2.9831
delta: -2.4514
```

Rates improved within products (+0.53 units per hour), but the change in product mix more than offset that improvement (−2.98 units per hour). This is a Simpson reversal. The symmetric Kitagawa decomposition is an **arithmetic attribution**, not proof of what operational intervention caused a change. The figures above come from the bundled CSVs; any static frontend fallback is separate, illustrative data.

## Open the 3D audit demo

Generate replay files with the bundled mock client, then start the API:

```sh
uv run python -m backend.agent.smoke --offline --save-demo
uv run uvicorn backend.api.main:app --host 127.0.0.1 --port 8000
```

In a separate terminal:

```sh
cd web
npm ci
npm run dev -- --host 127.0.0.1
```

Open <http://127.0.0.1:5173>, choose the product-mix incident, and inspect the audit trail and supporting evidence. The four local replays use scripted model responses and real analytics on synthetic data. No API key or model request is needed. For an optional live audit, copy `.env.example` to `.env`, set your own OpenRouter key, restart the API and open the UI with `?mode=live`. Live mode sends audit context to the model provider and may incur charges; do not use confidential inputs.

## Try a KPI comparison on your data

1. Export UTF-8 CSVs matching the headers in [the data dictionary](data/synthetic/kaspia_v1/DATA_DICTIONARY.md). For throughput comparison, start with **production_runs.csv** (one row per machine/SKU run) and **routings.csv** (one row per machine/SKU pair with its ideal cycle in minutes). Keep consistent machine, line and product IDs across rows; use ISO dates; keep `run_min ≤ planned_busy_min` and `produced_units = good_units + scrap_units`.
2. Run the local comparison against your directory and the date ranges you want. Replace the sample entity and dates with yours:

```sh
uv run python -m scripts.compare_csv \
  --data /path/to/export --entity-type line --entity-id L1 \
  --baseline 2026-09-07 2026-11-01 --current 2026-11-02 2026-11-29
```

The result includes each period’s value, comparison windows, source files and rows used. This command does not call an LLM. It is not a general ERP importer. Full audit scenarios, site-specific checks and the 3D layout are built around Kaspia’s schema, dates and preset equipment. Using a new site in the full app requires mapping those entities, extending the supporting CSV tables, adapting the date configuration and regenerating topology with `npm run data`. Never commit private plant data to a public fork.

## What the code checks

- [Analytics](backend/analytics/tools.py) computes metrics, comparisons and the decomposition from CSV rows rather than from model prose.
- [Report verifier](backend/agent/verifier.py) checks evidence references and numeric claims. [Regression tests](tests/backend/test_agent_fixes.py) include an unsupported claim the verifier rejects.
- [Independent oracle](evaluation/oracle.py) recomputes expected results from the CSVs. The [dataset generator](datagen/README.md) documents the effects-off dataset used to check false alarms.

```sh
uv run pytest
uv run python -m backend.agent.smoke --offline
uv run python evaluation/oracle.py --out /tmp/factorypulse-oracle.json
(cd web && npm run build)
```

The plant, companies, personnel and measurements in the bundled dataset are fictional. This project demonstrates an audit workflow; it is not real-factory validation or a measured ROI result. Third-party dependencies and bundled fonts remain covered by their respective licenses.
