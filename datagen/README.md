# datagen: Kaspia v1 synthetic dataset generator

Generates the synthetic Kaspia Precision Flow Systems plant dataset (fictional company, all values synthetic) and its
effects-off null twin. Standard library only. See the bundled dataset dictionary for operator, run and plant conventions.

## Regenerate both datasets

From the repository root:

```bash
uv run python datagen/generate.py                 # visible dataset + design targets (effects on)
uv run python datagen/generate.py --effects off   # null twin (seed + 1, same plant, no F1-F5)
```

| Run | Writes |
|---|---|
| effects on (default) | `data/synthetic/kaspia_v1/` (13 CSVs, `README_SYNTHETIC.md`, `DATA_DICTIONARY.md`) and `evaluation/kaspia_v1/design_targets.json` |
| `--effects off` | `evaluation/null_twin/kaspia_v1_null/` (same 15 files; no design targets) |

## CLI

| Flag | Default | Meaning |
|---|---|---|
| `--seed N` | `20261203` (on), `20261204` (off) | master seed; every random stream is derived from it by name. `--effects off --seed S` gives a reproducible, independent null for any S |
| `--effects on\|off` | `on` | `off` builds the null twin |
| `--out DIR` | repo path above | output folder for the CSVs and the two Markdown files |
| `--truth-out FILE` | `evaluation/kaspia_v1/design_targets.json` | design targets path (effects on only) |
| `--no-check` | off | skip the self-check |

Runs take a few seconds (null twin) to a few minutes (L1 attempt rejection). The `log:` lines printed at the end list rejected
internal attempts and any shop-floor note the template-coverage pass removed; they are informational. A summary line
reports the seed, M302 units lost to an empty cure rack (`starved`), M202 units lost to missing L2 buffer stock
(`short`) and the L3 rack minimum/maximum against its capacity.

## Determinism

The same seed and flags give byte-identical files. Every random stream is `random.Random("<seed>|<name>|...")`, which
does not depend on `PYTHONHASHSEED`, and all iteration over sets and dicts is ordered. To verify:

```bash
uv run python datagen/generate.py --out /tmp/a/on --truth-out /tmp/a/dt.json --no-check
uv run python datagen/generate.py --out /tmp/b/on --truth-out /tmp/b/dt.json --no-check
uv run python datagen/generate.py --effects off --out /tmp/a/off --no-check
uv run python datagen/generate.py --effects off --out /tmp/b/off --no-check
diff -r /tmp/a /tmp/b    # no output
```

## Self-check

`generate.py` runs `selfcheck.py` on its output unless `--no-check` is given and exits non-zero if any check fails.
It can also be run on its own:

```bash
uv run python datagen/selfcheck.py data/synthetic/kaspia_v1 --truth evaluation/kaspia_v1/design_targets.json
uv run python datagen/selfcheck.py evaluation/null_twin/kaspia_v1_null --null
```

It reads only the CSVs and the dictionary (plus the design targets for the visible dataset) and checks the spec
section 3 identities, foreign keys, L2 lot lineage and buffer conservation, L3 cure-rack conservation against the
capacity and opening stock stated in the dictionary, leakage scans, the A2 acceptance bands, the planted-fact shapes
(F1-F5, N1, N3), the generator acceptance bands:
L1 scrap step 0.42-0.49 pp with z >= 2.4, per-SKU speed gains 3.0-4.2%, good per planned hour <= -3% for every SKU,
the hot seal-kit lot at 9-10% overall and 7-12% on every shift with S3 carrying 60-65% of its use, FIFO kitting and a
continuous SK-118 stock-out, M202 relief operators, no excess of round integers, note/WO consistency and the
dictionary wording. On the null twin, N2/N3 are measured and reported as INFO, not asserted, because the twin is an
unconditioned forward simulation.

## How the generator meets its targets

- Hard L1 targets (per machine x SKU x window planned, run, produced and scrap totals) are drawn as jittered integers
  and allocated across runs; a candidate is accepted only if every A2 band, the A3/A4/A6 checks, the current run-time
  shares and the mix change-point date hold (exact fractions). Rejected candidates are retried with a new attempt key.
- The L1 baseline uses random streams keyed by a separate baseline attempt, so it is identical in every current-window
  attempt.
- Background downtime is conditioned per segment (baseline halves, current window before and after Nov 11); effects on
  only.
- The null twin (`--effects off`, G1) is an independent forward simulation on its own seed (default main seed + 1).
  It draws schedules, downtime, speeds and scrap from the base process with no acceptance bands, no segment
  conditioning and no rejection sampling. The only feedback it keeps is the planning mix rebalance, which is the same
  production-planning step the main dataset uses. Its KPI changes are therefore sampling noise around zero (e.g. L1 UPH
  +1.5% on the default twin seed); over 25 twin seeds, 3 show a few M302 units lost to an empty cure rack.
- F1 tooling step (R3-2): the L1 speed and scrap step starts at the tooling-note shift (2026-11-03 S3). Current-window
  L1 runs before that shift are plain forward draws outside the hard totals, and a candidate is accepted only if each
  SKU's pre-note speed is within 1.5% of baseline (and below half the post-note change) and each SKU's daily speed
  change point is on or after the note date. Before the main dataset's L1 current window is drawn, the L1 day effects
  are re-levelled (last baseline week, current days up to the note day, later days) to the earlier baseline level,
  as is done for M302. A baseline with no accepted current window within 300 attempts is replaced by the next
  baseline attempt.
- The null twin generates for every seed: a shift whose unconditioned stops leave no room for its runs' minimum
  production has its longest stops shortened (logged; 1 of 60 seeds swept, 1001-1040 and 2001-2020).
- No count is nudged to avoid round numbers (G11); integers come straight from the draws.
- L2 kitting: each product family has its own seal kit (SK-118 on AS-STD, SK-162 on AS-HPX). Kits are issued FIFO
  by lot; a run that spans a lot change is split. M202 runs consume the shift's own M201 output first, then the
  L2 rack FIFO by lot.
- L3: the cure racks start at 950 coated parts and hold at most 1,500. M302 output is capped at rack stock, computed
  in shift order, so rack stock never goes below zero.
- Within each L1 cell (machine x SKU x window) the hard total is split over runs by stochastic rounding of each run's
  expected output, so per-run dispersion matches an independent draw (the null twin) instead of being smoothed.
- Shop-floor notes: wordings rotate outside planted scopes, and inside a planted scope only templates that also occur
  outside are used (the one-off L1 tooling-change note is the single allowed exception). Work-order descriptions follow
  the same rule: an inside corrective order whose wording never occurs outside takes the other wording of its
  sub-fault, or an ordinary stop of the same sub-fault outside the scopes gets an order with that wording.

## Oracle and validation (independent of this folder)

- `evaluation/oracle.py` recomputes every KPI from the CSVs alone (standard library) and never imports `datagen/`.
- `evaluation/validate.py` runs integrity, design-target, planted-fact, null-twin and leakage checks and writes
  `evaluation/kaspia_v1/oracle_metrics.json`, `oracle_metrics_null.json`, `note_templates.txt` and `ground_truth.json`:

```bash
uv run python evaluation/validate.py
uv run pytest
```
