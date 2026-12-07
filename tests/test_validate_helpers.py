"""Hand-calculated fixtures for the round-1 validation helpers in evaluation/validate.py:
the F-distribution CDF (regularised incomplete beta) used by the smoothness variance-ratio test, and the
note-template exclusivity allowlist. Expected values are derived in the comments from closed forms or
published F tables, independently of the implementation.
"""

import importlib.util
import json
import math
import os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("validate", os.path.join(ROOT, "evaluation", "validate.py"))
validate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(validate)


# --- Regularised incomplete beta I_x(a, b) ----------------------------------------------------
def test_betainc_closed_forms():
    # I_z(1, 1) = z (uniform CDF): z = 0.37 -> 0.37.
    assert validate.betainc_reg(1, 1, 0.37) == pytest.approx(0.37, abs=1e-12)
    # I_z(2, 2) = 3z^2 - 2z^3: z = 0.25 -> 3/16 - 2/64 = 12/64 - 2/64 = 10/64 = 0.15625.
    assert validate.betainc_reg(2, 2, 0.25) == pytest.approx(0.15625, abs=1e-12)
    # I_z(1, b) = 1 - (1 - z)^b: z = 0.2, b = 3 -> 1 - 0.8^3 = 1 - 0.512 = 0.488.
    assert validate.betainc_reg(1, 3, 0.2) == pytest.approx(0.488, abs=1e-12)
    # I_z(a, 1) = z^a: z = 0.6, a = 3 -> 0.216.
    assert validate.betainc_reg(3, 1, 0.6) == pytest.approx(0.216, abs=1e-12)
    # Symmetric case I_{1/2}(a, a) = 1/2 for any a, e.g. a = 15 (exercises the continued fraction).
    assert validate.betainc_reg(15, 15, 0.5) == pytest.approx(0.5, abs=1e-12)


def test_betainc_reflection_and_bounds():
    # I_x(a, b) = 1 - I_{1-x}(b, a) (both branches of the continued fraction).
    a, b, x = 2.5, 7.0, 0.3
    assert validate.betainc_reg(a, b, x) == pytest.approx(1 - validate.betainc_reg(b, a, 1 - x), abs=1e-12)
    assert validate.betainc_reg(2, 3, 0.0) == 0.0
    assert validate.betainc_reg(2, 3, 1.0) == 1.0


# --- F distribution CDF -----------------------------------------------------------------------
def test_f_cdf_closed_forms():
    # F(d1 = 2, d2 = 2): z = 2x / (2x + 2) = x / (1 + x) and I_z(1, 1) = z, so CDF = x / (1 + x).
    # x = 3 -> 3/4.
    assert validate.f_cdf(3, 2, 2) == pytest.approx(0.75, abs=1e-12)
    # F(2, 4): CDF = I_z(1, 2) = 1 - (1 - z)^2 with 1 - z = 4 / (4 + 2x). x = 1 -> 1 - (4/6)^2 = 5/9.
    assert validate.f_cdf(1, 2, 4) == pytest.approx(5 / 9, abs=1e-12)
    # F(4, 2): CDF = I_z(2, 1) = z^2 with z = 4x / (4x + 2). x = 1 -> (4/6)^2 = 4/9.
    assert validate.f_cdf(1, 4, 2) == pytest.approx(4 / 9, abs=1e-12)
    # F(1, 1): CDF = I_z(1/2, 1/2) = (2/pi) arcsin(sqrt z), z = x / (1 + x).
    # x = 3 -> z = 3/4, arcsin(sqrt(3)/2) = pi/3 -> 2/3.
    assert validate.f_cdf(3, 1, 1) == pytest.approx(2 / 3, abs=1e-12)
    # F(d, d) is symmetric in log scale, so its median is 1: CDF(1) = 1/2 (d = 30, continued-fraction regime).
    assert validate.f_cdf(1, 30, 30) == pytest.approx(0.5, abs=1e-12)
    assert validate.f_cdf(0, 5, 5) == 0.0


def test_f_cdf_reciprocal_identity():
    # If X ~ F(d1, d2) then 1/X ~ F(d2, d1): P(X <= x) = 1 - P(1/X <= 1/x).
    x, d1, d2 = 2.3, 12, 27
    assert validate.f_cdf(x, d1, d2) == pytest.approx(1 - validate.f_cdf(1 / x, d2, d1), abs=1e-12)


def test_f_cdf_published_table_points():
    # Standard F tables (upper-tail critical values):
    # F_0.99(5, 10) = 5.636 -> CDF = 0.99; F_0.95(10, 20) = 2.348 -> CDF = 0.95.
    # Table values are rounded to 3-4 significant digits, so the tolerance is 5e-4.
    assert validate.f_cdf(5.636, 5, 10) == pytest.approx(0.99, abs=5e-4)
    assert validate.f_cdf(2.348, 10, 20) == pytest.approx(0.95, abs=5e-4)


# --- Variance-ratio test ----------------------------------------------------------------------
def test_variance_ratio_two_sided_and_too_smooth():
    # n = 3 per sample -> df (2, 2); CDF(F) = F / (1 + F).
    # var_a = 3, var_b = 1: F = 3, CDF = 0.75. Two-sided p = 2 min(0.75, 0.25) = 0.5; lower tail p = 0.75.
    F, p = validate.variance_ratio_test(3.0, 3, 1.0, 3, "two-sided")
    assert F == pytest.approx(3.0) and p == pytest.approx(0.5, abs=1e-12)
    assert validate.variance_ratio_test(3.0, 3, 1.0, 3, "less")[1] == pytest.approx(0.75, abs=1e-12)
    # var_a = 1, var_b = 9: F = 1/9, CDF = (1/9) / (10/9) = 0.1. Lower tail p = 0.1; two-sided p = 0.2.
    assert validate.variance_ratio_test(1.0, 3, 9.0, 3, "less")[1] == pytest.approx(0.1, abs=1e-12)
    assert validate.variance_ratio_test(1.0, 3, 9.0, 3, "two-sided")[1] == pytest.approx(0.2, abs=1e-12)
    # Too smooth: var_a = 1/199, var_b = 1: CDF = (1/199) / (200/199) = 1/200 = 0.005 < 0.01 -> flagged.
    _, p = validate.variance_ratio_test(1 / 199, 3, 1.0, 3, "less")
    assert p == pytest.approx(0.005, abs=1e-12) and p < 0.01
    # Much MORE dispersed in the one-sided (too-smooth) test is never flagged: var_a = 199, var_b = 1 ->
    # lower tail p = 199/200 = 0.995.
    assert validate.variance_ratio_test(199.0, 3, 1.0, 3, "less")[1] == pytest.approx(0.995, abs=1e-12)
    # ... but the two-sided test flags it: p = 2 * 0.005 = 0.01 boundary; var_a = 399 -> 2 * (1/400) = 0.005.
    assert validate.variance_ratio_test(399.0, 3, 1.0, 3, "two-sided")[1] == pytest.approx(0.005, abs=1e-12)


def test_variance_ratio_rejects_bad_input():
    with pytest.raises(ValueError):
        validate.variance_ratio_test(1.0, 1, 1.0, 5)
    with pytest.raises(ValueError):
        validate.variance_ratio_test(1.0, 5, 0.0, 5)
    with pytest.raises(ValueError):
        validate.variance_ratio_test(1.0, 5, 1.0, 5, "greater")


# --- Note-template exclusivity allowlist --------------------------------------------------------
ONE_OFF = "<ID> new insert grade + revised feeds/speeds live on all VB programs, <ID>/<ID> closed"


def test_template_of_maps_tooling_note_to_allowlisted_template():
    # "L1" and "WO-31376"/"WO-31378" are IDs -> <ID>; no other digits remain.
    raw = "L1 new insert grade + revised feeds/speeds live on all VB programs, WO-31376/WO-31378 closed"
    assert validate.template_of(raw) == ONE_OFF


def test_template_exclusivity_allowlist():
    tmpl = {
        ONE_OFF: {"in": 1, "out": 0},             # allowlisted one-off: not flagged
        "coolant flow low": {"in": 15, "out": 4},  # occurs on both sides: fine
        "gun clog": {"in": 0, "out": 17},          # background only: fine
        "chip conveyor jammed": {"in": 1, "out": 0},  # only inside, not allowlisted: flagged
        "WIP rack tidied": {"in": 2, "out": 0},       # only inside, not allowlisted: flagged
    }
    only_in, seen = validate.template_exclusivity(tmpl, {ONE_OFF})
    assert sorted(only_in) == [("WIP rack tidied", 2), ("chip conveyor jammed", 1)]
    assert seen == [ONE_OFF]
    # Without the allowlist the one-off note is flagged too.
    only_in, seen = validate.template_exclusivity(tmpl, set())
    assert (ONE_OFF, 1) in only_in and len(only_in) == 3 and seen == []
    # Exactly one template may be allowlisted.
    with pytest.raises(ValueError):
        validate.template_exclusivity(tmpl, {ONE_OFF, "WIP rack tidied"})


def test_rubric_allowlists_exactly_the_f1_tooling_note(tmp_path):
    assert validate.one_off_templates() == {ONE_OFF}
    # A rubric that allowlists two different templates is rejected.
    p = tmp_path / "rubric.json"
    p.write_text(json.dumps({"facts": [
        {"id": "F1", "intended_one_off_evidence": {"note_template": ONE_OFF}},
        {"id": "F2", "intended_one_off_evidence": {"note_template": "coolant flow low"}},
    ]}))
    with pytest.raises(ValueError):
        validate.one_off_templates(str(p))
