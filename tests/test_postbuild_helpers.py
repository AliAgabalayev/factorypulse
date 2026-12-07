"""Hand-calculated fixtures for the post-build (round 2, V1-V11) helpers in evaluation/validate.py:
chi-square homogeneity p-values (V8), buffer WIP conservation (V6), seal-kit on-hand stock (V6), parsing of the
buffer statements in the data dictionary (V6) and the per-threshold false-alarm summary (V3).
Expected values are worked out by hand in the comments, independently of the implementation.
"""

import importlib.util
import math
import os
from fractions import Fraction

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("validate", os.path.join(ROOT, "evaluation", "validate.py"))
validate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(validate)


# --- V8: chi-square homogeneity -------------------------------------------------------------
def test_chi2_homogeneity_three_groups_hand_computed():
    # 10/100, 20/100, 30/100: pooled p = 60/300 = 0.2; expected 20 rejects and 80 passes per group.
    # chi2 = (10-20)^2/20 + (90-80)^2/80 + 0 + 0 + (30-20)^2/20 + (70-80)^2/80 = 5 + 1.25 + 5 + 1.25 = 12.5.
    # df = 2 and the chi-square(2) survival function is exp(-x/2): p = exp(-6.25) = 0.0019304541.
    chi, dof, p = validate.chi2_homogeneity({"S1": (10, 100), "S2": (20, 100), "S3": (30, 100)})
    assert chi == pytest.approx(12.5, abs=1e-12)
    assert dof == 2
    assert p == pytest.approx(0.0019304541, abs=1e-9)


def test_chi2_homogeneity_one_dof_hand_computed():
    # 5/10 vs 1/10: pooled p = 6/20 = 0.3; expected 3 rejects / 7 passes per group, deviations +-2.
    # chi2 = 2 x (4/3 + 4/7) = 2 x 40/21 = 80/21 = 3.8095238. With df = 1, p = P(|Z| > sqrt(chi2)) = erfc(sqrt(chi2/2)).
    chi, dof, p = validate.chi2_homogeneity({"a": (5, 10), "b": (1, 10)})
    assert chi == pytest.approx(80 / 21, abs=1e-12) and dof == 1
    assert p == pytest.approx(math.erfc(math.sqrt(40 / 21)), abs=1e-9)
    assert p == pytest.approx(0.0510, abs=2e-4)  # 2 x (1 - Phi(1.9518)) = 2 x 0.02548


def test_chi2_flags_too_uniform_hot_lot_split():
    # Synthetic validation fixture: 19/196, 25/255, 81/831. Pooled p = 125/1282 = 0.0975039.
    # Each term is d^2 / (n p q): S1 d = 19 - 19.1108 -> 0.01227/17.247 = 0.000712; S2 d = 25 - 24.8635 ->
    # 0.01863/22.44 = 0.000830; S3 d = 81 - 81.0257 -> 0.00066/73.13 = 0.000009. chi2 = 0.00155, p = exp(-0.00078) = 0.9992.
    chi, dof, p = validate.chi2_homogeneity({"S1": (19, 196), "S2": (25, 255), "S3": (81, 831)})
    assert chi == pytest.approx(0.00155, abs=1e-4)
    assert p == pytest.approx(0.9992, abs=1e-4)
    assert p > 0.99  # V8 flags this as suspiciously uniform


# --- V6: buffer WIP conservation ---------------------------------------------------------------
D1, D2 = "2026-09-07", "2026-09-08"


def test_wip_series_and_bounds():
    # Opening 2. Shift (D1,S1): +10 in, -8 out -> 4. (D1,S2): +5, -9 -> 0. (D2,S1): +0, -0 -> 0.
    inflow = {(D1, 0): 10, (D1, 1): 5}
    outflow = {(D1, 0): 8, (D1, 1): 9, (D2, 0): 0}
    ser = validate.wip_series(inflow, outflow, opening=2)
    assert ser == [((D1, 0), 4), ((D1, 1), 0), ((D2, 0), 0)]
    v = validate.wip_violations(ser, capacity=4)
    assert v["first_negative"] is None and v["first_over"] is None and v["min"] == 0 and v["max"] == 4
    # Capacity 3: the first shift end (WIP 4) is over capacity.
    assert validate.wip_violations(ser, capacity=3)["first_over"] == ((D1, 0), 4)
    # Without the opening WIP: 2 after (D1,S1), then 2 + 5 - 9 = -2 after (D1,S2): more tested than built.
    ser0 = validate.wip_series(inflow, outflow, opening=0)
    assert ser0[1] == ((D1, 1), -2)
    assert validate.wip_violations(ser0)["first_negative"] == ((D1, 1), -2)


# --- V6: seal-kit on-hand stock ------------------------------------------------------------------
REC = [
    {"lot": "A", "material": "SK", "received_date": "2026-11-01", "qty": 100},
    {"lot": "B", "material": "SK", "received_date": "2026-11-05", "qty": 50},
    {"lot": "X", "material": "FST", "received_date": "2026-11-01", "qty": 999},
]
USE = [(("2026-11-02", 0), "A", 60), (("2026-11-03", 0), "A", 40), (("2026-11-05", 1), "B", 10)]


def test_on_hand_at_shift_start():
    # Nov 2 S1 start: A received, nothing used yet -> 100; material FST is ignored.
    assert validate.on_hand_at_shift_start(REC, USE, ("2026-11-02", 0), "SK") == (100, {"A": 100})
    # Nov 2 S2: 60 used in S1 -> 40.
    assert validate.on_hand_at_shift_start(REC, USE, ("2026-11-02", 1), "SK")[0] == 40
    # Nov 4 S1: A fully used (60 + 40); B not yet received -> 0.
    assert validate.on_hand_at_shift_start(REC, USE, ("2026-11-04", 0), "SK") == (0, {"A": 0})
    # Nov 5 S1: B is received that day but not yet used in an earlier shift of Nov 5, so it does not count -> 0.
    assert validate.on_hand_at_shift_start(REC, USE, ("2026-11-05", 0), "SK")[0] == 0
    # Nov 5 S3: B was used in S2 of the same day, so it was on site: 50 - 10 = 40.
    assert validate.on_hand_at_shift_start(REC, USE, ("2026-11-05", 2), "SK") == (40, {"A": 0, "B": 40})
    # Nov 6 S1: B counts (received the day before): 40.
    assert validate.on_hand_at_shift_start(REC, USE, ("2026-11-06", 0), "SK")[0] == 40


# --- V6: dictionary buffer statements -------------------------------------------------------------
def test_parse_buffer_statements():
    text = """## 2. Material flow and buffers

- **L2.** Seal kits are fitted at M201. Assemblies wait in a WIP rack before hydro-test at M202; rack capacity 600
  assemblies. At the start of the period the rack holds 120 assemblies.
- **L3.** Coated parts cure on cure racks between M301 and M302. The cure rack decouples M301 and M302 across normal
  shift-to-shift rate variation; capacity 1,450 units. Opening WIP on 2026-09-07: 310 units.
- **L1.** Blanks.
"""
    st = validate.parse_buffer_statements(text)
    assert st["L3"]["capacity"] == 1450 and st["L3"]["opening"] == 310
    assert st["L2"]["capacity"] == 600 and st["L2"]["opening"] == 120
    # Absent statements -> None (validate.py then FAILs the L3 capacity check with a message).
    st = validate.parse_buffer_statements("- **L3.** The rack buffer holds several shifts of coating output.\n")
    assert st["L3"]["capacity"] is None and st["L3"]["opening"] is None
    # Other phrasings: "holds up to N units" and "N units of capacity".
    assert validate.parse_buffer_statements("- **L3.** The cure rack holds up to 900 units.\n")["L3"]["capacity"] == 900
    assert validate.parse_buffer_statements("- **L3.** Racks give 2,000 units of capacity.\n")["L3"]["capacity"] == 2000


# --- V3: thresholds and false-alarm summary -------------------------------------------------------
def _e(**kw):
    e = {"units_per_run_hour_rel_change": None, "good_per_planned_hour_rel_change": None, "oee_delta_pp": None,
         "availability_delta_pp": None, "performance_delta_pp": None, "scrap_rate_delta_pp": None, "scrap_rate_z": None}
    for k, v in kw.items():
        e[k] = str(v) if k == "scrap_rate_z" else {"value": str(v), "exact": str(Fraction(str(v)))}
    return e


def test_threshold_flags_match_material_rule():
    f = validate.threshold_flags(_e(good_per_planned_hour_rel_change="-0.031", availability_delta_pp="1.2",
                                    scrap_rate_delta_pp="0.30", scrap_rate_z=1.9))
    assert f == {"units_per_run_hour_rel": False, "good_per_planned_hour_rel": True, "oee_pp": False,
                 "availability_pp": False, "performance_pp": False, "scrap_pp_and_z": False}
    assert validate.threshold_flags(_e(scrap_rate_delta_pp="0.30", scrap_rate_z=-2.1))["scrap_pp_and_z"] is True


def test_false_alarm_summary_hand_counted():
    no = {th: False for th in validate.THRESHOLDS}
    gp = dict(no, good_per_planned_hour_rel=True)
    both = dict(no, good_per_planned_hour_rel=True, availability_pp=True)
    # 4 seeds x 2 tests = 8 tests. Seed 1: one gp flag. Seed 2: one test with gp + availability. Seeds 3, 4: clean.
    per = {"1": {"t1": gp, "t2": no}, "2": {"t1": no, "t2": both}, "3": {"t1": no, "t2": no}, "4": {"t1": no, "t2": no}}
    s = validate.false_alarm_summary(per)
    assert s["seeds"] == 4 and s["tests_total"] == 8 and s["tests_per_seed"] == 2
    g = s["per_threshold"]["good_per_planned_hour_rel"]
    assert (g["flagged_tests"], g["test_rate"], g["seeds_with_flag"], g["seed_rate"]) == (2, 0.25, 2, 0.5)
    a = s["per_threshold"]["availability_pp"]
    assert (a["flagged_tests"], a["seed_rate"]) == (1, 0.25)
    # Overall: 2 of 8 tests flagged on any threshold (the double flag counts once); 2 of 4 seeds.
    assert (s["overall"]["flagged_tests"], s["overall"]["test_rate"], s["overall"]["seed_rate"]) == (2, 0.25, 0.5)


# --- Smoothness multiplicity (Holm method) and the N2 quantile --------------------------
def test_holm_hand_computed():
    # m = 4, alpha = 0.05. Sorted p: a .01, b .02, c .03, d .5.
    # Steps: .01 < .05/4 = .0125 reject; .02 < .05/3 = .0167? no -> stop; c, d not rejected.
    # Adjusted: a 4 x .01 = .04; b max(.04, 3 x .02 = .06) = .06; c max(.06, 2 x .03) = .06; d max(.06, .5) = .5.
    h = validate.holm({"a": 0.01, "b": 0.02, "c": 0.03, "d": 0.5}, 0.05)
    assert [h[k][1] for k in "abcd"] == [True, False, False, False]
    assert [round(h[k][0], 10) for k in "abcd"] == [0.04, 0.06, 0.06, 0.5]
    # The round-2 smoothness family: 48 tests, smallest raw p = 0.00344 -> 48 x 0.00344 = 0.165 >= 0.01, not flagged.
    fam = {f"s{i}": 0.5 for i in range(46)}
    fam.update({"x": 0.00344, "y": 0.00694})
    h = validate.holm(fam, 0.01)
    assert h["x"] == (pytest.approx(0.16512), False) and not h["y"][1]


def test_empirical_quantile():
    # 20 values 0..19: q = 0.95 -> order statistic ceil(19) = 19th smallest = 18.
    assert validate.empirical_quantile(list(range(20)), 0.95) == 18
    assert validate.empirical_quantile([3], 0.95) == 3


# --- R3-1: null-calibrated thresholds -----------------------------------------------------------------
def _comps(l1_bvc, l1_h, l2_bvc, l2_h):
    mk = lambda a: _e(availability_delta_pp=a)
    return {"baseline_vs_current": {"line:L1": mk(l1_bvc), "line:L2": mk(l2_bvc)},
            "h1_vs_h2": {"line:L1": mk(l1_h), "line:L2": mk(l2_h)}}


def test_calibrate_thresholds_quantile_and_floor():
    # Pooled |delta availability| at line level over 2 seeds x 2 entities x 2 comparisons (n = 8):
    # sorted 0.1, 0.2, 0.4, 0.5, 1.0, 2.0, 2.5, 3.0.
    seeds = [_comps("0.5", "2.0", "-3.0", "1.0"), _comps("0.2", "-0.1", "0.4", "2.5")]
    t = validate.calibrate_thresholds(seeds, q=0.99)
    a = t["line"]["availability_pp"]
    # q99: order statistic ceil(0.99 x 8) = ceil(7.92) = 8th smallest = 3.0 > A4 1.5 -> threshold 3.0 (null binding).
    assert (a["n"], a["q"], a["threshold"], a["binding"]) == (8, 3.0, 3.0, "null_q")
    # q = 0.5: ceil(4) = 4th smallest = 0.5 < 1.5 -> the A4 floor binds: threshold 1.5.
    a = validate.calibrate_thresholds(seeds, q=0.5)["line"]["availability_pp"]
    assert (a["q"], a["threshold"], a["binding"]) == (0.5, 1.5, "A4")
    # KPIs with no values fall back to their A4 floor (3% relative, 0.25 pp scrap); levels without entities too.
    assert t["line"]["units_per_run_hour_rel"]["threshold"] == 0.03 and t["line"]["units_per_run_hour_rel"]["n"] == 0
    assert t["machine"]["scrap_pp"]["threshold"] == 0.25


def test_cal_flags_use_level_thresholds_and_keep_scrap_z():
    saved = dict(validate.CAL)
    try:
        validate.CAL.clear()
        validate.CAL.update({"machine": {"availability_pp": 3.0, "scrap_pp": 0.5, "oee_pp": 1.5, "performance_pp": 1.5,
                                         "units_per_run_hour_rel": 0.05, "good_per_planned_hour_rel": 0.05}})
        # 2.2 pp availability: material under fixed A4 (>= 1.5) but not under the calibrated 3.0.
        e = _e(availability_delta_pp="-2.2")
        assert validate.threshold_flags(e)["availability_pp"] is True
        assert validate.cal_flags(e, "machine")["availability_pp"] is False
        assert validate.cal_flags(_e(availability_delta_pp="-3.0"), "machine")["availability_pp"] is True
        # Scrap: 0.6 pp >= 0.5 but |z| = 1.9 < 2 -> not material; with z = 2.4 -> material.
        assert validate.cal_flags(_e(scrap_rate_delta_pp="0.6", scrap_rate_z=1.9), "machine")["scrap_pp_and_z"] is False
        assert validate.material_cal(_e(scrap_rate_delta_pp="0.6", scrap_rate_z=2.4), "machine") == ["scrap_pp_and_z"]
        # A level absent from CAL uses the A4 floor (1.5 pp).
        assert validate.cal_threshold("line", "availability_pp") == 1.5
    finally:
        validate.CAL.clear()
        validate.CAL.update(saved)
