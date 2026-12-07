"""Hand-calculated fixtures for evaluation/oracle.py.

Every expected value below is worked out by hand in the comments, independently of the oracle code.
"""

import csv
import importlib.util
import math
import os
from fractions import Fraction

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("oracle", os.path.join(ROOT, "evaluation", "oracle.py"))
oracle = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(oracle)


def F(d):
    """Exact fraction from a serialised {'value','exact'} entry."""
    return Fraction(d["exact"])


def run(planned, run_min, ideal, produced, good, shift="S1", sku="X", machine="M1", ss=0):
    return {
        "planned_busy_min": Fraction(planned), "run_min": Fraction(run_min), "ideal": Fraction(ideal),
        "produced_units": produced, "good_units": good, "scrap_units": produced - good,
        "short_stop_count": ss, "shift": shift, "sku_id": sku, "machine_id": machine,
    }


# --- Ratio of sums ----------------------------------------------------------------------------
def test_ratio_of_sums_playbook():
    # Segment 1: 384 good / 480 planned; segment 2: 48 / 120.
    # Ratio of sums = (384 + 48) / (480 + 120) = 432 / 600 = 0.72 (72%).
    # The mean of ratios (0.80 + 0.40) / 2 = 0.60 would be wrong.
    # Encode as good-per-planned-minute: ideal 1, produced = good, run_min = planned.
    rs = [run(480, 480, 1, 384, 384), run(120, 120, 1, 48, 48)]
    k = oracle.kpis(oracle.aggregate(rs))
    assert k["oee"] == Fraction(72, 100)
    assert k["good_per_planned_hour"] == Fraction(432 * 60, 600)  # 43.2 per hour


def test_oee_identity_and_kpis():
    # Run 1: planned 450, run 400, ideal 2, produced 180, good 170.
    # Run 2: planned 450, run 300, ideal 10, produced 27, good 25.
    # Sums: planned 900, run 700, ideal*produced = 360 + 270 = 630, ideal*good = 340 + 250 = 590.
    # A = 700/900 = 7/9; P = 630/700 = 9/10; Q = 590/630 = 59/63; OEE = 590/900 = 59/90 = A*P*Q.
    # Scrap rate = 12/207; units per run hour = 207*60/700 = 621/35 = 17.742857...
    # Good per planned hour = 195*60/900 = 13.
    rs = [run(450, 400, 2, 180, 170), run(450, 300, 10, 27, 25)]
    k = oracle.kpis(oracle.aggregate(rs))
    assert k["availability"] == Fraction(7, 9)
    assert k["performance"] == Fraction(9, 10)
    assert k["quality_std"] == Fraction(59, 63)
    assert k["oee"] == Fraction(59, 90)
    assert k["availability"] * k["performance"] * k["quality_std"] == k["oee"]
    assert k["scrap_rate"] == Fraction(12, 207)
    assert k["units_per_run_hour"] == Fraction(621, 35)
    assert k["good_per_planned_hour"] == 13


# --- Kitagawa -------------------------------------------------------------------------------
def test_kitagawa_playbook_scrap_example():
    # SKU A: 8 scrap / 800 produced -> 3 / 600. SKU B: 20 / 200 -> 36 / 400.
    # Baseline: w = (0.8, 0.2), r = (1%, 10%), R0 = 28/1000 = 2.8%.
    # Current:  w = (0.6, 0.4), r = (0.5%, 9%), R1 = 39/1000 = 3.9%. Delta = +1.10 pp.
    # Rate effect = sum(w̄ Δr) = 0.7(-0.5) + 0.3(-1.0) = -0.65 pp.
    # Mix effect  = sum(r̄ Δw) = 0.75(-0.2) + 9.5(+0.2) = +1.75 pp. Residual 0.
    # Centred mix with R̄ = 3.35%: A: -0.2(0.75 - 3.35) = +0.52 pp; B: +0.2(9.5 - 3.35) = +1.23 pp.
    k = oracle.kitagawa({"A": (800, 8), "B": (200, 20)}, {"A": (600, 3), "B": (400, 36)})
    assert F(k["R0"]) == Fraction(28, 1000)
    assert F(k["R1"]) == Fraction(39, 1000)
    assert F(k["delta"]) == Fraction(11, 1000)
    assert F(k["rate_effect"]) == Fraction(-65, 10000)
    assert F(k["mix_effect"]) == Fraction(175, 10000)
    assert F(k["residual"]) == 0
    assert F(k["segments"]["A"]["mix_term_centred"]) == Fraction(52, 10000)
    assert F(k["segments"]["B"]["mix_term_centred"]) == Fraction(123, 10000)
    assert sum(F(s["mix_term_centred"]) for s in k["segments"].values()) == F(k["mix_effect"])


def test_kitagawa_units_per_run_hour_from_runs():
    # Segment P: 60 run-min, 60 units -> 60 u/h. Segment Q: 60 run-min, 6 units -> 6 u/h.
    # Baseline weights (by run time): P 120 min, Q 60 min -> w = (2/3, 1/3), R0 = (120 + 6)/3 h = 42 u/h.
    # Current: P 60 min (66 units -> 66 u/h), Q 120 min (12 units -> 6 u/h); w = (1/3, 2/3).
    # R1 = (66 + 12) units / 3 h = 26 u/h. Delta = -16.
    # Rate effect = w̄_P * 6 + w̄_Q * 0 = 0.5 * 6 = +3. Mix = r̄_P(-1/3) + r̄_Q(+1/3) = (63 - 6)(-1/3) = -19.
    # Check: 3 - 19 = -16.
    b = [run(120, 120, 1, 120, 120, sku="P"), run(60, 60, 10, 6, 6, sku="Q")]
    c = [run(60, 60, 1, 66, 66, sku="P"), run(120, 120, 10, 12, 12, sku="Q")]
    k = oracle.kitagawa_runs(b, c, lambda r: r["sku_id"], "units_per_run_hour")
    assert F(k["R0"]) == 42 and F(k["R1"]) == 26
    assert F(k["rate_effect"]) == 3
    assert F(k["mix_effect"]) == -19
    assert F(k["residual"]) == 0


def test_kitagawa_null_case():
    # Identical periods: every effect and every segment term is exactly zero.
    seg = {"A": (800, 8), "B": (200, 20)}
    k = oracle.kitagawa(seg, dict(seg))
    for key in ("delta", "rate_effect", "mix_effect", "residual"):
        assert F(k[key]) == 0
    for s in k["segments"].values():
        assert F(s["mix_term_centred"]) == 0 and F(s["rate_term"]) == 0


def test_kitagawa_segment_absent_in_one_period():
    # B absent in baseline: it takes its current rate, so its change is pure mix.
    # Baseline: A 100 units, 2 scrap -> R0 = 2%. Current: A 100/2, B 100/10 -> R1 = 12/200 = 6%.
    # Rate effect = 0 (A unchanged, B Δr = 0). Mix = r̄_A(-0.5) + r̄_B(+0.5) = (2% - 10%)(-0.5)... :
    # = 0.02(-0.5) + 0.10(0.5) = +0.04 = Delta. Residual 0.
    k = oracle.kitagawa({"A": (100, 2)}, {"A": (100, 2), "B": (100, 10)})
    assert F(k["rate_effect"]) == 0
    assert F(k["mix_effect"]) == Fraction(4, 100)
    assert F(k["residual"]) == 0


# --- LMDI-I ---------------------------------------------------------------------------------
def test_lmdi_playbook_example():
    # A .90 -> .78, P .85 -> .88, Q .95 -> .92. OEE0 = .72675, OEE1 = .631488, Delta = -.095262.
    # L = Delta / ln(OEE1/OEE0) = -.095262 / -.140501 = .678015.
    # A: L ln(.78/.90) = .678015 x -.143101 = -.097023 (-9.7023 pp)
    # P: L ln(.88/.85) = .678015 x  .034685 = +.023517 (+2.3517 pp)
    # Q: L ln(.92/.95) = .678015 x -.032088 = -.021756 (-2.1756 pp)
    f0 = {"availability": Fraction("0.90"), "performance": Fraction("0.85"), "quality_std": Fraction("0.95")}
    f1 = {"availability": Fraction("0.78"), "performance": Fraction("0.88"), "quality_std": Fraction("0.92")}
    for f in (f0, f1):
        f["oee"] = f["availability"] * f["performance"] * f["quality_std"]
    r = oracle.lmdi(f0, f1)
    e = r["effects_float"]
    assert round(e["availability"] * 100, 4) == -9.7023
    assert round(e["performance"] * 100, 4) == 2.3517
    assert round(e["quality_std"] * 100, 4) == -2.1756
    assert F(r["delta"]) == Fraction("-0.095262")
    assert abs(float(r["residual"]["value"])) < 1e-12


def test_lmdi_null_case():
    f = {"availability": Fraction(9, 10), "performance": Fraction(17, 20), "quality_std": Fraction(19, 20)}
    f["oee"] = f["availability"] * f["performance"] * f["quality_std"]
    r = oracle.lmdi(f, dict(f))
    assert all(v == 0 for v in r["effects_float"].values())
    assert F(r["delta"]) == 0


# --- Statistics and formatting --------------------------------------------------------------
def test_two_proportion_z():
    # 10/100 vs 5/100: pooled p = 15/200 = .075; se = sqrt(.075 x .925 x (1/100 + 1/100)) = .0372492.
    # z = (.10 - .05) / .0372492 = 1.342312.
    assert round(oracle.two_prop_z(10, 100, 5, 100), 5) == 1.34231
    assert oracle.two_prop_z(5, 100, 5, 100) == 0
    assert oracle.two_prop_z(0, 0, 1, 10) is None


def test_dec_exact_formatting():
    assert oracle.dec(Fraction(1, 3), 4) == "0.3333"
    assert oracle.dec(Fraction(2, 3), 4) == "0.6667"
    assert oracle.dec(Fraction(-1, 8), 2) == "-0.13"
    assert oracle.dec(Fraction(72, 100), 3) == "0.720"
    assert oracle.dec(Fraction(-1, 1000), 2) == "0.00"


def test_change_point():
    # 10 days at 0.88, then 10 days at 0.82: the second segment starts on day 11.
    ser = [(f"2026-10-{d:02d}", 0.88) for d in range(1, 11)] + [(f"2026-10-{d:02d}", 0.82) for d in range(11, 21)]
    assert oracle.change_point(ser, start="2026-01-01") == "2026-10-11"


# --- End-to-end smoke on a tiny folder ------------------------------------------------------
def _write(folder, name, header, rows):
    with open(os.path.join(folder, name + ".csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def test_compute_tiny_dataset(tmp_path):
    # One L1 machine, one baseline day and one current day, two SKUs. Baseline: STD 400 run-min /
    # 190 units (2 min ideal) + 10 changeover; current: HPX 380 run-min / 36 units (10 min) + 70 DT-COOL.
    # Expected: baseline A = 400/410... (planned per run), current A = 380/450.
    d = str(tmp_path)
    _write(d, "machines", ["machine_id", "line_id", "line_name", "machine_type", "upstream_machine_id"],
           [["M102", "L1", "machining", "cnc", ""]])
    _write(d, "products", ["sku_id", "line_id", "description", "product_family", "pressure_rating_bar"],
           [["VB-STD", "L1", "std", "valve", "16"], ["VB-HPX", "L1", "hpx", "valve", "250"]])
    _write(d, "routings", ["machine_id", "sku_id", "ideal_cycle_min"], [["M102", "VB-STD", "2.0"], ["M102", "VB-HPX", "10.0"]])
    _write(d, "operators", ["operator_id", "home_line_id", "home_shift", "start_year"], [["OP-101", "L1", "S1", "2019"]])
    _write(d, "calendar", ["date", "iso_week", "day_type"], [["2026-09-08", "37", "workday"], ["2026-11-12", "46", "workday"]])
    run_hdr = ["run_id", "date", "shift", "machine_id", "line_id", "sku_id", "order_id", "operator_id", "material_lot_id",
               "planned_busy_min", "run_min", "produced_units", "good_units", "scrap_units", "short_stop_count"]
    _write(d, "production_runs", run_hdr, [
        ["R1", "2026-09-08", "S1", "M102", "L1", "VB-STD", "O1", "OP-101", "LT1", "410", "400", "190", "186", "4", "2"],
        ["R2", "2026-09-08", "S1", "M102", "L1", "VB-HPX", "O2", "OP-101", "LT1", "40", "40", "4", "4", "0", "0"],
        ["R3", "2026-11-12", "S1", "M102", "L1", "VB-HPX", "O2", "OP-101", "LT1", "450", "380", "36", "34", "2", "1"],
    ])
    _write(d, "downtime_events", ["event_id", "incident_id", "run_id", "machine_id", "start_ts", "end_ts", "duration_min",
                                  "reason_code", "reason_group", "work_order_id", "note"], [
        ["E1", "I1", "R1", "M102", "2026-09-08T06:00", "2026-09-08T06:10", "10", "CO-SKU", "changeover", "", ""],
        ["E2", "I2", "R3", "M102", "2026-11-12T08:00", "2026-11-12T09:10", "70", "DT-COOL", "equipment", "WO1", ""],
    ])
    _write(d, "planned_stops", ["stop_id", "machine_id", "date", "shift", "stop_type", "duration_min"], [])
    _write(d, "quality_rejects", ["run_id", "defect_code", "reject_units"], [["R1", "DIM", "4"], ["R3", "DIM", "2"]])
    _write(d, "maintenance_work_orders", ["work_order_id", "machine_id", "wo_type", "subsystem", "created_ts", "closed_ts",
                                          "status", "description"], [["WO1", "M102", "CM", "coolant", "2026-11-12T09:00", "", "open", "x"]])
    _write(d, "production_orders", ["order_id", "customer_id", "customer_region", "sku_id", "order_date", "due_date", "ordered_units"],
           [["O1", "C1", "EU", "VB-STD", "2026-09-01", "2026-09-20", "200"], ["O2", "C1", "EU", "VB-HPX", "2026-09-01", "2026-11-20", "50"]])
    _write(d, "material_receipts", ["material_lot_id", "material_code", "supplier_id", "po_date", "promised_date", "received_date",
                                    "qty_received", "uom", "incoming_qc"], [["LT1", "BAR", "S1", "2026-08-01", "2026-08-20", "2026-08-20", "999", "pcs", "pass"]])
    _write(d, "shift_logbook", ["log_id", "date", "shift", "line_id", "machine_id", "author_role", "note_text"], [])
    res = oracle.compute(d)
    # Baseline M102: planned 450, run 440, A = 440/450 = 44/45; P = (380 + 40) / 440 = 21/22.
    m = res["kpis"]["baseline"]["machine"]["M102"]["kpis"]
    assert F(m["availability"]) == Fraction(44, 45)
    assert F(m["performance"]) == Fraction(21, 22)
    # Current M102: A = 380/450 = 38/45; P = 360/380 = 18/19; OEE = 340/450 = 34/45.
    c = res["kpis"]["current"]["machine"]["M102"]["kpis"]
    assert F(c["availability"]) == Fraction(38, 45)
    assert F(c["oee"]) == Fraction(34, 45)
    assert res["f2_dt_cool_m102"]["first_date"] == "2026-11-12"
    assert F(res["kitagawa"]["L1_units_per_run_hour_by_sku"]["residual"]) == 0
    assert res["onsets"]["F2_first_dt_cool_m102_current"] == "2026-11-12"
    # MTBF: the 70-min DT-COOL incident is the only breakdown (> 30 min, not a changeover).
    assert res["mtbf"]["current"]["M102"]["breakdowns"] == 1
    assert res["mtbf"]["baseline"]["M102"]["breakdowns"] == 0


# --- validate.py helpers ----------------------------------------------------------------------
_vspec = importlib.util.spec_from_file_location("validate", os.path.join(ROOT, "evaluation", "validate.py"))
validate = importlib.util.module_from_spec(_vspec)
_vspec.loader.exec_module(validate)


def _entry(**kw):
    e = {"units_per_run_hour_rel_change": None, "good_per_planned_hour_rel_change": None, "oee_delta_pp": None,
         "availability_delta_pp": None, "performance_delta_pp": None, "scrap_rate_delta_pp": None, "scrap_rate_z": None}
    for k, v in kw.items():
        e[k] = {"value": str(v), "exact": str(Fraction(str(v)))} if k != "scrap_rate_z" else str(v)
    return e


def test_a4_materiality_rule():
    # Null: nothing changed -> not material.
    assert validate.material(_entry(units_per_run_hour_rel_change=0, oee_delta_pp=0, scrap_rate_delta_pp=0, scrap_rate_z=0)) == []
    # -3% relative output rate is exactly at threshold -> material; -2.9% is not.
    assert validate.material(_entry(units_per_run_hour_rel_change="-0.03"))
    assert not validate.material(_entry(units_per_run_hour_rel_change="-0.029"))
    # Availability -1.5 pp -> material; -1.49 pp -> not.
    assert validate.material(_entry(availability_delta_pp="-1.5"))
    assert not validate.material(_entry(availability_delta_pp="-1.49"))
    # Scrap +0.30 pp needs |z| >= 2 too (A4): z = 1.84 -> not material; z = 2.1 -> material.
    assert not validate.material(_entry(scrap_rate_delta_pp="0.30", scrap_rate_z=1.84))
    assert validate.material(_entry(scrap_rate_delta_pp="0.30", scrap_rate_z=2.1))
    # Large z but only +0.2 pp -> not material.
    assert not validate.material(_entry(scrap_rate_delta_pp="0.20", scrap_rate_z=5))


def test_chi2_and_binomial_helpers():
    # Chi-square survival with 2 dof is exp(-x/2): x = 5.991465 -> p = 0.05.
    assert abs(validate.gammaincc(1.0, 5.991465 / 2) - 0.05) < 1e-6
    # Homogeneous table -> chi2 = 0, p = 1.
    chi, dof, p = validate.chi2_homogeneity({"a": (10, 100), "b": (20, 200)})
    assert chi == 0 and dof == 1 and abs(p - 1) < 1e-12
    # Binomial: P(X >= 2 | n = 2, p = 0.5) = 0.25; two-sided p for k = 5 of 10 at 0.5 is 1.
    assert abs(validate.binom_upper(2, 2, 0.5) - 0.25) < 1e-12
    assert abs(validate.binom_two_sided(5, 10, 0.5) - 1.0) < 1e-9
    # Poisson rate z: equal rates -> 0.
    assert validate.poisson_z(10, 100, 10, 100) == 0


def test_note_templates():
    # Dates, IDs and numbers are masked so that recurring phrasing collapses to one template.
    a = validate.template_of("Coolant topped up on M102, 12 L, WO-0031")
    b = validate.template_of("Coolant topped up on M101, 8 L, WO-0107")
    assert a == b == "Coolant topped up on <ID>, <N> L, <ID>"


# --- Reference design values verified using exact fractions -----------
REF = [  # machine, window, sku, planned, run, produced, scrap
    ("M101", "b", "STD", 26676, 24323, 10137, 165), ("M101", "b", "MED", 16470, 15017, 3160, 125),
    ("M101", "b", "HPX", 10854, 9897, 818, 69), ("M101", "c", "STD", 9516, 8642, 3729, 56),
    ("M101", "c", "MED", 6105, 5544, 1207, 45), ("M101", "c", "HPX", 10029, 9107, 779, 63),
    ("M102", "b", "STD", 27054, 24746, 10271, 164), ("M102", "b", "MED", 16092, 14719, 3090, 123),
    ("M102", "b", "HPX", 10854, 9929, 819, 68), ("M102", "c", "STD", 9362, 7296, 3136, 47),
    ("M102", "c", "MED", 6156, 4797, 1042, 38), ("M102", "c", "HPX", 10132, 7896, 674, 54),
]
IDEAL = {"STD": 2, "MED": 4, "HPX": 10}


def _ref_runs(window, machine=None):
    return [run(p, r, IDEAL[s], pr, pr - sc, sku=s, machine=m) for m, w, s, p, r, pr, sc in REF
            if w == window and (machine is None or m == machine)]


def test_reference_design_reproduced():
    # Published oracle values: L1 units/run-h 17.2126 -> 14.6486 (-14.896%); Kitagawa rate +0.5549,
    # mix -3.1190 (centred STD -1.2239, MED +0.1940, HPX -2.0890). Scrap 2.5234% -> 2.8674% (+0.3440 pp);
    # rate -0.1677, mix +0.5117 pp. OEE 73.302% -> 69.294%; LMDI A -5.646, P +2.315, Q -0.677 pp.
    # M102 OEE -9.404 pp; LMDI A -10.976, P +2.232, Q -0.661. M102 availability 77.930% current.
    b, c = _ref_runs("b"), _ref_runs("c")
    kb, kc = oracle.kpis(oracle.aggregate(b)), oracle.kpis(oracle.aggregate(c))
    assert round(float(kb["units_per_run_hour"]), 4) == 17.2126
    assert round(float(kc["units_per_run_hour"]), 4) == 14.6486
    assert round(float(kc["units_per_run_hour"] / kb["units_per_run_hour"] - 1) * 100, 3) == -14.896
    ku = oracle.kitagawa_runs(b, c, lambda r: r["sku_id"], "units_per_run_hour")
    assert round(float(F(ku["rate_effect"])), 4) == 0.5549
    assert round(float(F(ku["mix_effect"])), 4) == -3.1190
    cm = {k: round(float(F(v["mix_term_centred"])), 4) for k, v in ku["segments"].items()}
    assert cm == {"HPX": -2.0890, "MED": 0.1940, "STD": -1.2239}
    ks = oracle.kitagawa_runs(b, c, lambda r: r["sku_id"], "scrap_rate")
    assert round(float(F(ks["delta"])) * 100, 4) == 0.3440
    assert round(float(F(ks["rate_effect"])) * 100, 4) == -0.1677
    assert round(float(F(ks["mix_effect"])) * 100, 4) == 0.5117
    assert F(ku["residual"]) == 0 and F(ks["residual"]) == 0
    assert round(float(kb["oee"]) * 100, 3) == 73.302 and round(float(kc["oee"]) * 100, 3) == 69.294
    lm = oracle.lmdi(kb, kc)["effects_float"]
    assert [round(lm[k] * 100, 3) for k in ("availability", "performance", "quality_std")] == [-5.646, 2.315, -0.677]
    m2b, m2c = (oracle.kpis(oracle.aggregate(_ref_runs(w, "M102"))) for w in "bc")
    assert round(float(m2c["availability"]) * 100, 3) == 77.930
    assert round(float(m2c["oee"] - m2b["oee"]) * 100, 3) == -9.404
    lm2 = oracle.lmdi(m2b, m2c)["effects_float"]
    assert [round(lm2[k] * 100, 3) for k in ("availability", "performance", "quality_std")] == [-10.976, 2.232, -0.661]
