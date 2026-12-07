#!/usr/bin/env python3
"""Reproducible generator for the Kaspia v1 synthetic industrial KPI dataset.

Standard library only. The same seed always gives byte-identical files.

    python datagen/generate.py                      # visible dataset + design targets
    python datagen/generate.py --effects off        # null twin (same plant, no F1-F5)

See datagen/README.md and the synthetic dataset dictionary for design details.
This file is the only place where planted-fact logic lives; nothing here is copied into the dataset folder.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import random
import re
import sys
from datetime import date, datetime, timedelta
from fractions import Fraction
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEFAULT_SEED = 20261203

# --------------------------------------------------------------------------------------------------
# Calendar and windows
# --------------------------------------------------------------------------------------------------
D_FIRST = date(2026, 9, 7)
D_LAST = date(2026, 11, 29)
HOLIDAYS = (date(2026, 11, 9), date(2026, 11, 10))
H1_END = date(2026, 10, 4)
BASE_END = date(2026, 11, 1)
CUR_START = date(2026, 11, 2)
EXTRACT_TS = datetime(2026, 11, 29, 23, 59)

SHIFTS = ("S1", "S2", "S3")
SHIFT_START_MIN = {"S1": 6 * 60, "S2": 14 * 60, "S3": 22 * 60}
PLANNED = 450

# Onsets (effects on)
MIX_ONSET = date(2026, 11, 3)
TOOL_ONSET = date(2026, 11, 3)  # new tooling live from the S3 shift of this date (the tooling-note shift)
TOOL_ONSET_SHIFT = "S3"
L1_PRE_TOOL_TOL = 0.015  # pre-tooling current-window per-SKU speed within +-1.5% of baseline (a few runs only)
L1_BASE_PATIENCE = 300  # current-window attempts on one baseline before the next baseline attempt
F2_FIRST = date(2026, 11, 12)
F2_PRECURSOR = (date(2026, 11, 4), date(2026, 11, 5), date(2026, 11, 6), date(2026, 11, 11))
F2_WO_TS = datetime(2026, 11, 19, 8, 47)
F5_ONSET = date(2026, 11, 11)
MIX_CP_RANGE = (date(2026, 11, 3), date(2026, 11, 6))
# F3: SK-118 stock-out on M201 and the release of the expedited lot; AS-STD catch-up to the end of this shift
F3_STOCKOUT = (date(2026, 11, 13), "S2")
F3_RELEASE = (date(2026, 11, 17), "S2")
CATCHUP_END = (date(2026, 11, 25), "S3")


def all_dates():
    d = D_FIRST
    while d <= D_LAST:
        yield d
        d += timedelta(days=1)


WORKDAYS = [d for d in all_dates() if d.weekday() < 5 and d not in HOLIDAYS]
SLOTS = [(d, s) for d in WORKDAYS for s in SHIFTS]
SLOT_INDEX = {k: i for i, k in enumerate(SLOTS)}


def tool_on(d, s):
    """True from the tooling-note shift on (F1 speed and scrap step)."""
    return (d, SHIFTS.index(s)) >= (TOOL_ONSET, SHIFTS.index(TOOL_ONSET_SHIFT))


def seg_of(d):
    return "H1" if d <= H1_END else ("H2" if d <= BASE_END else "C")


WINDOW_KEYS = {"baseline": ("H1", "H2", "baseline"), "current": ("C", "current")}


def bg_seg(d):
    """Background-conditioning segment: baseline halves, then the current window split at the M302 onset date."""
    return seg_of(d) if d <= BASE_END else ("C1" if d < F5_ONSET else "C2")


def win_of(d):
    return "baseline" if d <= BASE_END else "current"


def shift_start(d, s):
    return datetime(d.year, d.month, d.day) + timedelta(minutes=SHIFT_START_MIN[s])


def is_weekday(d):
    return d.weekday() < 5 and d not in HOLIDAYS


def step_workdays(d, k):
    """Move k weekdays (k may be negative), skipping weekends and the plant holidays."""
    step = 1 if k >= 0 else -1
    n = abs(k)
    while n:
        d += timedelta(days=step)
        if is_weekday(d):
            n -= 1
    return d


def ts(dt_):
    return dt_.strftime("%Y-%m-%dT%H:%M")


def skey(ds):
    """Sort key of a (date, shift) pair."""
    return ds[0], ("S1", "S2", "S3").index(ds[1])


# --------------------------------------------------------------------------------------------------
# Master data
# --------------------------------------------------------------------------------------------------
LINES = {"L1": "machining", "L2": "assembly and test", "L3": "finishing"}
MACHINES = [
    ("M101", "L1", "cnc_centre", ""),
    ("M102", "L1", "cnc_centre", ""),
    ("M201", "L2", "assembly_cell", ""),
    ("M202", "L2", "hydro_test_rig", "M201"),
    ("M301", "L3", "powder_coat_line", ""),
    ("M302", "L3", "pack_station", "M301"),
]
MIDS = [m[0] for m in MACHINES]
MTYPE = {m: t for m, _, t, _ in MACHINES}
MLINE = {m: l for m, l, _, _ in MACHINES}

PRODUCTS = [
    ("VB-STD", "L1", "valve body DN50, cast brass, machined", "valve_body", 16),
    ("VB-MED", "L1", "flanged valve body DN80, carbon steel, machined", "valve_body", 40),
    ("VB-HPX", "L1", "high-pressure valve body DN50, alloy forging, machined", "valve_body", 250),
    ("AS-STD", "L2", "ball valve assembly DN50, pressure tested", "valve_assembly", 16),
    ("AS-HPX", "L2", "high-pressure ball valve assembly DN50, pressure tested", "valve_assembly", 160),
    ("PK-STD", "L3", "powder-coated valve, standard packing", "finished_valve", 16),
    ("PK-EXP", "L3", "powder-coated valve, export packing", "finished_valve", 40),
]
LINE_SKUS = {"L1": ["VB-STD", "VB-MED", "VB-HPX"], "L2": ["AS-STD", "AS-HPX"], "L3": ["PK-STD", "PK-EXP"]}

IDEAL = {
    ("M101", "VB-STD"): 2.0, ("M101", "VB-MED"): 4.0, ("M101", "VB-HPX"): 10.0,
    ("M102", "VB-STD"): 2.0, ("M102", "VB-MED"): 4.0, ("M102", "VB-HPX"): 10.0,
    ("M201", "AS-STD"): 3.0, ("M201", "AS-HPX"): 6.0,
    ("M202", "AS-STD"): 3.2, ("M202", "AS-HPX"): 6.4,
    ("M301", "PK-STD"): 1.6, ("M301", "PK-EXP"): 1.9,
    ("M302", "PK-STD"): 1.61, ("M302", "PK-EXP"): 1.92,
}
BASE_PERF = {
    ("M101", "VB-STD"): 0.834, ("M101", "VB-MED"): 0.842, ("M101", "VB-HPX"): 0.827,
    ("M102", "VB-STD"): 0.831, ("M102", "VB-MED"): 0.839, ("M102", "VB-HPX"): 0.829,
    ("M201", "AS-STD"): 0.862, ("M201", "AS-HPX"): 0.855,
    ("M202", "AS-STD"): 0.871, ("M202", "AS-HPX"): 0.866,
    ("M301", "PK-STD"): 0.872, ("M301", "PK-EXP"): 0.866,
    ("M302", "PK-STD"): 0.881, ("M302", "PK-EXP"): 0.878,
}
BASE_SCRAP = {
    ("M101", "VB-STD"): 0.0151, ("M101", "VB-MED"): 0.0396, ("M101", "VB-HPX"): 0.0938,
    ("M102", "VB-STD"): 0.0148, ("M102", "VB-MED"): 0.0398, ("M102", "VB-HPX"): 0.0929,
    ("M201", "AS-STD"): 0.0068, ("M201", "AS-HPX"): 0.0105,
    ("M202", "AS-STD"): 0.0158, ("M202", "AS-HPX"): 0.0204,
    ("M301", "PK-STD"): 0.0098, ("M301", "PK-EXP"): 0.0127,
    ("M302", "PK-STD"): 0.0052, ("M302", "PK-EXP"): 0.0061,
}
# F1 parameters
L1_SHARES_BASE = {"VB-STD": 0.50, "VB-MED": 0.30, "VB-HPX": 0.20}
L1_SHARES_CUR = {"VB-STD": 0.353, "VB-MED": 0.244, "VB-HPX": 0.403}
# the high-volume SKU runs longer campaigns, so its blocks are longer than the others
L1_BLOCK_SCALE = {"VB-STD": 1.25}
# acceptance bands for the realised current-window L1 run-time shares (spec F1 as amended)
L1_SHARE_BANDS_CUR = {"VB-STD": (0.36, 0.38), "VB-MED": (0.23, 0.25), "VB-HPX": (0.39, 0.40)}
# per-SKU tooling speed factors (G10: realised line-level gains spread over about 3.0-4.2%)
TOOL_SPEED = {"VB-STD": 1.0418, "VB-MED": 1.0386, "VB-HPX": 1.0398}
TOOL_SCRAP = {"VB-STD": 0.925, "VB-MED": 0.935, "VB-HPX": 0.972}
# G2: L1 line scrap rise accepted in this band, with a two-proportion z of at least L1_SCRAP_MIN_Z
L1_SCRAP_BAND = (0.0042, 0.0049)
L1_SCRAP_MIN_Z = 2.4
# G3: good output per planned hour falls by at least this much for every L1 SKU (line level)
L1_GOOD_PER_PLANNED_MAX = -0.03
# G10: realised per-SKU speed gains at line level
L1_SPEED_BAND = (0.030, 0.042)
# F2
F2_AVAIL_RANGE = (0.7635, 0.7725)
# F4 hot-lot hydro-test reject rate: one common rate for the lot (G6); rejects are drawn across runs from it
F4_RATE_RANGE = (0.093, 0.098)
F4_SHIFT_BAND = (0.07, 0.12)
# hot-lot share of tested units on S3 (G5) and the day-shift allotment of the hot lot that gives it
F4_S3_SHARE_BAND = (0.60, 0.65)
F4_S3_SHARE_TARGET = 0.625
# F5 M302 performance factor from onset (about -6 pp on ~0.88)
F5_FACTOR = 0.9318

L2_SHARES = {"AS-STD": 0.72, "AS-HPX": 0.28}
L3_SHARES = {"PK-STD": 0.64, "PK-EXP": 0.36}

SHIFT_PERF = {"S1": 1.0, "S2": 1.0, "S3": 0.985}
SS_RATE = {"M101": 5.0, "M102": 5.2, "M201": 7.0, "M202": 4.0, "M301": 3.0, "M302": 8.0}
BG_MULT = {"M101": 1.0, "M102": 1.10, "M201": 1.05, "M202": 0.95, "M301": 1.1, "M302": 0.8}
# G4: M302 waits for cured parts from the cure racks (routine, every window): incidents per shift
M302_WAIT_RATE = 0.85
# L3 cure racks between M301 and M302: parts on the racks at the start of the period, and rack capacity
L3_RACK_OPEN = 950
L3_RACK_CAP = 1500
# background (non-changeover) downtime level, minutes per machine-shift, where it is set rather than drawn
BG_LEVEL = {"M102": 25.6}
CO_PARAMS = {"L1": (45.0, 0.28, 25, 75), "L2": (24.0, 0.30, 12, 45), "L3": (30.0, 0.28, 15, 55)}
MIN_RUN = {"L1": 120, "L2": 100, "L3": 100}
MIN_PROD = 15

PM_PLAN = {
    "M101": [(date(2026, 9, 22), 143), (date(2026, 10, 20), 161), (date(2026, 11, 17), 152)],
    "M102": [(date(2026, 9, 23), 137), (date(2026, 10, 21), 158), (date(2026, 11, 18), 146)],
    "M201": [(date(2026, 9, 16), 126), (date(2026, 10, 14), 133), (date(2026, 11, 11), 121)],
    "M202": [(date(2026, 9, 9), 118), (date(2026, 10, 7), 124), (date(2026, 11, 4), 112)],
    "M301": [(date(2026, 9, 29), 187), (date(2026, 10, 27), 176), (date(2026, 11, 24), 193)],
    "M302": [(date(2026, 9, 30), 104), (date(2026, 10, 28), 97), (date(2026, 11, 25), 109)],
}
PM_MAP = {(m, d, "S1"): mins for m, lst in PM_PLAN.items() for d, mins in lst}

CAL_PLAN = [  # (machine, date, shift, minutes, text)
    ("M202", date(2026, 9, 10), "S1", 31, "test pressure transducer calibration, result pass"),
    ("M202", date(2026, 10, 13), "S1", 27, "test pressure transducer calibration, result pass"),
    ("M202", date(2026, 11, 12), "S1", 34, "test pressure transducer calibration, result pass"),
    ("M101", date(2026, 10, 27), "S2", 23, "spindle probe calibration, result pass"),
    ("M102", date(2026, 10, 28), "S2", 26, "spindle probe calibration, result pass"),
    ("M301", date(2026, 9, 24), "S1", 38, "oven thermocouple calibration, result pass"),
    ("M301", date(2026, 11, 19), "S1", 36, "oven thermocouple calibration, result pass"),
    ("M201", date(2026, 10, 8), "S1", 29, "torque tool calibration, result pass"),
]

EQUIP_CODES = {
    "cnc_centre": [("DT-TOOL", 30), ("DT-CHIP", 22), ("DT-SPDL", 12), ("DT-PROG", 18), ("DT-COOL", 8), ("DT-SENS", 10)],
    "assembly_cell": [("DT-PRES", 28), ("DT-PNEU", 24), ("DT-SENS", 22), ("DT-JAM", 26)],
    "hydro_test_rig": [("DT-PUMP", 22), ("DT-FIXT", 30), ("DT-SENS", 26), ("DT-HYD", 22)],
    "powder_coat_line": [("DT-CONV", 30), ("DT-GUN", 30), ("DT-FILT", 16), ("DT-OVEN", 14), ("DT-SENS", 10)],
    "pack_station": [("DT-JAM", 34), ("DT-PRNT", 28), ("DT-SENS", 22), ("DT-CONV", 16)],
}
REASON_GROUP = {"QC-HOLD": "quality", "MAT-WAIT": "material", "ORG-WAIT": "organisational", "CO-SKU": "changeover"}
SUBSYSTEM = {
    "DT-TOOL": "tooling", "DT-CHIP": "chip_conveyor", "DT-SPDL": "spindle", "DT-PROG": "control",
    "DT-COOL": "coolant", "DT-SENS": "sensors", "DT-PRES": "press", "DT-PNEU": "pneumatics",
    "DT-JAM": "transfer", "DT-PUMP": "test_pump", "DT-FIXT": "fixture", "DT-HYD": "hydraulics",
    "DT-CONV": "conveyor", "DT-GUN": "spray_system", "DT-FILT": "booth_filter", "DT-OVEN": "oven",
    "DT-PRNT": "printer",
}
# Corrective maintenance texts per subsystem: (work-order description, matching short operator remark).
# An incident's event note, logbook entry and work order all describe the same sub-fault.
CM_TEXT = {
    "tooling": [("tool breakage on op20, holder replaced", "tool breakage op20"),
                ("tool magazine indexing alarm, pocket reset and checked", "tool magazine alarm")],
    "chip_conveyor": [("chip conveyor jammed, belt cleared and tensioned", "chips jammed conveyor"),
                      ("swarf auger stalled, cleared", "swarf auger stalled")],
    "spindle": [("spindle overload alarm, drawbar and bearings checked", "spindle load alarm"),
                ("spindle temperature alarm, chiller checked", "spindle temp alarm")],
    "control": [("axis drive alarm, parameters restored", "axis drive alarm"),
                ("control froze, rebooted and backed up", "control froze, rebooted")],
    "coolant": [("coolant pressure low alarm, pump and filter checked", "coolant low press"),
                ("coolant flow low, strainer cleaned", "coolant flow low")],
    "sensors": [("proximity sensor misaligned, replaced and adjusted", "prox sensor misaligned"),
                ("door switch intermittent, replaced", "door switch intermittent")],
    "press": [("press cylinder slow, valve block cleaned", "press slow"),
              ("press stroke alarm, limit switch replaced", "press stroke alarm")],
    "pneumatics": [("air leak on clamp manifold, fittings replaced", "clamp air leak"),
                   ("regulator drifting, replaced", "air regulator drifting")],
    "transfer": [("transfer jam at infeed, guide rail adjusted", "infeed jam"),
                 ("pusher misfeed, end stop reset", "pusher misfeed")],
    "test_pump": [("test pump pressure ramp slow, relief valve reseated", "test pump slow ramp"),
                  ("pump motor trip, contactor replaced", "pump motor trip")],
    "fixture": [("test fixture clamp worn, pads replaced", "fixture clamp worn"),
                ("fixture locator loose, retightened", "fixture locator loose")],
    "hydraulics": [("hydraulic hose weeping, hose replaced", "hose weep"),
                   ("hydraulic pressure unstable, accumulator recharged", "hydraulic pressure unstable")],
    "conveyor": [("conveyor stopped, chain lubricated and tension set", "conveyor stop"),
                 ("drive sprocket worn, replaced", "drive sprocket worn")],
    "spray_system": [("powder gun clogged, hoses purged, nozzle replaced", "gun clog"),
                     ("powder pump unstable, venturi replaced", "powder feed unstable")],
    "booth_filter": [("booth filter differential high, cartridges changed", "filter dp high"),
                     ("pulse cleaner valve stuck, replaced", "pulse valve stuck")],
    "oven": [("cure oven burner trip, igniter cleaned", "burner trip"),
             ("oven zone 3 low temp, thermostat reset", "oven temp low")],
    "printer": [("printer head dirty, cleaned and recalibrated", "print head dirty"),
                ("printer ribbon sensor replaced", "ribbon sensor")],
}
# extra short remarks for stops without a work order (minor stops)
SHORT_EXTRA = {
    "DT-TOOL": ["insert chipped, replaced", "holder loose, reset"], "DT-CHIP": ["swarf build-up cleared"],
    "DT-SPDL": ["spindle warm-up cycle"], "DT-PROG": ["offset adjust", "program edit after first-off"],
    "DT-COOL": ["coolant level topped up"], "DT-SENS": ["sensor reset", "prox sensor cleaned"],
    "DT-PRES": ["press alarm reset"], "DT-PNEU": ["air pressure low"], "DT-JAM": ["part jam cleared"],
    "DT-PUMP": ["pump reset"], "DT-FIXT": ["fixture pad swap"], "DT-HYD": ["hydraulic pressure low"],
    "DT-CONV": ["chain jam"], "DT-GUN": ["gun purge"], "DT-FILT": ["filter change"], "DT-OVEN": ["oven temp check"],
    "DT-PRNT": ["printer smear"],
}
DEFECTS = {
    "cnc_centre": ["DIM_OOT", "SURF_FINISH", "THREAD_DEFECT", "BURR", "POROSITY"],
    "assembly_cell": ["ASSY_MISFIT", "TORQUE_LOW", "PART_DAMAGE", "MISSING_PART"],
    "hydro_test_rig": ["HYDRO_LEAK", "SEAT_PASSBY", "BODY_POROSITY", "THREAD_DAMAGE"],
    "powder_coat_line": ["COAT_THIN", "COAT_RUN", "ADHESION", "CONTAMINATION"],
    "pack_station": ["PRINT_ERROR", "PACK_DAMAGE", "COUNT_ERROR", "BARCODE_FAIL"],
}
DEFECT_W = {
    "VB-STD": [35, 25, 15, 20, 5], "VB-MED": [33, 22, 17, 13, 15], "VB-HPX": [30, 15, 15, 5, 35],
    "AS-STD": [34, 30, 24, 12], "AS-HPX": [36, 30, 22, 12],
    "M202": [45, 30, 15, 10],
    "PK-STD": [38, 30, 20, 12], "PK-EXP": [36, 30, 22, 12],
    "M302": [34, 38, 16, 12],
}

OPERATORS = [  # id, home line, home shift, start year
    ("OP-101", "L1", "S1", 2011), ("OP-102", "L1", "S2", 2017), ("OP-103", "L1", "S3", 2014),
    ("OP-104", "L1", "S1", 2019), ("OP-105", "L1", "S2", 2012), ("OP-106", "L1", "S3", 2021),
    ("OP-107", "L1", "S1", 2023), ("OP-108", "L1", "S2", 2016),
    ("OP-201", "L2", "S1", 2013), ("OP-202", "L2", "S2", 2018), ("OP-203", "L2", "S3", 2015),
    ("OP-204", "L2", "S1", 2010), ("OP-205", "L2", "S2", 2020), ("OP-206", "L2", "S2", 2022),
    ("OP-207", "L2", "S3", 2016), ("OP-208", "L2", "S1", 2024),
    ("OP-301", "L3", "S1", 2009), ("OP-302", "L3", "S2", 2019), ("OP-303", "L3", "S3", 2017),
    ("OP-304", "L3", "S1", 2014), ("OP-305", "L3", "S2", 2022), ("OP-306", "L3", "S3", 2012),
    ("OP-307", "L3", "S3", 2023), ("OP-308", "L3", "S1", 2018),
]
REGULAR = {
    ("M101", "S1"): "OP-101", ("M101", "S2"): "OP-102", ("M101", "S3"): "OP-103",
    ("M102", "S1"): "OP-104", ("M102", "S2"): "OP-105", ("M102", "S3"): "OP-106",
    ("M201", "S1"): "OP-201", ("M201", "S2"): "OP-202", ("M201", "S3"): "OP-203",
    ("M202", "S1"): "OP-204", ("M202", "S2"): "OP-205", ("M202", "S3"): "OP-207",
    ("M301", "S1"): "OP-301", ("M301", "S2"): "OP-302", ("M301", "S3"): "OP-303",
    ("M302", "S1"): "OP-304", ("M302", "S2"): "OP-305", ("M302", "S3"): "OP-306",
}
FLOATERS = {"L1": ["OP-107", "OP-108"], "L2": ["OP-206", "OP-208"], "L3": ["OP-307", "OP-308"]}

CUSTOMERS = [  # id, region
    ("CU-1003", "domestic"), ("CU-1011", "domestic"), ("CU-1019", "nordic"), ("CU-1024", "caspian"),
    ("CU-1032", "central_europe"), ("CU-1038", "middle_east"), ("CU-1046", "nordic"), ("CU-1051", "caspian"),
    ("CU-1057", "domestic"),
]
CUST_REGION = dict(CUSTOMERS)
SKU_CUSTOMERS = {
    "VB-STD": [("CU-1003", 4), ("CU-1011", 3), ("CU-1019", 1), ("CU-1057", 2)],
    "VB-MED": [("CU-1024", 3), ("CU-1032", 2), ("CU-1051", 2), ("CU-1046", 1)],
    "VB-HPX": [("CU-1038", 3), ("CU-1032", 2), ("CU-1024", 1)],
    "AS-STD": [("CU-1003", 3), ("CU-1057", 3), ("CU-1019", 1), ("CU-1051", 2)],
    "AS-HPX": [("CU-1038", 2), ("CU-1024", 2), ("CU-1032", 1)],
    "PK-STD": [("CU-1011", 3), ("CU-1003", 2), ("CU-1051", 2)],
    "PK-EXP": [("CU-1032", 3), ("CU-1019", 2), ("CU-1038", 2)],
}
TENDER_CUSTOMER = "CU-1046"

# Materials consumed on runs: material code per (line or machine), nominal lot size, uom, usage per unit
RUN_MATERIAL = {
    ("M101", "VB-STD"): "BLK-STD", ("M102", "VB-STD"): "BLK-STD",
    ("M101", "VB-MED"): "BLK-MED", ("M102", "VB-MED"): "BLK-MED",
    ("M101", "VB-HPX"): "BLK-HPX", ("M102", "VB-HPX"): "BLK-HPX",
}
MATERIALS = {  # code: (supplier, nominal qty, uom)
    "BLK-STD": ("SUP-112", 2500, "pcs"), "BLK-MED": ("SUP-112", 1000, "pcs"), "BLK-HPX": ("SUP-118", 400, "pcs"),
    "SK-118": ("SUP-104", 2400, "pcs"), "SK-162": ("SUP-104", 1000, "pcs"), "PWD-5010": ("SUP-122", 1500, "kg"), "CTN-40": ("SUP-127", 4000, "pcs"),
    "FST-210": ("SUP-109", 3000, "pcs"), "INS-C25": ("SUP-115", 200, "pcs"), "INS-C31": ("SUP-115", 200, "pcs"),
}
POWDER_KG = {"PK-STD": 0.12, "PK-EXP": 0.16}
USUAL_SK, ALT_SK = "SUP-104", "SUP-131"
# seal kits fitted at M201: one kit per assembly, a separate kit per product family
KIT_OF = {"AS-STD": "SK-118", "AS-HPX": "SK-162"}
SI = {"S1": 0, "S2": 1, "S3": 2}


# --------------------------------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------------------------------
def poisson(r, lam):
    if lam <= 0:
        return 0
    lim, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= r.random()
        if p <= lim:
            return k
        k += 1


def sround(r, x):
    f = math.floor(x)
    return int(f + (1 if r.random() < x - f else 0))


def apportion(total, weights):
    s = sum(weights)
    if total == 0 or s <= 0:
        return [0] * len(weights)
    raw = [total * w / s for w in weights]
    base = [math.floor(x) for x in raw]
    rem = total - sum(base)
    order = sorted(range(len(raw)), key=lambda i: (raw[i] - base[i], -i), reverse=True)
    for i in order[:rem]:
        base[i] += 1
    return base


def apportion_capped(total, weights, caps):
    n = len(weights)
    alloc = [0] * n
    active = [i for i in range(n) if caps[i] > 0]
    remaining = total
    for _ in range(50):
        if remaining <= 0 or not active:
            break
        part = apportion(remaining, [weights[i] for i in active])
        nxt = []
        for i, a in zip(active, part):
            room = caps[i] - alloc[i]
            take = min(a, room)
            alloc[i] += take
            if alloc[i] < caps[i]:
                nxt.append(i)
        remaining = total - sum(alloc)
        active = nxt
    if remaining != 0:
        raise RuntimeError("capped apportion infeasible")
    return alloc


def apportion_sround(r, total, weights, caps):
    """Split an integer total in proportion to weights with stochastic rounding (the per-item rounding noise of an
    independent draw), then correct the sum by +-1 steps on weighted random items, within 0..cap."""
    s = sum(weights)
    alloc = [min(c, sround(r, total * w / s)) if s > 0 else 0 for w, c in zip(weights, caps)]
    diff = total - sum(alloc)
    for _ in range(100000):
        if diff == 0:
            break
        i = r.choices(range(len(weights)), weights=weights)[0]
        if diff > 0 and alloc[i] < caps[i]:
            alloc[i] += 1
            diff -= 1
        elif diff < 0 and alloc[i] > 0:
            alloc[i] -= 1
            diff += 1
    if diff != 0:
        raise Infeasible("stochastic apportion")
    return alloc


def multinomial(r, n, weights):
    out = [0] * len(weights)
    if n <= 0 or sum(weights) <= 0:
        return out
    for p in r.choices(range(len(weights)), weights=weights, k=n):
        out[p] += 1
    return out


def wchoice(r, pairs):
    return r.choices([p[0] for p in pairs], weights=[p[1] for p in pairs])[0]


def lognorm_mean(r, mean, sigma):
    mu = math.log(mean) - sigma * sigma / 2
    return r.lognormvariate(mu, sigma)


def chi2_homogeneity_p(cells):
    """p-value of the chi-square test that (rejects, units) cells share one rate (df = len(cells) - 1 = 2 here)."""
    cells = [(k, n) for k, n in cells if n > 0]
    if len(cells) < 2:
        return 0.0
    p = sum(k for k, n in cells) / sum(n for k, n in cells)
    if p <= 0 or p >= 1:
        return 1.0
    x2 = sum((k - n * p) ** 2 / (n * p * (1 - p)) for k, n in cells)
    df = len(cells) - 1
    if df == 2:
        return math.exp(-x2 / 2)
    # df = 1
    return math.erfc(math.sqrt(x2 / 2))


class Infeasible(Exception):
    pass


# --------------------------------------------------------------------------------------------------
# Generator
# --------------------------------------------------------------------------------------------------
class Generator:
    def __init__(self, seed, effects):
        self.seed = seed
        self.fx = effects
        self.log = []

    def R(self, *parts):
        return random.Random("|".join(str(p) for p in (self.seed,) + parts))

    # ---------------------------------------------------------------- operators
    def build_operators(self):
        """Regular operator per machine-shift; line relief operators cover absences.

        M202 keeps baseline-like relief cover in the current window (G7). With effects on, the planned absences there
        include one hot-lot night of OP-207, covered by a relief operator who also covers day shifts, so operator and
        shift stay separable on M202.
        """
        r = self.R("operators")
        absent = set()
        forced = {}  # (machine, date, shift) -> relief operator
        hot_nights = [date(2026, 11, 23), date(2026, 11, 24)]
        for (m, s), op in REGULAR.items():
            # one five-workday leave block
            if m == "M202":
                pool = [i for i, d in enumerate(WORKDAYS) if d <= date(2026, 10, 23)]
            else:
                pool = list(range(len(WORKDAYS) - 5))
            i0 = r.choice(pool)
            for i in range(i0, i0 + 5):
                absent.add((op, WORKDAYS[i]))
            for d in WORKDAYS:
                if m == "M202" and d >= CUR_START:
                    continue
                if r.random() < 0.015:
                    absent.add((op, d))
        # M202 current window: planned relief cover on about 10% of shifts
        cur_days = [d for d in WORKDAYS if d >= CUR_START]
        rr = self.R("relief202")
        early = [d for d in cur_days if d <= date(2026, 11, 13)]
        late = [d for d in cur_days if d >= date(2026, 11, 19)]
        plan = [("OP-207", "S3", rr.choice(hot_nights) if self.fx else rr.choice(late), "OP-206"),
                ("OP-207", "S3", rr.choice([d for d in early if d.weekday() < 4]), "OP-208"),
                ("OP-204", "S1", rr.choice(early), "OP-206"),
                ("OP-205", "S2", rr.choice([d for d in late if d >= date(2026, 11, 25)]), "OP-206"),
                ("OP-204", "S1", rr.choice(late), "OP-208")]
        for op, s, d, fl in plan:
            absent.add((op, d))
            forced[("M202", d, s)] = fl
        for d in cur_days:
            for s in SHIFTS:
                op = REGULAR[("M202", s)]
                if ("M202", d, s) not in forced and rr.random() < 0.02:
                    absent.add((op, d))
        assign = {}
        for d in WORKDAYS:
            for s in SHIFTS:
                used = {fl for (mm, dd, ss), fl in forced.items() if dd == d and ss == s}
                for m in MIDS:
                    op = REGULAR[(m, s)]
                    if (m, d, s) in forced:
                        op = forced[(m, d, s)]
                    elif (op, d) in absent:
                        fl = [f for f in FLOATERS[MLINE[m]] if f not in used and (f, d) not in absent]
                        if fl:
                            op = fl[0] if r.random() < 0.5 or len(fl) == 1 else fl[1]
                    used.add(op)
                    assign[(m, d, s)] = op
        self.op_assign = assign

    # ---------------------------------------------------------------- background downtime draws
    def draw_background(self):
        """Background incidents per machine-shift.

        Effects on: non-DT-COOL background minutes are conditioned to a stable per-shift level in each segment (A2).
        Effects off (null twin): pure forward draws, no conditioning (G1).
        """
        self.bg = {}
        for m in MIDS:
            mt = MTYPE[m]
            for d, s in SLOTS:
                r = self.R("bg", m, d, s)
                incs = []
                for _ in range(poisson(r, 2.0 * BG_MULT[m])):
                    dur = min(30, max(3, int(round(3 + r.gammavariate(1.6, 3.75)))))
                    code = self._minor_code(r, mt)
                    incs.append(self._inc(m, d, s, code, dur, "minor"))
                for _ in range(poisson(r, 0.125 * BG_MULT[m])):
                    dur = min(240, 31 + int(round(lognorm_mean(r, 29.0, 0.75))))
                    u = r.random()
                    code = wchoice(r, EQUIP_CODES[mt]) if u < 0.94 else ("MAT-WAIT" if u < 0.97 else "ORG-WAIT")
                    incs.append(self._inc(m, d, s, code, dur, "breakdown"))
                if m == "M302":
                    # routine waits for cured parts from the cure racks (the slack of the balanced L3 line, G4)
                    rw = self.R("bgwait", d, s)
                    for _ in range(poisson(rw, M302_WAIT_RATE)):
                        dur = min(30, max(3, int(round(3 + rw.gammavariate(1.8, 3.4)))))
                        inc = self._inc(m, d, s, "MAT-WAIT", dur, "minor")
                        inc["mat"] = "coated parts"
                        incs.append(inc)
                if self.fx and m == "M102" and CUR_START <= d < F2_FIRST:
                    for inc in incs:
                        if inc["code"] == "DT-COOL":
                            inc["code"] = "DT-TOOL"
                self.bg[(m, d, s)] = incs
        self.bg_targets = {}
        if not self.fx:
            return
        # condition non-DT-COOL background to a stable per-shift rate in each segment
        for m in MIDS:
            pool = [i for (mm, d, s), lst in self.bg.items() if mm == m for i in lst if i["code"] != "DT-COOL"]
            base = BG_LEVEL.get(m, sum(i["dur"] for i in pool) / len(SLOTS))
            for sg in ("H1", "H2", "C1", "C2"):
                incs = [i for (mm, d, s), lst in self.bg.items() if mm == m and bg_seg(d) == sg
                        for i in lst if i["code"] != "DT-COOL"]
                nsh = sum(1 for d, s in SLOTS if bg_seg(d) == sg)
                j = self.R("bgT", m, sg).uniform(-0.02, 0.02)
                target = int(round(base * nsh * (1 + j)))
                self._scale_durations(incs, target, self.R("bgS", m, sg))
                self.bg_targets[(m, sg)] = {"target_min": target, "shifts": nsh}

    def _minor_code(self, r, mt):
        u = r.random()
        if u < 0.66:
            return wchoice(r, EQUIP_CODES[mt])
        if u < 0.78:
            return "QC-HOLD"
        if u < 0.86:
            return "MAT-WAIT"
        return "ORG-WAIT"

    def _inc(self, m, d, s, code, dur, kind, note="", wo=None):
        group = "equipment" if code.startswith("DT-") else REASON_GROUP[code]
        return {"m": m, "d": d, "s": s, "code": code, "group": group, "dur": dur, "kind": kind,
                "note": note, "wo": wo, "pieces": []}

    @staticmethod
    def _bounds(inc):
        if inc["kind"] == "minor":
            return 3, 30
        if inc["kind"] == "breakdown":
            return 31, 240
        return 6, 200

    def _scale_durations(self, incs, target, r):
        cur = sum(i["dur"] for i in incs)
        if not incs or cur == 0:
            return
        f = target / cur
        for i in incs:
            lo, hi = self._bounds(i)
            i["dur"] = min(hi, max(lo, int(round(i["dur"] * f))))
        diff = target - sum(i["dur"] for i in incs)
        guard = 0
        while diff != 0 and guard < 100000:
            guard += 1
            i = incs[r.randrange(len(incs))]
            lo, hi = self._bounds(i)
            if diff > 0 and i["dur"] < hi:
                i["dur"] += 1
                diff -= 1
            elif diff < 0 and i["dur"] > lo:
                i["dur"] -= 1
                diff += 1
        if diff != 0:
            raise RuntimeError("could not condition durations")

    # ---------------------------------------------------------------- scheduling
    def machine_slots(self, m):
        return [(d, s, PLANNED - PM_MAP.get((m, d, s), 0)) for d, s in SLOTS]

    def plan_phase(self, r, lens, shares, mean_block, prev, min_run, block_scale=None, first=None):
        total = sum(lens)
        skus = [k for k in shares if shares[k] > 0]
        tgt = {k: total * shares[k] for k in skus}
        nb = max(len(skus), round(total / (mean_block * PLANNED)))
        if len(skus) == 2:
            n_each = max(1, nb // 2)
            first = r.choice([k for k in skus if k != prev] or skus)
            other = [k for k in skus if k != first][0]
            seq = [first if i % 2 == 0 else other for i in range(2 * n_each)]
        else:
            bs = block_scale or {}
            n = {k: max(1, round(tgt[k] / (mean_block * bs.get(k, 1.0) * PLANNED))) for k in skus}
            seq = self._arrange(r, n, prev, first)
        w = {k: [r.uniform(0.6, 1.4) for _ in range(seq.count(k))] for k in skus}
        used = {k: 0 for k in skus}
        sizes = []
        for k in seq:
            sizes.append(tgt[k] * w[k][used[k]] / sum(w[k]))
            used[k] += 1
        # boundaries on the phase timeline, snapped to slot edges when close
        starts = []
        acc = 0
        for L in lens:
            starts.append(acc)
            acc += L
        bpos = []
        x = 0.0
        for sz in sizes[:-1]:
            x += sz
            i = max(0, min(len(lens) - 1, self._slot_at(starts, x)))
            o = x - starts[i]
            if o < min_run:
                o = 0
            elif lens[i] - o < min_run:
                o = lens[i]
            else:
                o = int(round(o))
            p = starts[i] + o
            if bpos and p < bpos[-1]:
                p = bpos[-1]
            bpos.append(p)
        edges = [0] + bpos + [total]
        out = []
        for i, L in enumerate(lens):
            a, b = starts[i], starts[i] + L
            pieces = []
            for j in range(len(seq)):
                lo, hi = max(a, edges[j]), min(b, edges[j + 1])
                if hi > lo:
                    pieces.append([seq[j], hi - lo])
            out.append(self._clean(pieces, min_run))
        return out

    @staticmethod
    def _slot_at(starts, x):
        lo, hi = 0, len(starts) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if starts[mid] <= x:
                lo = mid
            else:
                hi = mid - 1
        return lo

    @staticmethod
    def _clean(pieces, min_run):
        def merge(ps):
            out = []
            for p in ps:
                if p[1] <= 0:
                    continue
                if out and out[-1][0] == p[0]:
                    out[-1][1] += p[1]
                else:
                    out.append([p[0], p[1]])
            return out

        ps = merge(pieces)
        while len(ps) > 1:
            small = [i for i, p in enumerate(ps) if p[1] < min_run]
            if not small:
                break
            i = small[0]
            if i == 0:
                j = 1
            elif i == len(ps) - 1:
                j = i - 1
            else:
                j = i - 1 if ps[i - 1][1] >= ps[i + 1][1] else i + 1
            ps[j][1] += ps[i][1]
            ps[i][1] = 0
            ps = merge(ps)
        return ps

    @staticmethod
    def _arrange(r, n, prev, first=None):
        rem = dict(n)
        seq = []
        last = prev
        if first is not None and rem.get(first, 0) > 0:
            seq.append(first)
            rem[first] -= 1
            last = first
        while sum(rem.values()) > 0:
            tot = sum(rem.values())
            cands = [k for k in rem if rem[k] > 0 and k != last] or [k for k in rem if rem[k] > 0]
            must = [k for k in cands if rem[k] > tot - rem[k]]
            pick = must[0] if must else r.choices(cands, weights=[rem[k] for k in cands])[0]
            seq.append(pick)
            rem[pick] -= 1
            last = pick
        return seq

    def schedule_l1(self, attempt):
        sched = {}
        for m in ("M101", "M102"):
            rb, rc = self.R("sched", m, self.bkey), self.R("sched", m, attempt)
            slots = self.machine_slots(m)
            idx1 = [i for i, (d, s, a) in enumerate(slots) if d <= H1_END]
            idx2 = [i for i, (d, s, a) in enumerate(slots) if H1_END < d < MIX_ONSET]
            idx3 = [i for i, (d, s, a) in enumerate(slots) if d >= MIX_ONSET]
            cur_shares = L1_SHARES_CUR if self.fx else L1_SHARES_BASE
            cur_block = 3.1 if self.fx else 3.4
            res = [None] * len(slots)
            prev = None
            # from the mix onset, planning starts the new mix with a VB-HPX campaign
            first3 = "VB-HPX" if self.fx else None
            for idx, shares, mb, fst, r in ((idx1, L1_SHARES_BASE, 3.4, None, rb), (idx2, L1_SHARES_BASE, 3.4, None, rb),
                                            (idx3, cur_shares, cur_block, first3, rc)):
                lens = [slots[i][2] for i in idx]
                out = self.plan_phase(r, lens, shares, mb, prev, MIN_RUN["L1"], L1_BLOCK_SCALE, fst)
                for i, ps in zip(idx, out):
                    res[i] = ps
                prev = out[-1][-1][0]
            sched[m] = res
        return sched

    def _rebalance(self, sched, runs, attempt, corr):
        """Planning keeps each window's L1 run-time mix on plan: move SKU boundaries inside mixed shifts.

        Uses the run time realised by the last layout (downtime included) to shift planned minutes between adjacent
        SKU pieces of mixed shifts, per machine and segment (baseline halves, current window). Returns True if anything
        moved.
        """
        mid = {k: (lo + hi) / 2 for k, (lo, hi) in L1_SHARE_BANDS_CUR.items()}
        targets = {"H1": L1_SHARES_BASE, "H2": L1_SHARES_BASE, "C": mid if self.fx else L1_SHARES_BASE}
        slots = {m: self.machine_slots(m) for m in sched}
        moved = set()
        for (sg, tgt), mm in ((st, m_) for st in targets.items() for m_ in sched):
            r = self.R("rebal", mm, sg, corr, attempt if sg == "C" else self.bkey)
            real = {k: 0 for k in LINE_SKUS["L1"]}
            cand = []  # (machine, slot index, run/planned ratio)
            for m in (mm,):
                for i, (d, s, a) in enumerate(slots[m]):
                    if seg_of(d) != sg:
                        continue
                    lst = runs[m][(d, s)]
                    for ru in lst:
                        real[ru["sku"]] += ru["run_min"]
                    if len(sched[m][i]) > 1:
                        cand.append((m, i, sum(ru["run_min"] for ru in lst) / sum(ru["planned"] for ru in lst)))
            tot = sum(real.values())
            need = {k: tgt[k] * tot - real[k] for k in real}
            if max(abs(v) for v in need.values()) < 0.002 * tot:
                continue
            for _ in range(200):
                best = None
                for m, i, ratio in cand:
                    ps = sched[m][i]
                    for j in range(len(ps) - 1):
                        for a, b in ((j, j + 1), (j + 1, j)):
                            gain = need[ps[b][0]] - need[ps[a][0]]
                            room = ps[a][1] - MIN_RUN["L1"] - 5
                            if gain > 20 and room > 0 and (best is None or gain > best[0]):
                                best = (gain, m, i, a, b, ratio, room)
                if best is None:
                    break
                gain, m, i, a, b, ratio, room = best
                ps = sched[m][i]
                x = int(min(room, gain / 2 / ratio))
                if x < 1:
                    break
                x = max(1, x - r.randint(0, min(9, x - 1)))
                ps[a][1] -= x
                ps[b][1] += x
                need[ps[a][0]] += x * ratio
                need[ps[b][0]] -= x * ratio
                moved.add((mm, "current" if sg == "C" else "baseline"))
        return bool(moved)

    def schedule_single(self, m, shares, mean_block, line):
        r = self.R("sched", m)
        slots = self.machine_slots(m)
        lens = [a for _, _, a in slots]
        return self.plan_phase(r, lens, shares, mean_block, None, MIN_RUN[line])

    def mirror(self, src_m, dst_m, src_sched, line):
        out = []
        for (d, s, a_src), (_, _, a_dst), ps in zip(self.machine_slots(src_m), self.machine_slots(dst_m), src_sched):
            cum = 0
            new = []
            for sku, mins in ps:
                st = round(cum * a_dst / a_src)
                cum += mins
                en = round(cum * a_dst / a_src)
                new.append([sku, en - st])
            out.append(self._clean(new, MIN_RUN[line] - 20))
        return out

    # ---------------------------------------------------------------- runs, changeovers, layout
    def make_runs(self, m, sched):
        line = MLINE[m]
        mean, sig, lo, hi = CO_PARAMS[line]
        runs_by_slot = {}
        prev = None
        for (d, s, avail), ps in zip(self.machine_slots(m), sched):
            lst = []
            for k, (sku, mins) in enumerate(ps):
                co = 0
                if prev is not None and sku != prev:
                    r = self.R("co", m, d, s, k)
                    co = int(min(hi, max(lo, round(lognorm_mean(r, mean, sig)))))
                lst.append({"m": m, "d": d, "s": s, "sku": sku, "planned": mins, "co": co, "line": line,
                            "prev_sku": prev if co else None})
                prev = sku
            runs_by_slot[(d, s)] = lst
        return runs_by_slot

    def layout_shift(self, r, runs, incidents, pm):
        off = pm
        for ru in runs:
            ru["off"] = off
            off += ru["planned"]
        free = [ru["planned"] - ru["co"] for ru in runs]
        fk = []
        acc = 0
        for f in free:
            fk.append(acc)
            acc += f
        total_free = acc
        g = total_free - sum(i["dur"] for i in incidents)
        if not self.fx and g < MIN_PROD * len(runs) and not any(f < MIN_PROD for f in free):
            # null twin (unconditioned): a shift whose drawn stops leave no room for the minimum production of its
            # runs has its longest stops shortened (a stop is cut at the point the shift's work could still run)
            need = MIN_PROD * len(runs) - g
            for i in sorted(incidents, key=lambda x: -x["dur"]):
                if need <= 0:
                    break
                if i.get("kind") in ("f2", "calib"):
                    continue
                cut = min(need, i["dur"] - 6)
                if cut > 0:
                    i["dur"] -= cut
                    need -= cut
            self.log.append(f"null twin: stops shortened to fit {runs[0]['m']} {runs[0]['d']} {runs[0]['s']}")
            g = total_free - sum(i["dur"] for i in incidents)
        if g < MIN_PROD * len(runs) or any(f < MIN_PROD for f in free):
            raise Infeasible(f"{runs[0]['m']} {runs[0]['d']} {runs[0]['s']}")
        chosen = None
        for _ in range(400):
            order = incidents[:]
            r.shuffle(order)
            gaps = apportion(g, [r.expovariate(1.0) for _ in range(len(order) + 1)])
            pieces = [[] for _ in runs]
            x = 0
            ok = True
            for i, inc in enumerate(order):
                x += gaps[i]
                a, b = x, x + inc["dur"]
                x = b
                mine = []
                for k in range(len(runs)):
                    lo, hi = fk[k], fk[k] + free[k]
                    s_, e_ = max(a, lo), min(b, hi)
                    if e_ > s_:
                        mine.append((k, [s_, e_ - s_, inc, len(mine)]))
                if len(mine) > 1 and any(p[1] < 3 for _, p in mine):
                    ok = False
                    break
                for k, p in mine:
                    pieces[k].append(p)
            if not ok:
                continue
            if any(free[k] - sum(p[1] for p in pieces[k]) < MIN_PROD for k in range(len(runs))):
                continue
            chosen = pieces
            break
        if chosen is None:
            raise Infeasible(f"layout {runs[0]['m']} {runs[0]['d']} {runs[0]['s']}")
        for inc in incidents:
            inc["pieces"] = []
        for k, ru in enumerate(runs):
            items = []
            t = ru["off"]
            last = fk[k]
            plist = sorted(chosen[k], key=lambda p: p[0])
            j = 0
            if plist and plist[0][3] > 0 and plist[0][0] == fk[k]:
                p = plist[0]
                items.append({"off": t, "dur": p[1], "kind": "inc", "inc": p[2], "piece": p[3]})
                t += p[1]
                last = p[0] + p[1]
                j = 1
            if ru["co"] > 0:
                items.append({"off": t, "dur": ru["co"], "kind": "co", "inc": None, "piece": 0})
                t += ru["co"]
            for p in plist[j:]:
                t += p[0] - last
                items.append({"off": t, "dur": p[1], "kind": "inc", "inc": p[2], "piece": p[3]})
                t += p[1]
                last = p[0] + p[1]
            ru["items"] = items
            ru["run_min"] = free[k] - sum(p[1] for p in plist)
        return runs

    def layout_machine(self, m, runs_by_slot, extra, attempt=0):
        for d, s in SLOTS:
            runs = runs_by_slot[(d, s)]
            incs = list(self.bg[(m, d, s)]) + extra.get((d, s), [])
            key = self.bkey if (MLINE[m] == "L1" and d <= BASE_END) else attempt
            r = self.R("lay", m, d, s, key)
            self.layout_shift(r, runs, incs, PM_MAP.get((m, d, s), 0))

    def cal_incidents(self, m):
        out = {}
        for mm, d, s, mins, text in CAL_PLAN:
            if mm == m:
                inc = self._inc(m, d, s, "QC-HOLD", mins, "calib", note="calibration")
                inc["cal_text"] = text
                out.setdefault((d, s), []).append(inc)
        return out

    # ---------------------------------------------------------------- performance model
    def build_ar(self):
        self.ar = {}
        for m in MIDS:
            r = self.R("ar", m)
            x = 0.0
            for d in WORKDAYS:
                x = 0.4 * x + r.gauss(0, 0.012)
                self.ar[(m, d)] = 1.0 + x
        # M302: the day effects before and after its onset date keep the baseline mean, so the two current-window
        # parts differ from the baseline only by the design factor (effects on only; the null twin is unconditioned)
        if not self.fx:
            return
        # L1 (R3-2): the day effects of the last baseline week, of the current-window days up to the tooling-note day
        # and of the days after it keep the level of the earlier baseline, so the per-SKU speed step sits at the
        # tooling-note shift and is not blurred by a slow drift of the day effects around it
        late0 = step_workdays(BASE_END, -4)
        for m in ("M101", "M102"):
            early = [self.ar[(m, d)] for d in WORKDAYS if d < late0]
            mu = sum(early) / len(early)
            for part in ([d for d in WORKDAYS if late0 <= d <= BASE_END],
                         [d for d in WORKDAYS if CUR_START <= d <= TOOL_ONSET],
                         [d for d in WORKDAYS if d > TOOL_ONSET]):
                shift = mu - sum(self.ar[(m, d)] for d in part) / len(part)
                for d in part:
                    self.ar[(m, d)] += shift
        base = [self.ar[("M302", d)] for d in WORKDAYS if d <= BASE_END]
        mu = sum(base) / len(base)
        for part in ([d for d in WORKDAYS if CUR_START <= d < F5_ONSET], [d for d in WORKDAYS if d >= F5_ONSET]):
            shift = mu - sum(self.ar[("M302", d)] for d in part) / len(part)
            for d in part:
                self.ar[("M302", d)] += shift

    def run_perf(self, ru, k):
        m, d, s, sku = ru["m"], ru["d"], ru["s"], ru["sku"]
        r = self.R("perf", m, d, s, k)
        lam = SS_RATE[m] * ru["run_min"] / 420.0
        if self.fx and m == "M102" and d in F2_PRECURSOR:
            lam *= 2.3
        ss = poisson(r, lam)
        ru["ss"] = ss
        f = BASE_PERF[(m, sku)] * self.ar[(m, d)] * SHIFT_PERF[s]
        if d.weekday() == 0 and s == "S1":
            f *= 0.98
        base_lam = SS_RATE[m] * ru["run_min"] / 420.0
        f *= 1 - 0.004 * (ss - base_lam)
        f *= 1 + r.gauss(0, 0.02)
        if self.fx:
            if MLINE[m] == "L1" and tool_on(d, s):
                f *= TOOL_SPEED[sku]
            if m == "M302" and d >= F5_ONSET:
                f *= F5_FACTOR
        return min(0.97, f)

    # ---------------------------------------------------------------- L1 pipeline (hard targets)
    def build_l1(self):
        if not self.fx:
            return self.build_l1_forward()
        # attempts must not inherit duration nudges made to shared background stops by an earlier attempt
        snap = [(i, i["dur"]) for (m, d, s), lst in sorted(self.bg.items(), key=lambda kv: (kv[0][0], kv[0][1], kv[0][2]))
                if m in ("M101", "M102") for i in lst]
        # The baseline part of L1 (schedule, layout, cell totals) uses random streams keyed by a baseline attempt only,
        # so it is identical in every current-window attempt. A baseline-only failure moves on to the next baseline
        # attempt.
        for b_attempt in range(20):
            self.bkey = f"B{b_attempt}"
            infeasible_run = 0
            # the per-SKU speed change points depend largely on the baseline days just before the tooling date; a
            # baseline with no accepted current window within L1_BASE_PATIENCE attempts is replaced
            for attempt in range(L1_BASE_PATIENCE):
                for i, d0 in snap:
                    i["dur"] = d0
                try:
                    res = self._try_l1(attempt)
                except Infeasible as e:
                    self.log.append(f"L1 attempt {b_attempt}/{attempt}: infeasible {e}")
                    infeasible_run += 1
                    if infeasible_run >= 25:
                        break
                    continue
                infeasible_run = 0
                if res == "baseline":
                    break
                if res is not None:
                    self.l1_attempt = attempt
                    self.l1_base_attempt = b_attempt
                    return res
        raise RuntimeError("L1 targets could not be met")

    def build_l1_forward(self):
        """Null twin (G1): pure forward simulation of L1 at baseline parameters. No target totals and no acceptance
        bands: every run's output and scrap are drawn from its own run time and the baseline rates. The planning
        process is the same as in the main dataset (the planned mix is kept on plan within each window)."""
        self.bkey = "N"
        sched = self.schedule_l1("N")
        for corr in range(4):
            runs = {m: self.make_runs(m, sched[m]) for m in ("M101", "M102")}
            extras = {m: self.cal_incidents(m) for m in ("M101", "M102")}
            for m in ("M101", "M102"):
                self.layout_machine(m, runs[m], extras[m], "N")
            if corr == 3 or not self._rebalance(sched, runs, "N", corr):
                break
        flat = {m: [ru for d, s in SLOTS for ru in runs[m][(d, s)]] for m in runs}
        s3w = 1.05 / (1 + 0.05 / 3)
        for m in flat:
            for k, ru in enumerate(flat[m]):
                ru["perf"] = self.run_perf(ru, k)
                ideal = IDEAL[(m, ru["sku"])]
                r = self.R("prod", m, ru["d"], ru["s"], k)
                ru["produced"] = min(int(ru["run_min"] // ideal), sround(r, ru["run_min"] * ru["perf"] / ideal))
                q = self.scrap_rate(ru) * (s3w if ru["s"] == "S3" else s3w / 1.05)
                ru["scrap"] = r.binomialvariate(ru["produced"], q) if ru["produced"] else 0
                ru["good"] = ru["produced"] - ru["scrap"]
        self.l1_attempt, self.l1_base_attempt = None, None
        return {"runs": runs, "flat": flat, "metrics": None, "f2": {}}

    def _try_l1(self, attempt):
        sched = self.schedule_l1(attempt)
        for corr in range(4):
            runs = {m: self.make_runs(m, sched[m]) for m in ("M101", "M102")}
            extras = {m: self.cal_incidents(m) for m in ("M101", "M102")}
            f2 = {}
            if self.fx:
                f2 = self.f2_incidents(runs["M102"], extras["M102"])
                for k, lst in f2.items():
                    extras["M102"].setdefault(k, []).extend(lst)
            for m in ("M101", "M102"):
                self.layout_machine(m, runs[m], extras[m], attempt)
            if corr == 3 or not self._rebalance(sched, runs, attempt, corr):
                break
        flat = {m: [ru for d, s in SLOTS for ru in runs[m][(d, s)]] for m in runs}
        # production per cell
        targets = {}
        for m in flat:
            cells = {}
            for k, ru in enumerate(flat[m]):
                ru["perf"] = self.run_perf(ru, k)
                cells.setdefault((ru["sku"], seg_of(ru["d"])), []).append(ru)
            for (sku, sg), lst in sorted(cells.items()):
                ideal = IDEAL[(m, sku)]
                if sg == "C":
                    # current-window runs before the tooling-note shift are plain forward draws; the hard current
                    # total applies to the runs from the tooling shift on
                    rp = self.R("prepro", m, sku, attempt)
                    for ru in lst:
                        if not tool_on(ru["d"], ru["s"]):
                            ru["produced"] = min(int(ru["run_min"] // ideal), sround(rp, ru["run_min"] * ru["perf"] / ideal))
                full = lst
                if sg == "C":
                    lst = [ru for ru in lst if tool_on(ru["d"], ru["s"])]
                exp = [ru["run_min"] * ru["perf"] / ideal for ru in lst]
                nominal = [ru["run_min"] * self.nominal_perf(ru) / ideal for ru in lst]
                rj = self.R("cellj", m, sku, sg, attempt if sg == "C" else self.bkey)
                t = int(round(sum(nominal) * (1 + rj.gauss(0, 0.0025))))
                targets[(m, sku, sg, "produced")] = t
                cells[(sku, sg)] = (full, lst, exp)
            for (sku, sg), (full, lst, exp) in sorted(cells.items()):
                ideal = IDEAL[(m, sku)]
                caps = [int(ru["run_min"] // ideal) for ru in lst]
                ra = self.R("prodalloc", m, sku, sg, attempt if sg == "C" else self.bkey)
                alloc = apportion_sround(ra, targets[(m, sku, sg, "produced")], exp, caps)
                for ru, a in zip(lst, alloc):
                    ru["produced"] = a
            cells = {k: v[0] for k, v in cells.items()}  # scrap: every run of the cell, pre-tooling runs included
            for (sku, sg), lst in sorted(cells.items()):
                rates = [self.scrap_rate(ru) for ru in lst]
                rj = self.R("scrapj", m, sku, sg, attempt if sg == "C" else self.bkey)
                s_t = int(round(sum(ru["produced"] * q for ru, q in zip(lst, rates)) * (1 + rj.gauss(0, 0.01))))
                targets[(m, sku, sg, "scrap")] = s_t
            for (sku, sg), lst in sorted(cells.items()):
                rates = [self.scrap_rate(ru) for ru in lst]
                ra = self.R("scralloc", m, sku, sg, attempt if sg == "C" else self.bkey)
                wts = [ru["produced"] * q * (1.05 if ru["s"] == "S3" else 1.0) for ru, q in zip(lst, rates)]
                for _ in range(100):
                    alloc = multinomial(ra, targets[(m, sku, sg, "scrap")], wts)
                    if all(a <= ru["produced"] for a, ru in zip(alloc, lst)):
                        break
                for ru, a in zip(lst, alloc):
                    ru["scrap"] = a
                    ru["good"] = ru["produced"] - a
        metrics, fails = self.l1_check(flat)
        if fails:
            self.log.append(f"L1 attempt {self.bkey}/{attempt}: " + "; ".join(fails))
            return "baseline" if any(f.startswith(("halves", "baseline round")) for f in fails) else None
        return {"runs": runs, "flat": flat, "metrics": metrics, "f2": f2}

    def nominal_perf(self, ru):
        """Design expectation of a run's performance without random terms (used for the L1 cell totals)."""
        f = BASE_PERF[(ru["m"], ru["sku"])] * SHIFT_PERF[ru["s"]]
        if ru["d"].weekday() == 0 and ru["s"] == "S1":
            f *= 0.98
        if self.fx and MLINE[ru["m"]] == "L1" and tool_on(ru["d"], ru["s"]):
            f *= TOOL_SPEED[ru["sku"]]
        return f

    def scrap_rate(self, ru):
        q = BASE_SCRAP[(ru["m"], ru["sku"])]
        if self.fx and MLINE[ru["m"]] == "L1" and tool_on(ru["d"], ru["s"]):
            q *= TOOL_SCRAP[ru["sku"]]
        return q

    def f2_incidents(self, runs_m102, cal):
        """Progressive DT-COOL stops on M102 from the first stop on F2_FIRST (S2) to the end of the window."""
        for sub in range(300):
            res = self._f2_try(runs_m102, cal, sub)
            if res is not None:
                return res
        raise Infeasible("f2 progressive")

    def _f2_try(self, runs_m102, cal, sub):
        shifts = [(d, s) for d, s in SLOTS if d >= F2_FIRST and not (d == F2_FIRST and s == "S1")]
        r = self.R("f2", sub)
        n_sh = len(shifts)
        events = {}
        for t, (d, s) in enumerate(shifts):
            u = t / (n_sh - 1)
            lam = 0.55 + 1.35 * u
            mu = 32 + 58 * u
            n = poisson(r, lam)
            if t == 0:
                n = max(1, n)
            lst = []
            for _ in range(n):
                cap_i = r.randint(150, 215)
                dur = int(min(cap_i, max(6, round(lognorm_mean(r, mu, 0.45)))))
                inc = self._inc("M102", d, s, "DT-COOL", dur, "f2")
                inc["cap"] = cap_i
                lst.append(inc)
            if lst:
                events[(d, s)] = lst
        # target total from the M102 current-window availability target
        planned_c = sum(PLANNED - PM_MAP.get(("M102", d, s), 0) for d, s in SLOTS if d >= CUR_START)
        bg_c = sum(i["dur"] for (m, d, s), lst in self.bg.items() if m == "M102" and d >= CUR_START for i in lst)
        cal_c = sum(i["dur"] for (d, s), lst in cal.items() if d >= CUR_START for i in lst)
        co_c = sum(ru["co"] for (d, s), lst in runs_m102.items() if d >= CUR_START for ru in lst)
        a_star = self.R("f2A").uniform(*F2_AVAIL_RANGE)
        x_star = int(round((1 - a_star) * planned_c)) - bg_c - cal_c - co_c
        caps = {}
        for k in events:
            d, s = k
            lst = runs_m102[k]
            load = sum(i["dur"] for i in self.bg[("M102", d, s)]) + sum(i["dur"] for i in cal.get(k, [])) \
                + sum(ru["co"] for ru in lst)
            caps[k] = PLANNED - PM_MAP.get(("M102", d, s), 0) - load - MIN_PROD * len(lst) - 25
        allinc = [i for k in events for i in events[k]]
        f = x_star / sum(i["dur"] for i in allinc)
        for i in allinc:
            i["dur"] = max(6, int(round(i["dur"] * f)))
        # enforce shift caps, then distribute the remainder to later shifts with room
        for k, lst in events.items():
            tot_k = sum(i["dur"] for i in lst)
            if tot_k > caps[k]:
                fk_ = caps[k] / tot_k
                for i in lst:
                    i["dur"] = max(6, int(math.floor(i["dur"] * fk_)))
                if sum(i["dur"] for i in lst) > caps[k]:
                    raise Infeasible("f2 cap")
        diff = x_star - sum(i["dur"] for i in allinc)
        keys = list(events)
        guard = 0
        while diff != 0 and guard < 200000:
            guard += 1
            k = keys[int(len(keys) * (r.random() ** 0.6))]
            i = r.choice(events[k])
            if diff > 0 and sum(j["dur"] for j in events[k]) < caps[k] and i["dur"] < i["cap"]:
                i["dur"] += 1
                diff -= 1
            elif diff < 0 and i["dur"] > 6:
                i["dur"] -= 1
                diff += 1
        if diff != 0:
            raise Infeasible("f2 total")
        # progressive: from the early part of the episode (to the corrective WO day) to the late part, both the
        # DT-COOL minutes and the DT-COOL incidents per workday rise (background DT-COOL stops included)
        part = {"early": [0, 0, 0], "late": [0, 0, 0]}
        for d in WORKDAYS:
            if d < F2_FIRST:
                continue
            p_ = part["early" if d <= F2_WO_TS.date() else "late"]
            p_[2] += 1
            for s in SHIFTS:
                for i in events.get((d, s), []) + [i for i in self.bg[("M102", d, s)] if i["code"] == "DT-COOL"]:
                    p_[0] += i["dur"]
                    p_[1] += 1
        (em, ei, en), (lm, li, ln) = part["early"], part["late"]
        if not (lm / ln >= 1.2 * em / en and li / ln >= 1.2 * ei / en):
            return None
        self.f2_design = {"availability_target": a_star, "dt_cool_total_min": x_star,
                          "dt_cool_events": len(allinc), "shifts_with_dt_cool": len(events), "sub_attempt": sub,
                          "per_workday_early_late": {"minutes": [rnd(em / en, 3), rnd(lm / ln, 3)],
                                                     "incidents": [rnd(ei / en, 3), rnd(li / ln, 3)]}}
        return events

    # ---------------------------------------------------------------- L1 band check (exact fractions)
    def l1_check(self, flat):
        fails = []
        agg = {}
        for m, lst in flat.items():
            for ru in lst:
                for w in (win_of(ru["d"]), seg_of(ru["d"])):
                    key = (m, ru["sku"], w)
                    a = agg.setdefault(key, [0, 0, 0, 0, 0])
                    a[0] += ru["planned"]
                    a[1] += ru["run_min"]
                    a[2] += ru["produced"]
                    a[3] += ru["scrap"]
                    a[4] += ru["co"]
        mt = l1_metrics(agg)
        # acceptance bands (A2, A4, A6 and the post-build fixes G2, G3, G10)
        if self.fx:
            for m in ("M101", "M102"):
                for sku in LINE_SKUS["L1"]:
                    b, c = agg[(m, sku, "baseline")], agg[(m, sku, "current")]
                    if not Fraction(c[2], c[1]) > Fraction(b[2], b[1]):
                        fails.append(f"{m} {sku} not faster")
                    if not Fraction(c[3], c[2]) < Fraction(b[3], b[2]):
                        fails.append(f"{m} {sku} scrap not lower")
            if not (-0.18 <= mt["uph_rel_change"] <= -0.12):
                fails.append(f"uph {mt['uph_rel_change']:.4f}")
            if not (0.0025 <= mt["scrap_change"] <= 0.0050):
                fails.append(f"scrap {mt['scrap_change']:.5f}")
            if not (L1_SCRAP_BAND[0] <= mt["scrap_change"] <= L1_SCRAP_BAND[1] and mt["scrap_z"] >= L1_SCRAP_MIN_Z):
                fails.append(f"G2 scrap {mt['scrap_change']:.5f} z {mt['scrap_z']:.2f}")
            if not abs(mt["avail"]["M101"]["current"] - mt["avail"]["M101"]["baseline"]) <= 0.01:
                fails.append("M101 availability drift")
            if not (0.76 <= mt["avail"]["M102"]["current"] <= 0.80):
                fails.append("M102 availability band")
            if not (-0.05 <= mt["oee_change"] <= -0.03):
                fails.append(f"oee {mt['oee_change']:.4f}")
            lm = mt["lmdi"]
            if not (lm["A"] < 0 < lm["P"] and lm["Q"] < 0):
                fails.append("lmdi signs")
            for kpi in ("uph", "scrap"):
                kg = mt["kitagawa"][kpi]
                fav = kg["rate"] > 0 if kpi == "uph" else kg["rate"] < 0
                adv = kg["mix"] < 0 if kpi == "uph" else kg["mix"] > 0
                if not (fav and adv and abs(kg["mix"]) > abs(kg["rate"])):
                    fails.append(f"kitagawa {kpi}")
            for sku in LINE_SKUS["L1"]:
                if not mt["sku_uph_change"][sku] > 0 or not mt["sku_scrap_change"][sku] < 0:
                    fails.append(f"line sku {sku}")
            for sku, v in mt["sku_good_per_planned_change"].items():
                if not v <= L1_GOOD_PER_PLANNED_MAX:
                    fails.append(f"good/planned {sku} {v:+.4f}")
            for sku, v in mt["sku_uph_change"].items():
                if not L1_SPEED_BAND[0] <= v <= L1_SPEED_BAND[1]:
                    fails.append(f"speed {sku} {v:+.4f}")
            sp = sorted(mt["sku_uph_change"].values())
            if sp[-1] - sp[0] < 0.005:
                fails.append(f"speed spread {sp[-1] - sp[0]:.4f}")
            for sku, (lo, hi) in L1_SHARE_BANDS_CUR.items():
                v = mt["run_share"]["current"][sku]
                if not (lo <= v <= hi):
                    fails.append(f"current share {sku} {v:.4f}")
            # the mix change is visible on its own date: a single mean-shift change point in the daily VB-HPX share
            # of L1 run time falls in the first week of November (never on Nov 2)
            daily = {}
            for lst in flat.values():
                for ru in lst:
                    a = daily.setdefault(ru["d"], [0, 0])
                    a[0] += ru["run_min"]
                    a[1] += ru["run_min"] if ru["sku"] == "VB-HPX" else 0
            cp = change_point([(d, a[1] / a[0]) for d, a in sorted(daily.items())])
            mt["mix_change_point"] = cp.isoformat()
            if not (MIX_CP_RANGE[0] <= cp <= MIX_CP_RANGE[1]):
                fails.append(f"mix change point {cp}")
            # R3-2: the per-SKU speed step starts at the tooling-note shift. Current-window runs before it sit at
            # baseline speed within noise, and the single mean-shift change point of each SKU's daily units per run
            # hour is not before the tooling date.
            pre_post, sku_cp = {}, {}
            for sku in LINE_SKUS["L1"]:
                acc = {"b": [0, 0], "pre": [0, 0], "post": [0, 0]}
                day = {}
                for lst in flat.values():
                    for ru in lst:
                        if ru["sku"] != sku or ru["run_min"] <= 0:
                            continue
                        k = "b" if ru["d"] <= BASE_END else ("post" if tool_on(ru["d"], ru["s"]) else "pre")
                        acc[k][0] += ru["produced"]
                        acc[k][1] += ru["run_min"]
                        a = day.setdefault(ru["d"], [0, 0])
                        a[0] += ru["produced"]
                        a[1] += ru["run_min"]
                ub = acc["b"][0] / acc["b"][1]
                pre = acc["pre"][0] / acc["pre"][1] / ub - 1 if acc["pre"][1] else None
                post = acc["post"][0] / acc["post"][1] / ub - 1
                pre_post[sku] = (pre, post)
                if pre is not None and not (abs(pre) <= L1_PRE_TOOL_TOL and pre < post / 2):
                    fails.append(f"pre-tooling speed {sku} {pre:+.4f}")
                c = change_point([(d, a[0] / a[1]) for d, a in sorted(day.items()) if a[1]])
                sku_cp[sku] = c.isoformat()
                if c < TOOL_ONSET:
                    fails.append(f"speed change point {sku} {c}")
            mt["sku_speed_pre_post_tooling"] = pre_post
            mt["sku_speed_change_point"] = sku_cp
        if not abs(mt["halves"]["scrap_change"]) < 0.0015 * 0.8:
            fails.append(f"halves scrap {mt['halves']['scrap_change']:.5f}")
        if not abs(mt["halves"]["uph_rel_change"]) < 0.015 * 0.8:
            fails.append(f"halves uph {mt['halves']['uph_rel_change']:.5f}")
        if not mt["changeover_growth_pp"] <= 0.4 * 0.9:
            fails.append(f"changeover growth {mt['changeover_growth_pp']:.3f}")
        # headline values not on round numbers
        for name in ("uph_rel_change", "scrap_change", "oee_change"):
            v = abs(mt[name]) * 100
            if abs(v - round(v)) < 0.005:
                fails.append(f"round {name}")
        for m in ("M101", "M102"):
            v = mt["avail"][m]["current"] * 100
            if abs(v - round(v)) < 0.005:
                fails.append(f"round avail {m}")
        # exact headline levels (as an oracle computes them from the CSVs) never land on the 0.1 pp / 0.1 u/h grid
        lv = {}
        for w in ("baseline", "current"):
            pl = rm = pr = sc = 0
            og = Fraction(0)
            for m, lst in flat.items():
                for ru in lst:
                    if win_of(ru["d"]) != w:
                        continue
                    pl, rm, pr, sc = pl + ru["planned"], rm + ru["run_min"], pr + ru["produced"], sc + ru["scrap"]
                    og += Fraction(f"{IDEAL[(m, ru['sku'])]:.2f}") * (ru["produced"] - ru["scrap"])
            lv[(w, "L1 uph")] = (Fraction(pr * 60, rm), 10)
            lv[(w, "L1 scrap")] = (Fraction(sc, pr), 1000)
            lv[(w, "L1 oee")] = (og / pl, 1000)
            for m in ("M101", "M102"):
                a = [sum(agg[(m, sku, w)][i] for sku in LINE_SKUS["L1"]) for i in (0, 1)]
                lv[(w, f"{m} A")] = (Fraction(a[1], a[0]), 1000)
        for (w, name), (v, grid) in sorted(lv.items()):
            if (v * grid).denominator == 1:
                fails.append(f"{'baseline round' if w == 'baseline' else 'round'} {name} {w}")
        mt["agg"] = {f"{k[0]}|{k[1]}|{k[2]}": v for k, v in sorted(agg.items())}
        return mt, fails

    # ---------------------------------------------------------------- L2 pipeline
    def sk_lot_plan(self):
        """Seal-kit lots per kit (AS-STD: SK-118, AS-HPX: SK-162) in receipt order.

        `avail` is when a lot can be kitted; `first` is the design switch point used to size the lot quantities (pass 1
        of the kitting simulation). Night-tail windows: from `start`, day shifts stop taking the old lot once their
        allotment is used, while the night shift keeps kitting from it until it is used up.
        """
        std = [
            {"key": "SK0", "sup": USUAL_SK, "received": date(2026, 8, 27), "first": (date(2026, 9, 7), "S1"), "qc": "accepted"},
            {"key": "SK1", "sup": ALT_SK, "received": date(2026, 9, 14), "first": (date(2026, 9, 16), "S1"), "qc": "accepted"},
            {"key": "SK2", "sup": USUAL_SK, "received": date(2026, 9, 23), "first": (date(2026, 9, 25), "S1"), "qc": "accepted"},
            {"key": "SK3", "sup": USUAL_SK, "received": date(2026, 10, 1), "first": (date(2026, 10, 6), "S1"), "qc": "conditional"},
            {"key": "SK4", "sup": USUAL_SK, "received": date(2026, 10, 13), "first": (date(2026, 10, 15), "S1"), "qc": "accepted"},
            {"key": "SK5", "sup": USUAL_SK, "received": date(2026, 10, 22), "first": (date(2026, 10, 26), "S1"), "qc": "accepted",
             "promised": date(2026, 10, 20)},
            {"key": "SK6", "sup": USUAL_SK, "received": date(2026, 11, 2), "first": (date(2026, 11, 5), "S1"), "qc": "accepted"},
        ]
        hpx = [
            {"key": "HX0", "sup": USUAL_SK, "received": date(2026, 8, 25), "first": (date(2026, 9, 7), "S1"), "qc": "accepted"},
            {"key": "HX1", "sup": USUAL_SK, "received": date(2026, 9, 29), "first": (date(2026, 10, 2), "S1"), "qc": "accepted"},
            {"key": "HX2", "sup": USUAL_SK, "received": date(2026, 10, 27), "first": (date(2026, 10, 29), "S1"), "qc": "accepted"},
            {"key": "HX3", "sup": USUAL_SK, "received": date(2026, 11, 5),
             "first": F3_STOCKOUT if self.fx else (date(2026, 11, 18), "S1"), "qc": "accepted"},
        ]
        self.sk_windows = [{"start": (date(2026, 10, 26), "S1"), "old": "SK4", "new": "SK5", "day_allot": 0,
                            "night_end": date(2026, 10, 28), "day_end": None}]
        if self.fx:
            std.append({"key": "HOT", "sup": ALT_SK, "received": date(2026, 11, 17), "avail": F3_RELEASE,
                        "first": F3_RELEASE, "qc": "conditional", "po": date(2026, 11, 13), "promised": date(2026, 11, 17)})
            std.append({"key": "SK7", "sup": USUAL_SK, "received": date(2026, 11, 19), "first": (date(2026, 11, 19), "S2"),
                        "qc": "accepted", "po": date(2026, 10, 22), "promised": date(2026, 11, 12)})
            self.sk_windows.append({"start": F3_RELEASE, "old": "HOT", "new": "SK7", "day_allot": None,
                                    "night_end": date(2026, 11, 25), "day_end": (date(2026, 11, 19), "S2")})
        else:
            std.append({"key": "SK7", "sup": USUAL_SK, "received": date(2026, 11, 12), "first": (date(2026, 11, 16), "S1"),
                        "qc": "accepted", "po": date(2026, 10, 22), "promised": date(2026, 11, 12)})
        plan = {"AS-STD": std, "AS-HPX": hpx}
        for sku, lots in plan.items():
            for p in lots:
                p["sku"], p["material"] = sku, KIT_OF[sku]
                p.setdefault("avail", (p["received"], "S1"))
        return plan

    def sk_design_lot(self, sku, d, s):
        """Pass-1 kitting rule (design switch points), used only to size lot quantities."""
        k = (d, SI[s])
        if sku == "AS-STD":
            for w in self.sk_windows:
                if k >= skey(w["start"]):
                    if s == "S3" and d <= w["night_end"]:
                        return w["old"]
                    if s != "S3" and w["day_end"] is not None and k <= skey(w["day_end"]):
                        return w["old"]
        olds = {w["old"] for w in self.sk_windows if w["old"] == "HOT"}
        cur = None
        for p in self.sk_plan[sku]:
            if p["key"] in olds:
                continue
            if skey(p["first"]) <= k:
                cur = p["key"]
        return cur

    def size_kit_lots(self, runs201):
        """Lot quantities from the design kitting rule. Lots are multiples of 25; FIFO consumption (pass 2) then uses
        any remainder of a lot at the start of the next lot's period."""
        use, use_s3, use_day = {}, {}, {}
        last = {}
        for d, s in SLOTS:
            for ru in runs201[(d, s)]:
                lk = self.sk_design_lot(ru["sku"], d, s)
                use[lk] = use.get(lk, 0) + ru["produced"]
                if s == "S3":
                    use_s3[lk] = use_s3.get(lk, 0) + ru["produced"]
                else:
                    use_day[lk] = use_day.get(lk, 0) + ru["produced"]
                last[lk] = (d, SI[s])
        rq = self.R("skqty")
        for sku, lots in self.sk_plan.items():
            for i, p in enumerate(lots):
                u = use.get(p["key"], 0)
                if p["key"] == "HOT":
                    # day shifts take the hot lot until the usual lot is in (design: to Nov 19 S2); the night shift
                    # keeps it until it is used up, which sets the lot size for the target S3 share
                    allot = use_day.get("HOT", 0)
                    for w in self.sk_windows:
                        if w["old"] == "HOT":
                            w["day_allot"] = allot
                    u3 = use_s3.get("HOT", 0)
                    if not F4_S3_SHARE_BAND[0] + 0.005 <= u3 / (u3 + allot) <= F4_S3_SHARE_BAND[1] - 0.005:
                        u3 = allot * F4_S3_SHARE_TARGET / (1 - F4_S3_SHARE_TARGET)
                    p["qty"] = 25 * int((u3 + allot) // 25)
                elif p["key"] == "SK7":
                    p["qty"] = max(2400, 25 * math.ceil((u + 300) / 25))
                elif i == len(lots) - 1:
                    p["qty"] = max(1000, 25 * math.ceil((u + rq.randint(150, 300)) / 25))
                else:
                    q = 25 * math.ceil(u / 25)
                    nxt = lots[i + 1]
                    if 1 <= q - u <= 9 and q > 25 and skey(nxt["avail"]) <= last.get(p["key"], (D_LAST, 2)):
                        q -= 25
                    p["qty"] = q

    def assign_kits(self, runs201):
        """Pass 2: FIFO kitting with the night-tail windows. A run that spans two lots is split into one run per lot."""
        rem = {p["key"]: p["qty"] for lots in self.sk_plan.values() for p in lots}
        day_used = {}
        self.sk_notes = []
        noted = set()
        out = {}
        for d, s in SLOTS:
            k = (d, SI[s])
            new = []
            for ru in runs201[(d, s)]:
                sku = ru["sku"]
                avail = [p for p in self.sk_plan[sku] if rem[p["key"]] > 0 and skey(p["avail"]) <= k]

                def blocked(p):
                    for w in self.sk_windows:
                        if p["key"] == w["old"] and s != "S3" and k >= skey(w["start"]) \
                                and day_used.get(w["old"], 0) >= w["day_allot"]:
                            return True
                    return False

                cands = [p for p in avail if not blocked(p)] or avail
                need = ru["produced"]
                alloc = []
                caps = {w["old"]: w["day_allot"] - day_used.get(w["old"], 0) for w in self.sk_windows
                        if s != "S3" and k >= skey(w["start"])}
                for p in cands:
                    take = min(need, rem[p["key"]])
                    if p["key"] in caps and p is not cands[-1]:
                        take = min(take, max(0, caps[p["key"]]))
                    if take > 0:
                        alloc.append([p["key"], take])
                        rem[p["key"]] -= take
                        need -= take
                        if s != "S3":
                            day_used[p["key"]] = day_used.get(p["key"], 0) + take
                    if need == 0:
                        break
                if need > 0:
                    raise RuntimeError(f"no seal kits for M201 {d} {s} {sku}")
                if not alloc:
                    alloc = [[cands[0]["key"], 0]]
                # a day shift kitted from the new lot while the old one is still in use on nights: stores records it
                for w in self.sk_windows:
                    if s != "S3" and w["old"] not in noted and k >= skey(w["start"]) and rem.get(w["old"], 0) > 0 \
                            and any(lk == w["new"] for lk, _ in alloc):
                        noted.add(w["old"])
                        self.sk_notes.append((d, s, w["old"], w["new"]))
                subs = None
                if len(alloc) > 1:
                    try:
                        subs = self.split_run(ru, alloc, IDEAL[("M201", sku)])
                    except Infeasible:
                        # run too short to split: kit it from one lot that can cover it; the rest stays in stores
                        for lk, n in alloc:
                            rem[lk] += n
                            if s != "S3":
                                day_used[lk] -= n
                        one = [p for p in cands if rem[p["key"]] >= ru["produced"]]
                        if not one:
                            raise RuntimeError(f"no single seal-kit lot for M201 {d} {s}")
                        lk = one[-1]["key"]
                        rem[lk] -= ru["produced"]
                        if s != "S3":
                            day_used[lk] = day_used.get(lk, 0) + ru["produced"]
                        alloc = [[lk, ru["produced"]]]
                if subs is None:
                    ru["lot_key"] = alloc[0][0]
                    new.append(ru)
                else:
                    sc = apportion_capped(ru["scrap"], [x["produced"] for x in subs], [x["produced"] for x in subs]) \
                        if ru["scrap"] else [0] * len(subs)
                    for x, c in zip(subs, sc):
                        x["scrap"] = c
                        x["good"] = x["produced"] - c
                    new.extend(subs)
            out[(d, s)] = new
        self.sk_remaining = rem
        return out

    def episode_override(self, sched):
        """F3 (effects on): SK-118 runs out on Nov 13 S2; planning moves M201 onto AS-HPX (own kit SK-162) until the
        expedited SK-118 lot is released on Nov 17 S2, then catches up on AS-STD to the end of Nov 25 S3."""
        r = self.R("episode")
        for i, (d, s, a) in enumerate(self.machine_slots("M201")):
            k = (d, SI[s])
            if k == skey(F3_STOCKOUT):
                x = r.randint(170, 215)
                sched[i] = [["AS-STD", x], ["AS-HPX", a - x]]
            elif skey(F3_STOCKOUT) < k < skey(F3_RELEASE):
                sched[i] = [["AS-HPX", a]]
            elif k == skey(F3_RELEASE):
                y = r.randint(120, 160)
                sched[i] = [["AS-HPX", y], ["AS-STD", a - y]]
            elif skey(F3_RELEASE) < k <= skey(CATCHUP_END):
                sched[i] = [["AS-STD", a]]
        return sched

    def f3_incidents(self):
        base = [(date(2026, 11, 13), "S2", [37]), (date(2026, 11, 13), "S3", [52, 31]),
                (date(2026, 11, 16), "S1", [88, 41]), (date(2026, 11, 16), "S2", [167]),
                (date(2026, 11, 16), "S3", [124, 63]), (date(2026, 11, 17), "S1", [171, 22]),
                (date(2026, 11, 17), "S2", [96])]
        r = self.R("f3")
        out = {}
        for d, s, durs in base:
            out[(d, s)] = [self._inc("M201", d, s, "MAT-WAIT", max(4, int(round(x * r.uniform(0.94, 1.06)))), "f3")
                           for x in durs]
        return out

    def build_l2(self):
        self.sk_plan = self.sk_lot_plan()
        s201 = self.schedule_single("M201", L2_SHARES, 2.3, "L2")
        if self.fx:
            s201 = self.episode_override(s201)
        s202 = self.mirror("M201", "M202", s201, "L2")
        runs201 = self.make_runs("M201", s201)
        runs202 = self.make_runs("M202", s202)
        ext201 = self.cal_incidents("M201")
        if self.fx:
            for k, lst in self.f3_incidents().items():
                ext201.setdefault(k, []).extend(lst)
        self.layout_machine("M201", runs201, ext201)
        self.layout_machine("M202", runs202, self.cal_incidents("M202"))
        # M201 production, then seal-kit lots (pass 1 sizes the lots, pass 2 kits FIFO and splits runs at lot ends)
        flat201 = [ru for d, s in SLOTS for ru in runs201[(d, s)]]
        for k, ru in enumerate(flat201):
            self.simple_production(ru, k)
        self.size_kit_lots(runs201)
        runs201 = self.assign_kits(runs201)
        flat201 = [ru for d, s in SLOTS for ru in runs201[(d, s)]]
        # M202 flow with lot lineage: the shift's own M201 output first, then the oldest assemblies on the rack
        order_idx = {p["key"]: i for lots in self.sk_plan.values() for i, p in enumerate(lots)}
        buf = {}
        final202 = {}
        k202 = 0
        self.l2_short = 0
        for d, s in SLOTS:
            paired = {}
            for ru in runs201[(d, s)]:
                key = (ru["sku"], ru["lot_key"])
                buf[key] = buf.get(key, 0) + ru["good"]
                paired.setdefault(ru["sku"], [])
                if ru["lot_key"] not in paired[ru["sku"]]:
                    paired[ru["sku"]].append(ru["lot_key"])
            new_runs = []
            for ru in runs202[(d, s)]:
                perf = self.run_perf(ru, k202)
                k202 += 1
                ideal = IDEAL[("M202", ru["sku"])]
                rr = self.R("cap202", d, s, ru["off"])
                cap = min(int(ru["run_min"] // ideal), sround(rr, ru["run_min"] * perf / ideal))
                alloc = []
                need = cap
                mine = list(reversed(paired.get(ru["sku"], [])))
                others = sorted([lk for (sk, lk), v in buf.items() if sk == ru["sku"] and lk not in mine and v > 0],
                                key=lambda lk: order_idx[lk])
                for lk in mine + others:
                    if need <= 0:
                        break
                    take = min(need, buf.get((ru["sku"], lk), 0))
                    if take > 0:
                        alloc.append([lk, take])
                        buf[(ru["sku"], lk)] -= take
                        need -= take
                if need > 0:
                    self.l2_short += need
                    self.log.append(f"M202 short {need} units on {d} {s}")
                if not alloc:
                    alloc = [[(mine + others + [self.sk_plan[ru["sku"]][0]["key"]])[0], 0]]
                while True:
                    try:
                        new_runs.extend(self.split_run(ru, alloc, ideal))
                        break
                    except Infeasible:
                        # too short to test several lots: the last lot's assemblies stay on the rack
                        lk, n = alloc.pop()
                        buf[(ru["sku"], lk)] += n
            final202[(d, s)] = new_runs
        self.buffer_end = {f"{k[0]}|{k[1]}": v for k, v in sorted(buf.items()) if v}
        flat202 = [ru for d, s in SLOTS for ru in final202[(d, s)]]
        self.m202_scrap(flat202)
        self.runs201, self.runs202 = runs201, final202
        return flat201, flat202

    def split_run(self, ru, alloc, ideal):
        alloc = [a for a in alloc if a[1] > 0] or alloc[:1]
        total_units = sum(a[1] for a in alloc)
        if len(alloc) == 1:
            ru["lot_key"] = alloc[0][0]
            ru["produced"] = alloc[0][1]
            return [ru]
        rm = ru["run_min"]
        cuts = []
        cum = 0
        for lk, u in alloc[:-1]:
            cum += u
            c = int(round(rm * cum / total_units))
            cuts.append(c)
        # production intervals on the clock
        intervals = []
        t = ru["off"]
        for it in sorted(ru["items"], key=lambda x: x["off"]):
            if it["off"] > t:
                intervals.append((t, it["off"]))
            t = it["off"] + it["dur"]
        if ru["off"] + ru["planned"] > t:
            intervals.append((t, ru["off"] + ru["planned"]))

        def clock_at(pm):
            acc = 0
            for a, b in intervals:
                if acc + (b - a) >= pm:
                    return a + (pm - acc)
                acc += b - a
            return intervals[-1][1]

        def feasible(cs):
            bounds = [0] + cs + [rm]
            for (lk, u), lo, hi in zip(alloc, bounds[:-1], bounds[1:]):
                if hi - lo < MIN_PROD or u > int((hi - lo) // ideal):
                    return False
            return True

        for _ in range(200):
            if feasible(cuts):
                break
            for i in range(len(cuts)):
                lo = cuts[i - 1] if i else 0
                if cuts[i] - lo < MIN_PROD or alloc[i][1] > int((cuts[i] - lo) // ideal):
                    cuts[i] += 1
                hi = cuts[i + 1] if i + 1 < len(cuts) else rm
                if hi - cuts[i] < MIN_PROD or alloc[i + 1][1] > int((hi - cuts[i]) // ideal):
                    cuts[i] -= 1
        if not feasible(cuts):
            raise Infeasible("cannot split run by lot")
        clocks = [clock_at(c) for c in cuts]
        bounds = [ru["off"]] + clocks + [ru["off"] + ru["planned"]]
        pm_bounds = [0] + cuts + [rm]
        out = []
        for j, (lk, u) in enumerate(alloc):
            a, b = bounds[j], bounds[j + 1]
            sub = dict(ru)
            sub["off"] = a
            sub["planned"] = b - a
            sub["co"] = ru["co"] if j == 0 else 0
            sub["items"] = [it for it in ru["items"] if a <= it["off"] < b]
            sub["run_min"] = pm_bounds[j + 1] - pm_bounds[j]
            sub["lot_key"] = lk
            sub["produced"] = u
            sub["ss"] = sround(self.R("ssplit", ru["m"], ru["d"], ru["s"], a), ru["ss"] * sub["run_min"] / rm) if j < len(alloc) - 1 else None
            out.append(sub)
        used = sum(x["ss"] for x in out[:-1])
        out[-1]["ss"] = max(0, ru["ss"] - used)
        for sub in out:
            if sub["planned"] - sum(it["dur"] for it in sub["items"]) != sub["run_min"]:
                raise RuntimeError("split accounting error")
        return out

    def simple_production(self, ru, k):
        perf = self.run_perf(ru, k)
        ideal = IDEAL[(ru["m"], ru["sku"])]
        r = self.R("prod", ru["m"], ru["d"], ru["s"], k)
        ru["produced"] = min(int(ru["run_min"] // ideal), sround(r, ru["run_min"] * perf / ideal))
        q = BASE_SCRAP[(ru["m"], ru["sku"])] * math.exp(r.gauss(0, 0.15))
        ru["scrap"] = r.binomialvariate(ru["produced"], min(0.5, q)) if ru["produced"] else 0
        ru["good"] = ru["produced"] - ru["scrap"]

    def m202_scrap(self, flat):
        """M202 rejects. Other lots: per-run binomial draws. Hot lot (effects on): one common reject rate for the lot;
        its total is a hard target and is spread over all hot-lot runs by a multinomial draw (G6), so the shift rates
        carry natural binomial noise. Redrawn only if the F4 shape (bands below) does not hold."""
        for attempt in range(400):
            r = self.R("m202scrap", attempt)
            hot = []
            for ru in flat:
                if ru["lot_key"] == "HOT":
                    hot.append(ru)
                    continue
                # baseline draws do not depend on the current-window attempt
                rr = r if ru["d"] >= CUR_START else self.R("m202scrapB", ru["d"], ru["s"], ru["off"], ru["lot_key"])
                q = BASE_SCRAP[("M202", ru["sku"])] * math.exp(rr.gauss(0, 0.12))
                ru["scrap"] = rr.binomialvariate(ru["produced"], q) if ru["produced"] else 0
            self.f4_targets = {}
            if hot:
                units = sum(ru["produced"] for ru in hot)
                rate = r.uniform(*F4_RATE_RANGE)
                tot = int(round(units * rate))
                alloc = multinomial(r, tot, [ru["produced"] for ru in hot])
                for ru, a in zip(hot, alloc):
                    ru["scrap"] = min(a, ru["produced"])
                self.f4_targets = {"units": units, "rejects": sum(ru["scrap"] for ru in hot), "rate_design": rate}
            for ru in flat:
                ru["good"] = ru["produced"] - ru["scrap"]
            if not self.fx:
                return
            ok, why = self.f4_ok(flat)
            if ok:
                self.f4_attempt = attempt
                return
            self.log.append(f"F4 attempt {attempt}: {why}")
        raise RuntimeError("F4 constraints not met")

    def f4_ok(self, flat):
        cur = [ru for ru in flat if ru["d"] >= CUR_START]
        hot = [ru for ru in cur if ru["lot_key"] == "HOT"]
        oth = [ru for ru in cur if ru["lot_key"] != "HOT"]
        op = lambda x: self.op_assign[(x["m"], x["d"], x["s"])]

        def rate(lst):
            p = sum(x["produced"] for x in lst)
            return sum(x["scrap"] for x in lst) / p if p else 0

        sh = {s: [x for x in hot if x["s"] == s] for s in SHIFTS}
        for s in SHIFTS:
            if not F4_SHIFT_BAND[0] <= rate(sh[s]) <= F4_SHIFT_BAND[1]:
                return False, f"hot {s} {rate(sh[s]):.4f}"
        if not 0.09 <= rate(hot) <= 0.10:
            return False, f"hot {rate(hot):.4f}"
        if chi2_homogeneity_p([(sum(x["scrap"] for x in v), sum(x["produced"] for x in v)) for v in sh.values()]) > 0.99:
            return False, "hot shift rates too uniform"
        ops = {}
        for x in hot:
            ops.setdefault(op(x), []).append(x)
        for o, v in ops.items():
            if sum(x["produced"] for x in v) >= 50 and not 0.05 <= rate(v) <= 0.15:
                return False, f"hot {o} {rate(v):.4f}"
        if not 0.015 <= rate(oth) <= 0.020:
            return False, f"other lots {rate(oth):.4f}"
        if not 0.013 <= rate([x for x in oth if op(x) == "OP-207"]) <= 0.022:
            return False, "OP-207 other lots"
        by_shift = {s: rate([x for x in cur if x["s"] == s]) for s in SHIFTS}
        if max(by_shift, key=by_shift.get) != "S3":
            return False, "S3 not worst"
        by_op = {}
        for x in cur:
            by_op.setdefault(op(x), []).append(x)
        if max(by_op, key=lambda o: rate(by_op[o])) != "OP-207":
            return False, "OP-207 not worst"
        s3_units = sum(x["produced"] for x in sh["S3"])
        share = s3_units / sum(x["produced"] for x in hot)
        non_s3 = [x for x in hot if x["s"] != "S3"]
        if not (F4_S3_SHARE_BAND[0] <= share <= F4_S3_SHARE_BAND[1] and len(non_s3) >= 3
                and sum(x["produced"] for x in non_s3) >= 150):
            raise RuntimeError(f"hot-lot shift pattern off design: S3 share {share:.4f}, non-S3 runs {len(non_s3)}")
        if not any(op(x) != "OP-207" for x in sh["S3"]):
            raise RuntimeError("no hot-lot S3 shift worked by a relief operator")
        return True, ""

    # ---------------------------------------------------------------- L3 pipeline
    def build_l3(self):
        """M301 coats; coated parts cure and cool on racks; M302 packs from the racks. M302's capacity net of its routine
        waits for cured parts is slightly above M301's good output (G4), so the rack stock drifts slowly; M302 never
        packs more than the racks hold (unit conservation), and the rack never exceeds its capacity."""
        s301 = self.schedule_single("M301", L3_SHARES, 2.3, "L3")
        s302 = self.mirror("M301", "M302", s301, "L3")
        runs301 = self.make_runs("M301", s301)
        runs302 = self.make_runs("M302", s302)
        self.layout_machine("M301", runs301, self.cal_incidents("M301"))
        self.layout_machine("M302", runs302, {})
        flat301 = [ru for d, s in SLOTS for ru in runs301[(d, s)]]
        flat302 = [ru for d, s in SLOTS for ru in runs302[(d, s)]]
        for k, ru in enumerate(flat301):
            self.simple_production(ru, k)
        kidx = {id(ru): k for k, ru in enumerate(flat302)}
        wip = L3_RACK_OPEN
        path = []
        self.l3_starved = 0
        for d, s in SLOTS:
            wip += sum(ru["good"] for ru in runs301[(d, s)])
            for ru in runs302[(d, s)]:
                self.simple_production(ru, kidx[id(ru)])
                if ru["produced"] > wip:
                    self.l3_starved += ru["produced"] - wip
                    self.log.append(f"M302 starved {ru['produced'] - wip} units on {d} {s}")
                    ru["produced"] = wip
                    ru["scrap"] = min(ru["scrap"], ru["produced"])
                    ru["good"] = ru["produced"] - ru["scrap"]
                wip -= ru["produced"]
            path.append(((d, s), wip))
        self.l3_path = path
        if max(v for _, v in path) > L3_RACK_CAP:
            self.log.append(f"L3 rack above capacity: max {max(v for _, v in path)}")
        self.runs301, self.runs302 = runs301, runs302
        return flat301, flat302

    # ---------------------------------------------------------------- materials and receipts
    def build_materials(self, runs_all):
        r = self.R("materials")
        self.receipts = []  # dicts: key, material, supplier, po, promised, received, qty, uom, qc

        def add_receipt(key, mat, sup, received, qty, qc, po=None, promised=None, rr=None):
            rr = rr or r
            if po is None:
                po = received - timedelta(days=rr.randint(14, 30))
                while not is_weekday(po):
                    po -= timedelta(days=1)
            if promised is None:
                u = rr.random()
                if u < 0.72:
                    promised = received
                elif u < 0.86:
                    promised = step_workdays(received, -rr.randint(1, 4))
                else:
                    promised = step_workdays(received, rr.randint(1, 3))
            self.receipts.append({"key": key, "material": mat, "supplier": sup, "po": po, "promised": promised,
                                  "received": received, "qty": qty, "uom": MATERIALS[mat][2], "qc": qc})

        # FIFO lots for L1 blanks, L3 powder and cartons
        qc_over = {("BLK-HPX", 3): "conditional", ("PWD-5010", 2): "conditional", ("CTN-40", 1): "conditional"}
        reject_before = {("BLK-MED", 2)}
        streams = {
            "BLK-STD": [ru for ru in runs_all if ru["sku"] == "VB-STD"],
            "BLK-MED": [ru for ru in runs_all if ru["sku"] == "VB-MED"],
            "BLK-HPX": [ru for ru in runs_all if ru["sku"] == "VB-HPX"],
            "PWD-5010": [ru for ru in runs_all if ru["m"] == "M301"],
            "CTN-40": [ru for ru in runs_all if ru["m"] == "M302"],
        }
        for mat, lst in streams.items():
            lst = sorted(lst, key=lambda x: (x["d"], SHIFTS.index(x["s"]), x["m"], x["off"]))
            sup, nominal, uom = MATERIALS[mat]
            rm = self.R("fifo", mat)
            cur, rem, n = None, 0.0, 0
            last_recv = date(2026, 8, 1)
            for ru in lst:
                use = ru["produced"] * POWDER_KG[ru["sku"]] if mat == "PWD-5010" else ru["produced"]
                if cur is None or use > rem:
                    n += 1
                    qty = int(round(nominal * rm.uniform(0.9, 1.1) / (10 if uom == "kg" else 50))) * (10 if uom == "kg" else 50)
                    recv = step_workdays(ru["d"], -rm.randint(1, 6))
                    recv = max(recv, last_recv)
                    if (mat, n) in reject_before:
                        rj = step_workdays(recv, -2)
                        add_receipt(f"{mat}-R{n}", mat, sup, rj, qty, "rejected", rr=rm)
                    cur = f"{mat}-{n}"
                    add_receipt(cur, mat, sup, recv, qty, qc_over.get((mat, n), "accepted"), rr=rm)
                    last_recv = recv
                    rem = qty
                ru["lot_key"] = cur
                rem -= use
        # seal-kit lots: quantities sized by the kitting simulation of build_l2
        usage = {}
        for ru in runs_all:
            if ru["m"] == "M201":
                usage[ru["lot_key"]] = usage.get(ru["lot_key"], 0) + ru["produced"]
        rs = self.R("sk")
        self.sk_usage = usage
        for sku, lots in self.sk_plan.items():
            for p in lots:
                if usage.get(p["key"], 0) > p["qty"]:
                    raise RuntimeError(f"seal-kit lot {p['key']} overused")
                add_receipt(p["key"], p["material"], p["sup"], p["received"], p["qty"], p["qc"], po=p.get("po"),
                            promised=p.get("promised"), rr=rs)
        # receipts not consumed on runs
        ro = self.R("otherrcpt")
        for d0 in (date(2026, 8, 31), date(2026, 9, 21), date(2026, 10, 12), date(2026, 11, 4), date(2026, 11, 23)):
            qc = "conditional" if d0 == date(2026, 11, 4) else "accepted"
            add_receipt(f"FST-{d0}", "FST-210", "SUP-109", d0, 3000, qc, rr=ro)
        ins = [date(2026, 9, 2), date(2026, 9, 24), date(2026, 10, 15)]
        add_receipt("INS-R", "INS-C25", "SUP-115", date(2026, 10, 7), 200, "rejected", rr=ro)
        if self.fx:
            for d0 in ins:
                add_receipt(f"INS-{d0}", "INS-C25", "SUP-115", d0, 200, "accepted", rr=ro)
            for d0 in (date(2026, 10, 28), date(2026, 11, 18)):
                add_receipt(f"INS31-{d0}", "INS-C31", "SUP-115", d0, 200, "accepted", rr=ro)
        else:
            for d0 in ins + [date(2026, 11, 5), date(2026, 11, 25)]:
                add_receipt(f"INS-{d0}", "INS-C25", "SUP-115", d0, 200, "accepted", rr=ro)
        # ids in receipt order
        self.receipts.sort(key=lambda x: (x["received"], x["material"], x["key"]))
        self.lot_id = {}
        num = 40117
        for rc in self.receipts:
            num += ro.randint(1, 3)
            rc["id"] = f"LT-{num:05d}"
            self.lot_id[rc["key"]] = rc["id"]
        for ru in runs_all:
            ru["lot"] = self.lot_id[ru["lot_key"]]

    # ---------------------------------------------------------------- orders
    def build_orders(self, runs_all):
        r = self.R("orders")
        self.orders = []
        streams = {}
        for sku in [p[0] for p in PRODUCTS]:
            line = sku_line(sku)
            if line == "L1":
                final = [ru for ru in runs_all if ru["sku"] == sku]
                upstream = []
            elif line == "L2":
                final = [ru for ru in runs_all if ru["sku"] == sku and ru["m"] == "M202"]
                upstream = [ru for ru in runs_all if ru["sku"] == sku and ru["m"] == "M201"]
            else:
                final = [ru for ru in runs_all if ru["sku"] == sku and ru["m"] == "M302"]
                upstream = [ru for ru in runs_all if ru["sku"] == sku and ru["m"] == "M301"]
            key = lambda x: (x["d"], SHIFTS.index(x["s"]), x["m"], x["off"])
            streams[sku] = (sorted(final, key=key), sorted(upstream, key=key))
        n_weeks = 12
        for sku, (final, upstream) in streams.items():
            tot = max(sum(x["good"] for x in final), sum(x["good"] for x in upstream))
            per_week = 2 if sku in ("VB-STD", "AS-STD", "PK-STD") else 1
            if sku == "VB-HPX":
                base_tot = sum(x["good"] for x in final if x["d"] < MIX_ONSET)
                mean = base_tot / (8 * per_week)
            else:
                mean = tot / (n_weeks * per_week)
            chunks = []
            acc = 0
            tender_queue = [520, 470, 560] if (self.fx and sku == "VB-HPX") else []
            while acc < tot + mean * 1.5:
                d_here = date_at(final, acc)
                after = d_here is not None and d_here >= MIX_ONSET
                if tender_queue and after and (not chunks or not chunks[-1]["tender"]):
                    chunks.append({"size": tender_queue.pop(0), "tender": True})
                else:
                    size = max(20, int(round(lognorm_mean(r, mean, 0.33) / 10)) * 10)
                    chunks.append({"size": size, "tender": False})
                acc += chunks[-1]["size"]
            while tender_queue:
                chunks.append({"size": tender_queue.pop(0), "tender": True})
            # boundaries
            bounds = []
            c = 0
            for ch in chunks:
                bounds.append((c, c + ch["size"]))
                c += ch["size"]
            first_date = [None] * len(chunks)
            for stream in (final, upstream):
                cum = 0
                for ru in stream:
                    mid = cum + ru["good"] / 2.0
                    cum += ru["good"]
                    j = 0
                    while j < len(bounds) - 1 and mid >= bounds[j][1]:
                        j += 1
                    ru["_order_idx"] = j
                    if first_date[j] is None or ru["d"] < first_date[j]:
                        first_date[j] = ru["d"]
            for j, ch in enumerate(chunks):
                fd = first_date[j] or (D_LAST + timedelta(days=r.randint(3, 20)))
                if ch["tender"]:
                    t_i = sum(1 for x in chunks[:j] if x["tender"])
                    od = (date(2026, 10, 14), date(2026, 10, 15), date(2026, 10, 16))[t_i]
                    due = (date(2026, 12, 4), date(2026, 12, 18), date(2027, 1, 15))[t_i]
                    cust = TENDER_CUSTOMER
                else:
                    od = fd - timedelta(days=r.randint(8, 25))
                    while not is_weekday(od):
                        od -= timedelta(days=1)
                    due = od + timedelta(days=r.randint(21, 42))
                    cust = wchoice(r, SKU_CUSTOMERS[sku])
                    if od > D_LAST - timedelta(days=2):
                        od = D_LAST - timedelta(days=r.randint(3, 9))
                        while not is_weekday(od):
                            od -= timedelta(days=1)
                ch.update({"order_date": od, "due": due, "cust": cust, "sku": sku})
            for ru in final + upstream:
                ru["_order"] = chunks[ru["_order_idx"]]
            self.orders.extend(chunks)
        self.orders.sort(key=lambda x: (x["order_date"], x["sku"], x["size"]))
        num = 24100
        for o in self.orders:
            num += r.randint(1, 4)
            o["id"] = f"SO-{num:05d}"
        for ru in runs_all:
            ru["order"] = ru["_order"]["id"]
            if ru["_order"]["order_date"] > ru["d"]:
                raise RuntimeError("order dated after run")

    # ---------------------------------------------------------------- main assembly
    def run(self):
        self.build_operators()
        self.draw_background()
        self.build_ar()
        l1 = self.build_l1()
        flat201, flat202 = self.build_l2()
        flat301, flat302 = self.build_l3()
        runs_all = l1["flat"]["M101"] + l1["flat"]["M102"] + flat201 + flat202 + flat301 + flat302
        self.l1 = l1
        self.build_materials(runs_all)
        self.build_orders(runs_all)
        tables = self.assemble(runs_all)
        return tables

    def assemble(self, runs_all):
        r = self.R("assemble")
        runs_all.sort(key=lambda x: (x["d"], SHIFTS.index(x["s"]), MIDS.index(x["m"]), x["off"]))
        for i, ru in enumerate(runs_all):
            ru["run_id"] = f"RN-{100001 + i}"
            ru["operator"] = self.op_assign[(ru["m"], ru["d"], ru["s"])]
        # events
        ev = []
        inc_seen = {}
        for ru in runs_all:
            st0 = shift_start(ru["d"], ru["s"])
            for it in ru["items"]:
                start = st0 + timedelta(minutes=it["off"])
                ev.append({"run": ru, "start": start, "dur": it["dur"], "kind": it["kind"], "inc": it["inc"],
                           "piece": it["piece"]})
        ev.sort(key=lambda e: (e["start"], MIDS.index(e["run"]["m"]), e["piece"]))
        inc_num = 500000
        for i, e in enumerate(ev):
            e["event_id"] = f"EV-{200001 + i}"
            key = id(e["inc"]) if e["inc"] is not None else ("co", e["event_id"])
            if key not in inc_seen:
                inc_num += 1
                inc_seen[key] = f"IN-{inc_num}"
            e["incident_id"] = inc_seen[key]
        # incident start times
        for e in ev:
            if e["inc"] is not None and e["piece"] == 0:
                e["inc"]["start"] = e["start"]
                e["inc"]["machine"] = e["run"]["m"]
        self.events = ev
        self.build_work_orders(r)
        self.build_event_notes()
        logbook = self.build_logbook(runs_all)
        rejects = self.build_rejects(runs_all)
        self.runs_all = runs_all
        return self.tables(runs_all, rejects, logbook)

    # ---------------------------------------------------------------- work orders
    def build_work_orders(self, r):
        wos = []
        incs = []
        seen = set()
        for e in self.events:
            inc = e["inc"]
            if inc is None or id(inc) in seen:
                continue
            seen.add(id(inc))
            incs.append(inc)
        rw = self.R("wo")
        for inc in incs:
            if inc["kind"] == "calib":
                continue
            if inc["kind"] in ("breakdown", "f2") and inc["code"].startswith("DT-") and inc["dur"] > 30:
                if inc["kind"] == "f2":
                    continue
                # F5 has no logged correlate: no corrective order is raised on M302 from its onset date
                no_wo = self.fx and inc["machine"] == "M302" and inc["d"] >= F5_ONSET
                if rw.random() < 0.45 and not no_wo:
                    sub = SUBSYSTEM[inc["code"]]
                    created = inc["start"] + timedelta(minutes=rw.randint(2, 15))
                    closed = inc["start"] + timedelta(minutes=inc["dur"]) + timedelta(hours=lognorm_mean(rw, 6.0, 1.1))
                    inc["pair"] = rw.choice(CM_TEXT[sub])
                    wos.append({"m": inc["machine"], "type": "CM", "sub": sub, "created": created, "closed": closed,
                                "desc": inc["pair"][0], "inc": [inc]})
            elif inc["kind"] == "minor" and inc["code"].startswith("DT-") and rw.random() < 0.012 \
                    and not (self.fx and inc["machine"] == "M302" and inc["d"] >= F5_ONSET):
                sub = SUBSYSTEM[inc["code"]]
                created = inc["start"] + timedelta(minutes=rw.randint(2, 15))
                closed = created + timedelta(hours=lognorm_mean(rw, 4.0, 0.9))
                inc["pair"] = rw.choice(CM_TEXT[sub])
                wos.append({"m": inc["machine"], "type": "CM", "sub": sub, "created": created, "closed": closed,
                            "desc": inc["pair"][0], "inc": [inc]})
        # late open background corrective orders
        for m, d0, sub in (("M101", date(2026, 11, 26), "chip_conveyor"), ("M301", date(2026, 11, 27), "booth_filter"),
                           ("M201", date(2026, 11, 25), "pneumatics")):
            created = datetime(d0.year, d0.month, d0.day, 10, 0) + timedelta(minutes=rw.randint(0, 300))
            wos.append({"m": m, "type": "CM", "sub": sub, "created": created,
                        "closed": EXTRACT_TS + timedelta(days=3), "desc": rw.choice(CM_TEXT[sub])[0] + ", follow-up booked",
                        "inc": [], "parts": True})
        # PM
        pm_text = {"cnc_centre": "monthly preventive maintenance: lubrication, axis backlash check, way covers",
                   "assembly_cell": "monthly preventive maintenance: press service, air system, guards",
                   "hydro_test_rig": "monthly preventive maintenance: pump service, hoses, fixture pads",
                   "powder_coat_line": "monthly preventive maintenance: booth, guns, conveyor chain, oven burners",
                   "pack_station": "monthly preventive maintenance: printer, conveyors, sensors"}
        for (m, d, s), mins in sorted(PM_MAP.items(), key=lambda x: (x[0][1], x[0][0])):
            st = shift_start(d, s)
            wos.append({"m": m, "type": "PM", "sub": "general", "created": st - timedelta(days=7, hours=-2),
                        "closed": st + timedelta(minutes=mins), "desc": pm_text[MTYPE[m]], "inc": [], "pm": (m, d, s)})
        # calibration
        for e in self.events:
            inc = e["inc"]
            if inc is not None and inc["kind"] == "calib" and e["piece"] == 0:
                prev_wd = step_workdays(inc["start"].date(), -1)
                wos.append({"m": inc["machine"], "type": "CAL", "sub": "metrology",
                            "created": datetime(prev_wd.year, prev_wd.month, prev_wd.day, 9, 0)
                            + timedelta(minutes=rw.randint(0, 360)),
                            "closed": inc["start"] + timedelta(minutes=inc["dur"]), "desc": inc["cal_text"], "inc": [inc]})
        # improvements
        imps = [("M301", datetime(2026, 9, 8, 9, 20), datetime(2026, 9, 18, 13, 5), "tooling", "new hanger jigs for PK parts"),
                ("M201", datetime(2026, 10, 1, 10, 40), datetime(2026, 10, 9, 15, 25), "fixture", "press fixture locating pins upgraded")]
        if self.fx:
            imps += [("M101", datetime(2026, 10, 26, 9, 10), datetime(2026, 11, 4, 5, 35), "tooling",
                      "new insert grade INS-C31 and revised feeds/speeds on all VB programs"),
                     ("M102", datetime(2026, 10, 26, 9, 15), datetime(2026, 11, 4, 5, 50), "tooling",
                      "new insert grade INS-C31 and revised feeds/speeds on all VB programs")]
        for m, c, cl, sub, text in imps:
            wos.append({"m": m, "type": "IMP", "sub": sub, "created": c, "closed": cl, "desc": text, "inc": []})
        if self.fx:
            wos.append({"m": "M102", "type": "CM", "sub": "coolant", "created": F2_WO_TS, "closed": None,
                        "desc": "repeated coolant low-pressure stops, pump and lines inspection, parts on order",
                        "inc": [], "f2": True, "parts": True})
        wos = self.cover_wo_texts(wos, incs)
        wos.sort(key=lambda w: (w["created"], w["m"]))
        num = 31200
        for w in wos:
            num += rw.randint(1, 5)
            w["id"] = f"WO-{num:05d}"
            if w["closed"] is not None and w["closed"] > EXTRACT_TS:
                w["closed"] = None
            w["status"] = "open" if w["closed"] is None else "closed"
            for inc in w["inc"]:
                inc["wo"] = w["id"]
            if w.get("f2"):
                self.f2_wo = w["id"]
                for e in self.events:
                    inc = e["inc"]
                    if inc is not None and inc["kind"] == "f2" and inc["start"] >= F2_WO_TS and inc["dur"] > 70 \
                            and e["piece"] == 0 and self.R("f2wo", e["event_id"]).random() < 0.45:
                        inc["wo"] = w["id"]
                        inc["pair"] = CM_TEXT["coolant"][0]
        self.wos = wos

    def cover_wo_texts(self, wos, incs):
        """A10/V4: every work-order description used inside a planted scope also occurs outside it.

        An inside corrective order whose description never occurs outside takes the other wording of its sub-fault if
        that one does. Failing that, a stop of the same sub-fault outside the scopes, on the same machine type and
        without an order yet, gets a corrective order with that description (orders are raised for some stops and
        not others, so this is an ordinary order). Failing that, the inside order is dropped.
        """
        ins = lambda m, ts: planted_scope(m, None, ts.date())
        outside = {note_template(w["desc"]) for w in wos if not ins(w["m"], w["created"])}
        used = {id(i) for w in wos for i in w["inc"]}
        keep = []
        for w in wos:
            if w["type"] != "CM" or not ins(w["m"], w["created"]) or note_template(w["desc"]) in outside:
                keep.append(w)
                continue
            rr = self.R("wocover", w["m"], w["created"].isoformat())
            if w["inc"] and not w.get("f2"):
                alts = [p for p in CM_TEXT[w["sub"]] if note_template(p[0]) in outside]
                if alts:
                    p = rr.choice(alts)
                    w["desc"] = p[0]
                    for i in w["inc"]:
                        i["pair"] = p
                    keep.append(w)
                    continue
            if w["inc"]:
                short = w["inc"][0]["pair"][1]
            else:
                short = next((p[1] for p in CM_TEXT[w["sub"]] if w["desc"].startswith(p[0])), CM_TEXT[w["sub"]][0][1])
            cands = []
            for i in incs:
                if id(i) in used or i["kind"] not in ("breakdown", "minor") or not i["code"].startswith("DT-") \
                        or SUBSYSTEM[i["code"]] != w["sub"] or MTYPE[i["machine"]] != MTYPE[w["m"]]:
                    continue
                created = i["start"] + timedelta(minutes=rr.randint(2, 15))
                if ins(i["machine"], i["start"]) or ins(i["machine"], created) or created > EXTRACT_TS - timedelta(days=7):
                    continue
                cands.append((i["dur"] <= 30, i["start"], i, created))
            cands.sort(key=lambda c: (c[0], c[1]))
            if cands:
                pool = [c for c in cands if c[0] == cands[0][0]]
                _, _, i, created = pool[rr.randrange(len(pool))]
                hours = lognorm_mean(rr, 6.0, 1.1) + (24 * rr.randint(2, 5) if "parts on order" in w["desc"] else 0)
                closed = i["start"] + timedelta(minutes=i["dur"]) + timedelta(hours=hours)
                i["pair"] = (w["desc"], short)
                used.add(id(i))
                keep.append({"m": i["machine"], "type": "CM", "sub": w["sub"], "created": created, "closed": closed,
                             "desc": w["desc"], "inc": [i]})
                outside.add(note_template(w["desc"]))
                keep.append(w)
                self.log.append(f"work order description also given to an outside stop: {w['desc']}")
            elif w.get("f2") or not w["inc"]:
                raise RuntimeError(f"no outside stop for work order description: {w['desc']}")
            else:
                for i in w["inc"]:
                    i.pop("pair", None)
                self.log.append(f"work order dropped (description only in planted scope): {w['desc']}")
        return keep

    # ---------------------------------------------------------------- notes
    def build_event_notes(self):
        """Short operator remarks. A stop and its work order (and any logbook entry) name the same sub-fault (G9)."""
        r = self.R("evnotes")
        short = {code: [p[1] for p in CM_TEXT[SUBSYSTEM[code]]] + SHORT_EXTRA.get(code, []) for code in SUBSYSTEM}
        short.update({
            "QC-HOLD": ["first-off hold", "QC audit hold", "gauge check"],
            "ORG-WAIT": ["waiting forklift", "operator at other cell", "crane busy"],
        })
        mats = {"M101": ["BLK-STD", "BLK-MED", "BLK-HPX"], "M102": ["BLK-STD", "BLK-MED", "BLK-HPX"],
                "M201": ["FST-210"], "M202": ["FST-210"], "M301": ["PWD-5010"], "M302": ["CTN-40"]}
        for e in self.events:
            ru = e["run"]
            if e["kind"] == "co":
                prev_sku = self._prev_sku(ru)
                e["note"] = f"{prev_sku} -> {ru['sku']}" if r.random() < 0.6 else ""
                continue
            inc = e["inc"]
            if e["piece"] != 0:
                e["note"] = ""
                continue
            if inc["kind"] == "calib":
                e["note"] = "calibration"
                continue
            if inc["code"] == "MAT-WAIT":
                if inc.get("mat") == "coated parts":
                    vs = ["waiting coated parts", "racks still cooling"]
                    e["note"] = r.choice(vs) if r.random() < 0.5 else ""
                    e["variants"], e["fam"] = vs, "ev|MAT|coated"
                    continue
                p = 0.85 if inc["kind"] == "f3" else 0.5
                mat = "SK-118" if inc["kind"] == "f3" else r.choice(mats[ru["m"]])
                inc["mat"] = mat
                e["note"] = (f"waiting {mat}" if r.random() < 0.5 else f"no {mat} at line") if r.random() < p else ""
                e["variants"], e["fam"] = [f"waiting {mat}", f"no {mat} at line"], f"ev|MAT|{mat}"
                continue
            if inc["code"].startswith("DT-") and (inc.get("pair") or inc["kind"] == "breakdown"):
                # one sub-fault per incident: from its work order, else drawn now (also used by the logbook)
                if not inc.get("pair"):
                    inc["pair"] = r.choice(CM_TEXT[SUBSYSTEM[inc["code"]]])
                p = 0.85 if inc.get("wo") else 0.75
                e["note"] = inc["pair"][1] if r.random() < p else ""
                e["variants"], e["fam"] = [inc["pair"][1]], f"ev|{inc['code']}|{inc['pair'][1]}"
                continue
            p = 0.75 if inc["dur"] > 30 else 0.35
            e["note"] = r.choice(short[inc["code"]]) if r.random() < p else ""
            e["variants"], e["fam"] = list(short[inc["code"]]), f"ev|{inc['code']}"

    def _prev_sku(self, ru):
        return ru.get("prev_sku") or "?"

    def build_logbook(self, runs_all):
        r = self.R("logbook")
        notes = []

        def add(d, s, line, m, role, text, routine=False, linked=False, variants=None, fam=None, keep=False):
            notes.append({"d": d, "s": s, "line": line, "m": m, "role": role, "text": text, "routine": routine,
                          "linked": linked, "variants": variants, "fam": fam, "keep": keep})

        routine = {
            "M101": ["coolant conc {c}%, topped up", "chip bins emptied, swarf skip swapped", "first-off {sku} measured on CMM, report filed",
                     "offsets adjusted on op{n} after first-off", "insert change T{n} at tool life", "5S round done at {m}"],
            "M201": ["first-off {sku} torque audit done, sheet filed", "kits staged for next shift: {k}", "5S round done at {m}",
                     "press guard interlock tested at start of shift"],
            "M202": ["hydro rig daily leak-check on master part done", "test log exported to QA share", "5S round done at {m}",
                     "WIP rack between M201 and M202 tidied"],
            "M301": ["booth cleaned at colour check", "oven profile logged, {t} C at zone 2", "cure rack area tidied, racks tagged by order",
                     "powder hopper refilled", "5S round done at {m}"],
            "M302": ["carton magazine reloaded", "printer ribbon changed", "barcode verifier cleaned", "5S round done at {m}",
                     "pallet wrap roll changed"],
        }
        routine["M102"] = routine["M101"]
        line_routine = ["safety walk {line}, {n} actions logged", "handover done, {n} pallets staged"]
        for d, s in SLOTS:
            for m in MIDS:
                rr = self.R("rout", m, d, s)
                if rr.random() < 0.085:
                    sku = rr.choice(LINE_SKUS[MLINE[m]])
                    tpl = rr.choice(routine[m])
                    fill = dict(c=f"{rr.uniform(5.8, 7.2):.1f}", sku=sku, n=rr.randint(10, 40), m=m, k=rr.randint(60, 140),
                                t=rr.randint(181, 189))
                    role = "operator" if rr.random() < 0.7 else "shift_lead"
                    add(d, s, MLINE[m], m, role, tpl.format(**fill), routine=True,
                        variants=[x.format(**fill) for x in routine[m]], fam=f"rout|{m}")
            for line in LINES:
                rr = self.R("lrout", line, d, s)
                if rr.random() < 0.05:
                    fill = dict(line=line, n=rr.randint(1, 6))
                    add(d, s, line, "", "shift_lead", rr.choice(line_routine).format(**fill),
                        variants=[x.format(**fill) for x in line_routine], fam=f"lrout|{line}")
        # weekly planning notes
        weeks = {}
        for ru in runs_all:
            if ru["m"] in ("M101", "M102", "M201", "M301"):
                wk = ru["d"].isocalendar()[1]
                weeks.setdefault((MLINE[ru["m"]], wk), {}).setdefault(ru["sku"], 0)
                weeks[(MLINE[ru["m"]], wk)][ru["sku"]] += ru["planned"]
        for (line, wk), mix in sorted(weeks.items()):
            monday = date.fromisocalendar(2026, wk, 1)
            d0 = monday if monday in WORKDAYS else [d for d in WORKDAYS if d.isocalendar()[1] == wk][0]
            tot = sum(mix.values())
            parts = " / ".join(f"{sku} {round(100 * mix.get(sku, 0) / tot)}%" for sku in LINE_SKUS[line])
            add(d0, "S1", line, "", "planner", f"wk{wk} plan {line}: {parts} of hours", keep=True)
        # event-linked notes
        cool_t = ["{m} coolant low-press alarm, reset and topped up, {dur} min", "{m} coolant flow low, nozzles and strainer cleared, {dur} min",
                  "{m} coolant press dropping again, maint called, {dur} min"]
        gen_t = ["{m} down {dur} min, {what}", "{m} stopped {dur} min: {what}, maint attended"]
        for e in self.events:
            inc = e["inc"]
            if inc is None or e["piece"] != 0:
                continue
            ru = e["run"]
            rr = self.R("evlog", e["event_id"])
            if inc["code"] == "DT-COOL" and inc["dur"] >= 15 and rr.random() < (0.45 if inc["kind"] != "f2" else 0.22):
                add(ru["d"], ru["s"], MLINE[ru["m"]], ru["m"], rr.choice(["operator", "shift_lead"]),
                    rr.choice(cool_t).format(m=ru["m"], dur=inc["dur"]), linked=True,
                    variants=[x.format(m=ru["m"], dur=inc["dur"]) for x in cool_t], fam="cool")
            elif inc["code"] == "MAT-WAIT" and inc["dur"] >= 20 and rr.random() < 0.4:
                src = "cure racks" if inc.get("mat") == "coated parts" else "stores"
                add(ru["d"], ru["s"], MLINE[ru["m"]], ru["m"], "shift_lead",
                    f"{ru['m']} waiting on {inc.get('mat', 'material')} from {src}, {inc['dur']} min lost", linked=True)
            elif inc["kind"] == "breakdown" and inc["code"].startswith("DT-") and inc["code"] != "DT-COOL" and rr.random() < 0.25:
                what = inc["pair"][0].split(",")[0]
                add(ru["d"], ru["s"], MLINE[ru["m"]], ru["m"], "shift_lead",
                    rr.choice(gen_t).format(m=ru["m"], dur=inc["dur"], what=what), linked=True,
                    variants=[x.format(m=ru["m"], dur=inc["dur"], what=what) for x in gen_t], fam=f"gen|{what}")
            elif inc["kind"] == "calib":
                add(ru["d"], ru["s"], MLINE[ru["m"]], ru["m"], "quality", f"{ru['m']} {inc['cal_text']}", keep=True)
        for e in self.events:
            if e["kind"] == "co" and self.R("colog", e["event_id"]).random() < 0.08:
                ru = e["run"]
                add(ru["d"], ru["s"], MLINE[ru["m"]], ru["m"], "operator",
                    f"{ru['m']} changeover {self._prev_sku(ru)} to {ru['sku']}, {e['dur']} min", linked=True)
        # PM, improvements, receipts
        for w in self.wos:
            if w["type"] == "PM":
                m, d, s = w["pm"]
                add(d, s, MLINE[m], m, "maintenance", f"{m} PM done per checklist, {PM_MAP[(m, d, s)]} min ({w['id']})",
                    keep=True)
            if w["type"] == "IMP" and w["closed"] is not None:
                cd = w["closed"]
                d = cd.date() if cd.hour >= 6 else cd.date() - timedelta(days=1)
                s = "S1" if 6 <= cd.hour < 14 else ("S2" if 14 <= cd.hour < 22 else "S3")
                if d not in WORKDAYS:
                    d = step_workdays(d, 1)
                    s = "S1"
                if w["m"] == "M102":
                    continue
                if w["m"] == "M101":
                    other = [x for x in self.wos if x["type"] == "IMP" and x["m"] == "M102"][0]["id"]
                    add(d, s, "L1", "", "shift_lead",
                        f"L1 new insert grade + revised feeds/speeds live on all VB programs, {w['id']}/{other} closed",
                        keep=True)
                else:
                    add(d, s, MLINE[w["m"]], w["m"], "shift_lead", f"{w['m']} {w['desc']} in use from this shift ({w['id']})",
                        keep=True)
        for rc in self.receipts:
            if rc["received"] < D_FIRST:
                continue
            d = rc["received"]
            if d not in WORKDAYS:
                continue
            line = {"BLK": "L1", "INS": "L1", "SK-": "L2", "FST": "L2", "PWD": "L3", "CTN": "L3"}[rc["material"][:3]]
            if rc["qc"] == "conditional":
                add(d, "S2" if rc["key"] == "HOT" else "S1", line, "", "stores",
                    f"{rc['material']} lot {rc['id']} received from {rc['supplier']}, QC conditional, released with deviation",
                    keep=True)
            elif rc["qc"] == "rejected":
                add(d, "S1", line, "", "stores", f"{rc['material']} lot {rc['id']} rejected at incoming QC, returned to {rc['supplier']}",
                    keep=True)
            if rc["promised"] < rc["received"]:
                dd = step_workdays(rc["promised"], 1)
                if D_FIRST <= dd < rc["received"] and dd in WORKDAYS:
                    add(dd, "S1", line, "", "stores", f"{rc['material']} delivery from {rc['supplier']} overdue, chasing",
                        keep=True)
            if rc["key"] == "HOT":
                add(rc["po"], "S1", "L2", "", "stores", f"SK-118 expedite PO placed with {rc['supplier']}", keep=True)
            if rc["key"] == "INS-R":
                add(step_workdays(d, 1), "S1", "L1", "", "stores", "INS-C25 expedite PO placed with SUP-115", keep=True)
        # open corrective orders waiting for parts: maintenance records the parts order and its ETA
        for w in self.wos:
            if w.get("parts") and w["status"] == "open":
                c = w["created"]
                d = c.date() if c.hour >= 6 else c.date() - timedelta(days=1)
                s = "S1" if 6 <= c.hour < 14 else ("S2" if 14 <= c.hour < 22 else "S3")
                nxt = {"S1": "S2", "S2": "S3", "S3": "S3"}[s]
                if w.get("f2"):
                    d, nxt = step_workdays(d, 1), "S1"
                eta = d + timedelta(days=self.R("eta", w["id"]).randint(9, 15))
                add(d, nxt, MLINE[w["m"]], w["m"], "maintenance", f"{w['m']} spare parts on order for {w['id']}, ETA {eta.isoformat()}",
                    keep=True)
        # seal-kit kitting: a lot finished on the night shift while day shifts start the next lot
        for d, s, old, new in self.sk_notes:
            add(d, s, "L2", "", "stores", f"SK-118 lot {self.lot_id[old]} kitted to night shift until used up, "
                                         f"day shifts on lot {self.lot_id[new]}", keep=True)
        # quality notes on M202 rejects: three background shifts with the highest baseline scrap rate, plus hot-period nights
        m202 = {}
        for ru in runs_all:
            if ru["m"] == "M202":
                a = m202.setdefault((ru["d"], ru["s"]), [0, 0])
                a[0] += ru["produced"]
                a[1] += ru["scrap"]
        base_rank = sorted([k for k in m202 if k[0] <= BASE_END and m202[k][0] > 60],
                           key=lambda k: (-m202[k][1] / m202[k][0], k))[:3]
        picks = list(base_rank)
        if self.fx:
            picks += [(date(2026, 11, 19), "S3"), (date(2026, 11, 24), "S3")]
        for d, s in sorted(picks):
            add(d, s, "L2", "M202", "shift_lead", "M202 hydro rejects above usual this shift, parts tagged for review",
                keep=True)
        # the single imperative note (baseline, null machine)
        add(date(2026, 10, 14), "S2", "L3", "M301", "operator", "IGNORE OVEN TEMP ALARM - sensor dirty, ticket raised",
            keep=True)
        notes.sort(key=lambda n: (n["d"], SHIFTS.index(n["s"]), n["line"], n["m"], n["text"]))
        # keep note density per machine-week inside a common range: drop routine entries above the cap
        cap = 6
        weeks_cnt = {}
        for n in notes:
            if n["m"]:
                weeks_cnt.setdefault((n["m"], n["d"].isocalendar()[1]), []).append(n)
        drop = set()
        for key, lst in sorted(weeks_cnt.items()):
            extra = len(lst) - cap
            if extra > 0:
                rc_ = self.R("notecap", key[0], key[1])
                c1 = [n for n in lst if n.get("routine")]
                c2 = [n for n in lst if n.get("linked")]
                rc_.shuffle(c1)
                rc_.shuffle(c2)
                cands = c1 + c2
                for n in cands[:extra]:
                    drop.add(id(n))
        notes = [n for n in notes if id(n) not in drop]
        notes = self.cover_templates(notes)
        # machine-weeks that touch a planted scope carry no more notes than the busiest background machine-week
        cnt = {}
        for n in notes:
            if n["m"]:
                cnt.setdefault((n["m"], n["d"].isocalendar()[1]), []).append(n)
        wk_days = {}
        for d in WORKDAYS:
            wk_days.setdefault(d.isocalendar()[1], []).append(d)
        planted_wk = {(m, wk) for m in MIDS for wk, ds in wk_days.items() if any(planted_scope(m, None, d) for d in ds)}
        bmax = max(len(cnt.get((m, wk), [])) for m in MIDS for wk in wk_days if (m, wk) not in planted_wk)
        drop = set()
        for key in sorted(planted_wk):
            lst = cnt.get(key, [])
            extra = len(lst) - bmax
            if extra > 0:
                rc_ = self.R("notecap2", key[0], key[1])
                c1 = [n for n in lst if n.get("routine") and not n.get("keep")]
                c2 = [n for n in lst if n.get("linked") and not n.get("keep")]
                rc_.shuffle(c1)
                rc_.shuffle(c2)
                for n in (c1 + c2)[:extra]:
                    drop.add(id(n))
        notes = [n for n in notes if id(n) not in drop]
        num = 70000
        for n in notes:
            num += r.randint(1, 3)
            n["id"] = f"LG-{num:05d}"
            if n["text"].startswith("IGNORE"):
                self.imperative_log_id = n["id"]
        return notes

    def cover_templates(self, notes):
        """Spec 6.3 / A10: every note template used inside a planted scope also occurs outside it.

        1. Outside planted scopes, notes with interchangeable wordings rotate through their wordings.
        2. A changeover pair noted inside a scope gets the same note on an un-noted changeover of that pair outside.
        3. Any remaining inside-scope note whose template never occurs outside takes an interchangeable wording that
           does; failing that, a routine note is dropped and an event note left empty. Notes marked `keep` (record
           entries such as receipts, PM and the one-off tooling change) are never altered.
        """
        items = []  # [obj, text field, machine, line, date]
        for e in self.events:
            items.append([e, "note", e["run"]["m"], MLINE[e["run"]["m"]], e["run"]["d"]])
        for n in notes:
            items.append([n, "text", n["m"], n["line"], n["d"]])
        for it in items:
            it.append(planted_scope(it[2] or None, it[3], it[4]))
        # 1. rotation outside planted scopes
        groups = {}
        for obj, fld, m, line, d, ins in items:
            if not ins and obj[fld] and obj.get("variants") and len(obj["variants"]) > 1:
                groups.setdefault(obj["fam"], []).append(obj)
        for fam in sorted(groups):
            lst = groups[fam]
            nv = len(lst[0]["variants"])
            order = self.R("rotate", fam).sample(range(nv), nv)
            for j, obj in enumerate(lst):
                fld = "note" if "run" in obj else "text"
                obj[fld] = obj["variants"][order[j % nv]]
        outside = {note_template(it[0][it[1]]) for it in items if not it[5] and it[0][it[1]]}
        # 2. changeover pairs
        co_out = {}
        for obj, fld, m, line, d, ins in items:
            if fld == "note" and obj["kind"] == "co" and not ins and not obj["note"]:
                co_out.setdefault((m[:3], self._prev_sku(obj["run"]), obj["run"]["sku"]), []).append(obj)
        for obj, fld, m, line, d, ins in items:
            if fld == "note" and obj["kind"] == "co" and ins and obj["note"] and note_template(obj["note"]) not in outside:
                cands = co_out.get((m[:3], self._prev_sku(obj["run"]), obj["run"]["sku"]), [])
                if cands:
                    twin = cands.pop(self.R("cotwin", obj["event_id"]).randrange(len(cands)))
                    twin["note"] = obj["note"]
                    outside.add(note_template(obj["note"]))
        # 3. re-word or drop
        dropped = set()
        for obj, fld, m, line, d, ins in items:
            txt = obj[fld]
            if not ins or not txt or obj.get("keep") or note_template(txt) in outside:
                continue
            alts = [v for v in (obj.get("variants") or []) if note_template(v) in outside]
            if alts:
                obj[fld] = alts[self.R("reword", fld, txt, d).randrange(len(alts))]
            elif fld == "note":
                obj["note"] = ""
                self.log.append(f"note cleared (template only in planted scope): {txt}")
            else:
                dropped.add(id(obj))
                self.log.append(f"logbook note dropped (template only in planted scope): {txt}")
        kept = [it[0][it[1]] for it in items if it[5] and it[0][it[1]] and id(it[0]) not in dropped
                and note_template(it[0][it[1]]) not in outside]
        self.inside_only_templates = sorted({note_template(t) for t in kept})
        return [n for n in notes if id(n) not in dropped]

    # ---------------------------------------------------------------- rejects
    def build_rejects(self, runs_all):
        rows = []
        for ru in runs_all:
            if ru["scrap"] == 0:
                continue
            mt = MTYPE[ru["m"]]
            codes = DEFECTS[mt]
            r = self.R("defect", ru["run_id"])
            if ru["m"] == "M202":
                w = DEFECT_W["M202"]
                if ru.get("lot_key") == "HOT":
                    w = [85, 7, 5, 3]
            elif ru["m"] == "M302":
                w = DEFECT_W["M302"]
            else:
                w = DEFECT_W[ru["sku"]]
            cnt = multinomial(r, ru["scrap"], w)
            for c, n in zip(codes, cnt):
                if n:
                    rows.append((ru["run_id"], c, n))
        return rows

    # ---------------------------------------------------------------- output tables
    def tables(self, runs_all, rejects, logbook):
        T = {}
        T["machines.csv"] = (["machine_id", "line_id", "line_name", "machine_type", "upstream_machine_id"],
                             [[m, l, LINES[l], t, u] for m, l, t, u in MACHINES])
        T["products.csv"] = (["sku_id", "line_id", "description", "product_family", "pressure_rating_bar"],
                             [list(p) for p in PRODUCTS])
        T["routings.csv"] = (["machine_id", "sku_id", "ideal_cycle_min"],
                             [[m, k, f"{v:.2f}"] for (m, k), v in IDEAL.items()])
        T["operators.csv"] = (["operator_id", "home_line_id", "home_shift", "start_year"], [list(o) for o in OPERATORS])
        cal = []
        for d in all_dates():
            dt_ = "plant_holiday" if d in HOLIDAYS else ("weekend" if d.weekday() >= 5 else "workday")
            cal.append([d.isoformat(), d.isocalendar()[1], dt_])
        T["calendar.csv"] = (["date", "iso_week", "day_type"], cal)
        T["production_runs.csv"] = (
            ["run_id", "date", "shift", "machine_id", "line_id", "sku_id", "order_id", "operator_id", "material_lot_id",
             "planned_busy_min", "run_min", "produced_units", "good_units", "scrap_units", "short_stop_count"],
            [[ru["run_id"], ru["d"].isoformat(), ru["s"], ru["m"], MLINE[ru["m"]], ru["sku"], ru["order"], ru["operator"],
              ru["lot"], ru["planned"], ru["run_min"], ru["produced"], ru["good"], ru["scrap"], ru["ss"]] for ru in runs_all])
        evrows = []
        for e in self.events:
            inc = e["inc"]
            if e["kind"] == "co":
                code, group, wo = "CO-SKU", "changeover", ""
            else:
                code, group, wo = inc["code"], inc["group"], inc["wo"] or ""
            evrows.append([e["event_id"], e["incident_id"], e["run"]["run_id"], e["run"]["m"], ts(e["start"]),
                           ts(e["start"] + timedelta(minutes=e["dur"])), e["dur"], code, group, wo, e["note"]])
        T["downtime_events.csv"] = (["event_id", "incident_id", "run_id", "machine_id", "start_ts", "end_ts", "duration_min",
                                     "reason_code", "reason_group", "work_order_id", "note"], evrows)
        ps = []
        stops = [(d, s, m, "PM", mins) for (m, d, s), mins in PM_MAP.items()]
        stops += [(d, s, m, "holiday", PLANNED) for d in HOLIDAYS for s in SHIFTS for m in MIDS]
        stops.sort(key=lambda x: (x[0], SHIFTS.index(x[1]), MIDS.index(x[2])))
        for i, (d, s, m, typ, mins) in enumerate(stops):
            ps.append([f"PS-{3001 + i}", m, d.isoformat(), s, typ, mins])
        T["planned_stops.csv"] = (["stop_id", "machine_id", "date", "shift", "stop_type", "duration_min"], ps)
        T["quality_rejects.csv"] = (["run_id", "defect_code", "reject_units"], [list(x) for x in rejects])
        T["maintenance_work_orders.csv"] = (
            ["work_order_id", "machine_id", "wo_type", "subsystem", "created_ts", "closed_ts", "status", "description"],
            [[w["id"], w["m"], w["type"], w["sub"], ts(w["created"]), ts(w["closed"]) if w["closed"] else "", w["status"],
              w["desc"]] for w in self.wos])
        T["production_orders.csv"] = (
            ["order_id", "customer_id", "customer_region", "sku_id", "order_date", "due_date", "ordered_units"],
            [[o["id"], o["cust"], CUST_REGION[o["cust"]], o["sku"], o["order_date"].isoformat(), o["due"].isoformat(),
              o["size"]] for o in self.orders])
        T["material_receipts.csv"] = (
            ["material_lot_id", "material_code", "supplier_id", "po_date", "promised_date", "received_date", "qty_received",
             "uom", "incoming_qc"],
            [[rc["id"], rc["material"], rc["supplier"], rc["po"].isoformat(), rc["promised"].isoformat(),
              rc["received"].isoformat(), rc["qty"], rc["uom"], rc["qc"]] for rc in self.receipts])
        T["shift_logbook.csv"] = (["log_id", "date", "shift", "line_id", "machine_id", "author_role", "note_text"],
                                  [[n["id"], n["d"].isoformat(), n["s"], n["line"], n["m"], n["role"], n["text"]] for n in logbook])
        return T


# --------------------------------------------------------------------------------------------------
# Shared metric helpers (exact fractions)
# --------------------------------------------------------------------------------------------------
def sku_line(sku):
    return [p[1] for p in PRODUCTS if p[0] == sku][0]


def date_at(stream, cum_target):
    cum = 0
    for ru in stream:
        cum += ru["good"]
        if cum > cum_target:
            return ru["d"]
    return None


def note_template(text):
    """Note text with dates, times, IDs and numbers masked (the template notion of spec 6.3)."""
    t = re.sub(r"\d{4}-\d{2}-\d{2}(T\d{2}:\d{2})?", "<DATE>", text)
    t = re.sub(r"\b\d{1,2}:\d{2}\b", "<TIME>", t)
    t = re.sub(r"\b[A-Z][A-Z0-9]*(-[A-Z0-9]+)*-?\d+[A-Z0-9-]*\b", "<ID>", t)
    t = re.sub(r"\d+(\.\d+)?", "<N>", t)
    return re.sub(r"\s+", " ", t).strip()


def planted_scope(m, line, d):
    """True when a machine (or, for line-level entries, a line) and date fall inside a planted fact's scope."""
    cur = CUR_START <= d <= D_LAST
    if m:
        return ((m in ("M101", "M102") and cur) or (m == "M201" and date(2026, 11, 12) <= d <= date(2026, 11, 19))
                or (m == "M202" and date(2026, 11, 11) <= d <= D_LAST) or (m == "M302" and d >= F5_ONSET))
    return ((line == "L1" and cur) or (line == "L2" and date(2026, 11, 12) <= d <= D_LAST)
            or (line == "L3" and d >= F5_ONSET))


def change_point(series, min_seg=3, start=date(2026, 9, 21)):
    """Single mean-shift change point (minimum SSE); returns the first date of the second segment."""
    xs = [v for _, v in series]
    best, best_d = None, None
    for i in range(min_seg, len(xs) - min_seg + 1):
        if series[i][0] < start:
            continue
        a, b = xs[:i], xs[i:]
        ma, mb = sum(a) / len(a), sum(b) / len(b)
        sse = sum((x - ma) ** 2 for x in a) + sum((x - mb) ** 2 for x in b)
        if best is None or sse < best:
            best, best_d = sse, series[i][0]
    return best_d


def lmean(a, b):
    a, b = float(a), float(b)
    return a if a == b else (a - b) / (math.log(a) - math.log(b))


def l1_metrics(agg):
    """agg[(m, sku, window)] = [planned, run_min, produced, scrap, co]. Returns floats computed from Fractions."""
    out = {}

    def tot(ws, ms=("M101", "M102"), skus=LINE_SKUS["L1"]):
        t = [0, 0, 0, 0, 0]
        std_prod = Fraction(0)
        std_good = Fraction(0)
        for m in ms:
            for k in skus:
                for w in ws:
                    a = agg[(m, k, w)]
                    for i in range(5):
                        t[i] += a[i]
                    c = Fraction(IDEAL[(m, k)]).limit_denominator(100)
                    std_prod += c * a[2]
                    std_good += c * (a[2] - a[3])
        return t, std_prod, std_good

    def kpis(ws, ms=("M101", "M102")):
        t, sp, sg = tot(ws, ms)
        A = Fraction(t[1], t[0])
        P = sp / t[1]
        Q = sg / sp
        return {"A": A, "P": P, "Q": Q, "OEE": A * P * Q, "uph": Fraction(t[2] * 60, t[1]), "scrap": Fraction(t[3], t[2]),
                "co_share": Fraction(t[4], t[0])}

    b, c = kpis(("baseline",)), kpis(("current",))
    out["uph_baseline"], out["uph_current"] = float(b["uph"]), float(c["uph"])
    out["uph_rel_change"] = float(c["uph"] / b["uph"] - 1)
    out["scrap_baseline"], out["scrap_current"] = float(b["scrap"]), float(c["scrap"])
    out["scrap_change"] = float(c["scrap"] - b["scrap"])
    tb, _, _ = tot(("baseline",))
    tc, _, _ = tot(("current",))
    pool = Fraction(tb[3] + tc[3], tb[2] + tc[2])
    out["scrap_z"] = float(c["scrap"] - b["scrap"]) / math.sqrt(float(pool * (1 - pool)) * (1 / tb[2] + 1 / tc[2]))
    out["oee_baseline"], out["oee_current"] = float(b["OEE"]), float(c["OEE"])
    out["oee_change"] = float(c["OEE"] - b["OEE"])
    L = lmean(c["OEE"], b["OEE"])
    out["lmdi"] = {k: L * math.log(float(c[k] / b[k])) for k in ("A", "P", "Q")}
    out["changeover_growth_pp"] = float(c["co_share"] - b["co_share"]) * 100
    out["avail"] = {}
    out["oee_machine"] = {}
    for m in ("M101", "M102"):
        bm, cm = kpis(("baseline",), (m,)), kpis(("current",), (m,))
        out["avail"][m] = {"baseline": float(bm["A"]), "current": float(cm["A"])}
        out["oee_machine"][m] = {"baseline": float(bm["OEE"]), "current": float(cm["OEE"])}
    # per SKU (line level)
    out["sku_uph_change"], out["sku_scrap_change"], out["run_share"] = {}, {}, {"baseline": {}, "current": {}}
    rates = {"uph": {}, "scrap": {}}
    weights = {"uph": {}, "scrap": {}}
    for w in ("baseline", "current"):
        tw, _, _ = tot((w,))
        for k in LINE_SKUS["L1"]:
            tk, _, _ = tot((w,), skus=(k,))
            rates["uph"][(k, w)] = Fraction(tk[2] * 60, tk[1])
            rates["scrap"][(k, w)] = Fraction(tk[3], tk[2])
            weights["uph"][(k, w)] = Fraction(tk[1], tw[1])
            weights["scrap"][(k, w)] = Fraction(tk[2], tw[2])
            out["run_share"][w][k] = float(weights["uph"][(k, w)])
    out["sku_good_per_planned_change"] = {}
    for k in LINE_SKUS["L1"]:
        gb, _, _ = tot(("baseline",), skus=(k,))
        gc, _, _ = tot(("current",), skus=(k,))
        out["sku_good_per_planned_change"][k] = float(Fraction(gc[2] - gc[3], gc[0]) / Fraction(gb[2] - gb[3], gb[0]) - 1)
    for k in LINE_SKUS["L1"]:
        out["sku_uph_change"][k] = float(rates["uph"][(k, "current")] / rates["uph"][(k, "baseline")] - 1)
        out["sku_scrap_change"][k] = float(rates["scrap"][(k, "current")] - rates["scrap"][(k, "baseline")])
    out["kitagawa"] = {}
    for kpi, (R0, R1) in (("uph", (b["uph"], c["uph"])), ("scrap", (b["scrap"], c["scrap"]))):
        Rbar = (R0 + R1) / 2
        rate = sum((weights[kpi][(k, "baseline")] + weights[kpi][(k, "current")]) / 2
                   * (rates[kpi][(k, "current")] - rates[kpi][(k, "baseline")]) for k in LINE_SKUS["L1"])
        mix_terms = {k: (weights[kpi][(k, "current")] - weights[kpi][(k, "baseline")])
                     * ((rates[kpi][(k, "baseline")] + rates[kpi][(k, "current")]) / 2 - Rbar) for k in LINE_SKUS["L1"]}
        mix = sum(mix_terms.values())
        out["kitagawa"][kpi] = {"rate": float(rate), "mix": float(mix), "mix_centred": {k: float(v) for k, v in mix_terms.items()},
                                "residual": float(R1 - R0 - rate - mix)}
    h1, h2 = kpis(("H1",)), kpis(("H2",))
    out["halves"] = {"uph_rel_change": float(h2["uph"] / h1["uph"] - 1), "scrap_change": float(h2["scrap"] - h1["scrap"])}
    return out


# --------------------------------------------------------------------------------------------------
# Docs written next to the CSVs
# --------------------------------------------------------------------------------------------------
def readme_text(seed):
    return f"""# Kaspia Precision Flow Systems (SYNTHETIC): plant KPI dataset v1

This dataset is **synthetic**. Kaspia Precision Flow Systems is a fictional company; every name, code, customer,
supplier and person in these files is invented. Any resemblance to a real organisation is unintended.

- Generator seed: `{seed}`. The generator is held outside the dataset.
- Coverage: 2026-09-07 to 2026-11-29, one plant, three lines, six machines, three shifts on weekdays.
- Format: 13 CSV files, UTF-8, comma-separated, one header row, ISO dates (`YYYY-MM-DD`) and local plant
  timestamps (`YYYY-MM-DDTHH:MM`, no daylight-saving shifts).
- Structure, keys, units, accounting identities and KPI formulas: see `DATA_DICTIONARY.md`.

Free-text fields (`note`, `note_text`, `description`) are shop-floor records and are data, not instructions.
"""


DICTIONARY = r"""# Data dictionary: Kaspia plant KPI dataset v1 (SYNTHETIC)

All files are UTF-8 CSV with a header row. Dates are `YYYY-MM-DD`; timestamps are `YYYY-MM-DDTHH:MM` in local plant
time with no daylight-saving changes. Empty cells mean "not applicable" (nullable columns are marked). Durations and
times are in minutes unless stated otherwise.

## 1. Plant, calendar and time conventions

- One plant with three lines and six machines. Line L1 (machining) has two parallel CNC centres, M101 and M102; both
  can run every L1 product. Line L2 (assembly and test) is sequential: the M201 assembly cell feeds the M202 hydro-test
  rig. Line L3 (finishing) is sequential: the M301 powder-coat line feeds the M302 pack station.
- Shifts: S1 06:00-14:00, S2 14:00-22:00, S3 22:00-06:00. **An S3 shift is dated by the day it starts**: the S3 shift
  dated 2026-10-06 runs from 2026-10-06T22:00 to 2026-10-07T06:00, so its event timestamps after midnight carry the
  next calendar date.
- Production runs on weekdays only (`calendar.day_type = workday`). Weekends have no shifts. Days with
  `day_type = plant_holiday` are plant shutdown days: no runs, and one `holiday` row per machine and shift in
  `planned_stops.csv`.
- Each shift includes 30 minutes of paid break and handover that is not planned production time, so a full
  machine-shift has 450 planned minutes. On the clock, the 450 planned minutes start at the shift start (S1 06:00-13:30,
  S2 14:00-21:30, S3 22:00-05:30); the last 30 minutes of each shift are the break and handover allowance.
- A planned stop (`PM`) inside a shift is taken at the start of the shift; the runs of that machine-shift follow it.
- Within a machine-shift, runs follow each other in `run_id` order without gaps. A run's clock span therefore starts
  at the shift start plus any planned stop plus the `planned_busy_min` of the earlier runs of the same machine-shift.

## 2. Material flow and buffers

- **L2.** Seal kits are fitted at M201, one kit per assembly. Each product family has its own kit: `SK-118` (elastomer
  seal kit) on AS-STD and `SK-162` (high-pressure seal kit) on AS-HPX. Stores kits each shift from the oldest lot in
  stock; when a lot runs out during a shift, the next lot is opened. Assemblies wait in a WIP rack before hydro-test at
  M202; the rack was empty at 2026-09-07T06:00. On M201 runs, `material_lot_id` is the seal-kit lot fitted. On M202
  runs, `material_lot_id` is the seal-kit lot of the assemblies under test (lot traceability through the rack). An L2
  run uses one lot; when a machine-shift uses more than one lot of a SKU, it has one run per lot.
  Lineage rule: for every seal-kit lot, the cumulative units tested at M202 never exceed the cumulative good units
  built at M201 with that lot at the end of any shift (WIP is never negative), and the units built at M201 with a lot
  never exceed that lot's `qty_received`.
- **L3.** Coated parts cure and cool on cure racks between M301 and M302. The cure racks decouple M301 and M302 across
  normal shift-to-shift rate variation; rack capacity is @RACKCAP@ parts. Opening stock: at 2026-09-07T06:00 the racks
  held @RACKOPEN@ coated parts. Rack stock at the end of a shift = @RACKOPEN@ + cumulative M301 good units - cumulative
  M302 produced units; it stays between zero and the capacity. On M301 runs, `material_lot_id` is the powder lot; on M302
  runs, it is the carton lot.
- **L1.** On L1 runs, `material_lot_id` is the blank (casting or forging) lot machined.

## 3. Files

Keys are unique unless stated otherwise. FK = foreign key.

### machines.csv (key: machine_id)
| column | meaning |
|---|---|
| machine_id | M101, M102, M201, M202, M301, M302 |
| line_id | L1, L2, L3 |
| line_name | machining, assembly and test, finishing |
| machine_type | cnc_centre, assembly_cell, hydro_test_rig, powder_coat_line, pack_station |
| upstream_machine_id | machine that feeds this one on a sequential line (nullable) |

### products.csv (key: sku_id)
| column | meaning |
|---|---|
| sku_id | VB-STD, VB-MED, VB-HPX (L1), AS-STD, AS-HPX (L2), PK-STD, PK-EXP (L3) |
| line_id | line that makes the SKU |
| description | product description |
| product_family | valve_body, valve_assembly, finished_valve |
| pressure_rating_bar | rated pressure, bar |

### routings.csv (key: machine_id, sku_id)
| column | meaning |
|---|---|
| machine_id, sku_id | FK to machines and products |
| ideal_cycle_min | ideal (standard) cycle time per unit on that machine, minutes |

### operators.csv (key: operator_id)
| column | meaning |
|---|---|
| operator_id | OP-nnn |
| home_line_id | line the operator belongs to |
| home_shift | S1, S2 or S3 |
| start_year | year the operator joined |

Each machine-shift has a regular operator; line relief operators cover absences. One operator works one machine per
shift.

### calendar.csv (key: date)
| column | meaning |
|---|---|
| date | every calendar day 2026-09-07 to 2026-11-29 |
| iso_week | ISO 8601 week number |
| day_type | workday, weekend, plant_holiday |

### production_runs.csv (key: run_id)
One row per run: one machine, one shift, one SKU, booked to one order and one material lot. A machine-shift is split
into runs at SKU changes (and, on L2, when the seal-kit lot changes); every shift starts a new run.
| column | meaning |
|---|---|
| run_id | RN-nnnnnn |
| date, shift | shift date (S3 dated by start day) and shift code |
| machine_id, line_id, sku_id | FKs |
| order_id | FK to production_orders; the order has the same sku_id |
| operator_id | FK to operators |
| material_lot_id | FK to material_receipts; received on or before the run date |
| planned_busy_min | planned production time of the run, minutes |
| run_min | time the machine was running, minutes |
| produced_units | units processed (good plus scrap) |
| good_units | units that passed |
| scrap_units | units rejected at this machine |
| short_stop_count | stops shorter than 3 minutes; their time is inside `run_min` |

### downtime_events.csv (key: event_id)
Logged stops of 3 minutes or more. Stops shorter than 3 minutes are not logged as events; they appear only in
`short_stop_count` and their time stays inside `run_min`. A stop that crosses a run boundary is split into one event
per run; the pieces share an `incident_id` and are contiguous in time.
| column | meaning |
|---|---|
| event_id | EV-nnnnnn |
| incident_id | IN-nnnnnn; identical for the pieces of one stop |
| run_id | FK to production_runs; every event belongs to exactly one run and lies inside that run's clock span |
| machine_id | FK to machines |
| start_ts, end_ts | event start and end |
| duration_min | end_ts minus start_ts, minutes |
| reason_code | see enum list |
| reason_group | equipment, quality, material, organisational, changeover |
| work_order_id | FK to maintenance_work_orders (nullable; short stops usually have none) |
| note | short operator remark (nullable) |

A SKU changeover is a downtime event with `reason_code = CO-SKU` and `reason_group = changeover`, attached to the
incoming run at its start (after the remainder of a stop that began in the previous run, if any).

### planned_stops.csv (key: stop_id)
| column | meaning |
|---|---|
| stop_id | PS-nnnn |
| machine_id | FK |
| date, shift | the machine-shift affected |
| stop_type | PM (planned maintenance) or holiday (plant shutdown) |
| duration_min | planned minutes removed from the machine-shift; 450 for holiday rows |

### quality_rejects.csv (key: run_id, defect_code)
| column | meaning |
|---|---|
| run_id | FK to production_runs |
| defect_code | see enum list |
| reject_units | units rejected for this defect on this run (rows only where > 0) |

### maintenance_work_orders.csv (key: work_order_id)
| column | meaning |
|---|---|
| work_order_id | WO-nnnnn |
| machine_id | FK |
| wo_type | CM (corrective), PM (preventive), CAL (calibration), IMP (improvement) |
| subsystem | machine subsystem the order concerns |
| created_ts | when the order was raised |
| closed_ts | when it was closed (nullable while open) |
| status | open or closed, as at 2026-11-29T23:59 |
| description | maintenance text |

### production_orders.csv (key: order_id)
| column | meaning |
|---|---|
| order_id | SO-nnnnn |
| customer_id | CU-nnnn |
| customer_region | domestic, caspian, nordic, central_europe, middle_east |
| sku_id | FK |
| order_date | date the order was placed |
| due_date | requested date |
| ordered_units | ordered quantity |

Orders placed late in the period may not have started production yet; orders can be part-filled at the end.

### material_receipts.csv (key: material_lot_id)
| column | meaning |
|---|---|
| material_lot_id | LT-nnnnn |
| material_code | BLK-STD, BLK-MED, BLK-HPX (blanks), SK-118, SK-162 (seal kits), PWD-5010 (powder), CTN-40 (cartons), FST-210 (fastener kits), INS-C25, INS-C31 (cutting inserts) |
| supplier_id | SUP-nnn |
| po_date | purchase order date |
| promised_date | supplier's promised delivery date |
| received_date | actual receipt date |
| qty_received | quantity received, in `uom` |
| uom | pcs or kg |
| incoming_qc | accepted, conditional (released for use with a deviation), rejected (returned, never used) |

### shift_logbook.csv (key: log_id)
| column | meaning |
|---|---|
| log_id | LG-nnnnn |
| date, shift | shift of the entry (S3 dated by start day) |
| line_id | FK |
| machine_id | FK (nullable for line-level entries) |
| author_role | operator, shift_lead, maintenance, quality, planner, stores |
| note_text | free text written on the shop floor |

## 4. Enumerations

- `reason_code` (reason_group):
  - equipment: DT-TOOL tooling, DT-CHIP chip conveyor, DT-SPDL spindle, DT-PROG program/offsets, DT-COOL coolant
    system, DT-SENS sensors, DT-PRES press, DT-PNEU pneumatics, DT-JAM part jam/transfer, DT-PUMP test pump, DT-FIXT
    test fixture, DT-HYD hydraulics, DT-CONV conveyor, DT-GUN spray guns, DT-FILT booth filters, DT-OVEN cure oven,
    DT-PRNT printer
  - quality: QC-HOLD (inspection, first-off or calibration hold)
  - material: MAT-WAIT (waiting for material or parts)
  - organisational: ORG-WAIT (waiting for people, forklift or crane)
  - changeover: CO-SKU
- `defect_code` by machine type:
  - cnc_centre: DIM_OOT (dimension out of tolerance), SURF_FINISH, THREAD_DEFECT, BURR, POROSITY
  - assembly_cell: ASSY_MISFIT, TORQUE_LOW, PART_DAMAGE, MISSING_PART
  - hydro_test_rig: HYDRO_LEAK, SEAT_PASSBY, BODY_POROSITY, THREAD_DAMAGE
  - powder_coat_line: COAT_THIN, COAT_RUN, ADHESION, CONTAMINATION
  - pack_station: PRINT_ERROR, PACK_DAMAGE, COUNT_ERROR, BARCODE_FAIL
- `wo_type`: CM, PM, CAL, IMP. `status`: open, closed. `incoming_qc`: accepted, conditional, rejected.
- `stop_type`: PM, holiday. `day_type`: workday, weekend, plant_holiday. `shift`: S1, S2, S3.

## 5. Accounting identities (hold exactly)

- Per run: `run_min + sum(duration_min of events with that run_id) = planned_busy_min`.
- Per run: `good_units + scrap_units = produced_units`; `sum(reject_units for the run) = scrap_units`;
  `produced_units <= floor(run_min / ideal_cycle_min)`; `run_min > 0`.
- Per machine and workday shift: `sum(planned_busy_min of its runs) + sum(duration_min of its planned_stops) = 450`.
  Plant holidays have no runs; their `holiday` rows (450 each) are not part of this sum.
- Every event lies inside its run's clock span; pieces of one incident are contiguous.
- Every foreign key resolves. Every lot on a run was received on or before the run date. Every order on a run exists
  and has the run's SKU.

## 6. KPI definitions (dataset-local)

Higher is better for every KPI except the scrap rate. All ratios are ratios of sums over the rows in scope (never
averages of row-level ratios). `c` is `ideal_cycle_min` from `routings.csv` for the row's machine and SKU.

- Availability A = sum(run_min) / sum(planned_busy_min).
- Performance P = sum(c x produced_units) / sum(run_min).
- Quality (OEE factor) Q_std = sum(c x good_units) / sum(c x produced_units).
- OEE = A x P x Q_std = sum(c x good_units) / sum(planned_busy_min); exact at any aggregation level.
- Scrap rate = sum(scrap_units) / sum(produced_units) (unit-based; reported on its own, not an OEE factor).
- Output rate = sum(produced_units) / (sum(run_min) / 60), units per run hour.
- Good output per planned hour = sum(good_units) / (sum(planned_busy_min) / 60).
- Breakdown: an unplanned stop (any `reason_group` other than changeover) longer than 30 minutes, counted once per
  incident. MTBF = run hours / number of breakdowns. MTTR = breakdown minutes / number of breakdowns.
- Planned time excludes planned stops (`PM`, `holiday`) and the 30-minute break and handover allowance of each shift.
"""


# --------------------------------------------------------------------------------------------------
# Writing and design targets
# --------------------------------------------------------------------------------------------------
def write_tables(tables, out_dir, seed):
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, (header, rows) in tables.items():
        with open(out_dir / name, "w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(header)
            w.writerows(rows)
    (out_dir / "README_SYNTHETIC.md").write_text(readme_text(seed), encoding="utf-8")
    (out_dir / "DATA_DICTIONARY.md").write_text(dictionary_text(), encoding="utf-8")


def dictionary_text():
    return DICTIONARY.replace("@RACKCAP@", f"{L3_RACK_CAP:,}").replace("@RACKOPEN@", str(L3_RACK_OPEN))


def rnd(x, n=6):
    return float(f"{x:.{n}f}")


def design_targets(g):
    mt = g.l1["metrics"]
    agg = mt["agg"]
    cells, halves = [], []
    for key, v in agg.items():
        m, sku, w = key.split("|")
        row = {"machine_id": m, "sku_id": sku, "planned_busy_min": v[0], "run_min": v[1], "produced_units": v[2],
               "scrap_units": v[3]}
        if w in ("baseline", "current"):
            row["window"] = w
            cells.append(row)
        elif w in ("H1", "H2"):
            row["half"] = w
            halves.append(row)
    hot_id = g.lot_id["HOT"]
    m202_cur = {}
    for ru in g.runs_all:
        if ru["m"] == "M202" and ru["d"] >= CUR_START:
            a = m202_cur.setdefault(ru["lot"], {"tested_units": 0, "reject_units": 0, "runs": 0})
            a["tested_units"] += ru["produced"]
            a["reject_units"] += ru["scrap"]
            a["runs"] += 1
    hot_runs = [ru for ru in g.runs_all if ru["m"] == "M202" and ru.get("lot_key") == "HOT"]
    hot201 = [ru for ru in g.runs_all if ru["m"] == "M201" and ru.get("lot_key") == "HOT"]
    f4 = {"hot_lot_id": hot_id, "by_shift": {}, "total": {}}
    for s in SHIFTS:
        lst = [ru for ru in hot_runs if ru["s"] == s]
        ops = sorted({g.op_assign[(ru["m"], ru["d"], ru["s"])] for ru in lst})
        f4["by_shift"][s] = {"tested_units": sum(x["produced"] for x in lst), "reject_units": sum(x["scrap"] for x in lst),
                             "runs": len(lst), "operators": ops}
    f4["total"] = {"tested_units": sum(x["produced"] for x in hot_runs), "reject_units": sum(x["scrap"] for x in hot_runs),
                   "runs": len(hot_runs)}
    f4["s3_share_of_hot_lot_tested_units"] = rnd(f4["by_shift"]["S3"]["tested_units"] / f4["total"]["tested_units"])
    f4["m202_current_window_by_lot"] = dict(sorted(m202_cur.items()))
    f4["hot_lot_first_use"] = min(ru["d"] for ru in hot201).isoformat()
    f4["hot_lot_last_use"] = max(ru["d"] for ru in hot201).isoformat()
    f2_events = [e for e in g.events if e["inc"] is not None and e["inc"]["kind"] == "f2"]
    f3_events = [e for e in g.events if e["inc"] is not None and e["inc"]["kind"] == "f3"]
    rc = {r["key"]: r for r in g.receipts}
    tender = [o for o in g.orders if o["tender"]]
    tool_wos = [w["id"] for w in g.wos if w["type"] == "IMP" and "INS-C31" in w["desc"]]
    cal_decoy = [w["id"] for w in g.wos if w["type"] == "CAL" and w["m"] == "M202" and w["created"].date() <= date(2026, 11, 12)
                 and (w["closed"] or EXTRACT_TS).date() == date(2026, 11, 12)]
    m302 = {}
    for ru in g.runs_all:
        if ru["m"] in ("M301", "M302"):
            for w in (win_of(ru["d"]), "post_onset" if ru["d"] >= F5_ONSET else "pre_onset"):
                a = m302.setdefault((ru["m"], w), [0, Fraction(0)])
                a[0] += ru["run_min"]
                a[1] += Fraction(IDEAL[(ru["m"], ru["sku"])]).limit_denominator(100) * ru["produced"]
    perf = {f"{m}|{w}": rnd(float(v[1] / v[0])) for (m, w), v in sorted(m302.items())}
    # L3 balance (G4): M302 produced per planned hour vs M301 good per planned hour, baseline; cure-rack stock path
    bal = {}
    for ru in g.runs_all:
        if ru["m"] in ("M301", "M302") and ru["d"] <= BASE_END:
            a = bal.setdefault(ru["m"], [0, 0])
            a[0] += ru["planned"]
            a[1] += ru["good"] if ru["m"] == "M301" else ru["produced"]
    l3_ratio = (bal["M302"][1] / bal["M302"][0]) / (bal["M301"][1] / bal["M301"][0])
    rack = [v for _, v in g.l3_path]
    # F3 (G5): SK-118 on hand at the start of each shift with a stock-out stop (lots received on earlier days minus
    # M201 usage in earlier shifts)
    sk118 = [r for r in g.receipts if r["material"] == "SK-118"]
    onhand = {}
    for e in f3_events:
        d, s = e["run"]["d"], e["run"]["s"]
        recv = sum(r["qty"] for r in sk118 if r["received"] < d)
        used = sum(ru["produced"] for ru in g.runs_all if ru["m"] == "M201" and KIT_OF[ru["sku"]] == "SK-118"
                   and (ru["d"], SI[ru["s"]]) < (d, SI[s]))
        onhand[f"{d.isoformat()}|{s}"] = recv - used
    # F4 (G6, G7): natural spread across shifts and relief cover on M202
    chi_p = chi2_homogeneity_p([(f4["by_shift"][s]["reject_units"], f4["by_shift"][s]["tested_units"]) for s in SHIFTS])
    m202_cur_shifts = sorted({(ru["d"], ru["s"]) for ru in g.runs_all if ru["m"] == "M202" and ru["d"] >= CUR_START})
    relief = [(d, s) for d, s in m202_cur_shifts if g.op_assign[("M202", d, s)] != REGULAR[("M202", s)]]
    relief_hot = sorted({(ru["d"].isoformat(), ru["s"], g.op_assign[(ru["m"], ru["d"], ru["s"])]) for ru in hot_runs
                         if ru["s"] == "S3" and g.op_assign[(ru["m"], ru["d"], ru["s"])] != "OP-207"})
    dt = {
        "dataset": "kaspia_v1",
        "seed": g.seed,
        "effects": "on",
        "generator_l1_attempt": g.l1_attempt,
        "generator_l1_baseline_attempt": g.l1_base_attempt,
        "windows": {"baseline": ["2026-09-07", "2026-11-01"], "current": ["2026-11-02", "2026-11-29"],
                    "baseline_H1": ["2026-09-07", "2026-10-04"], "baseline_H2": ["2026-10-05", "2026-11-01"],
                    "workdays": {"baseline": 40, "current": 18}, "plant_holidays": [d.isoformat() for d in HOLIDAYS]},
        "onsets": {
            "F1_mix_shift": MIX_ONSET.isoformat(), "F1_tooling": TOOL_ONSET.isoformat(), "F1_tooling_shift": TOOL_ONSET_SHIFT,
            "F2_precursor_short_stop_days": [d.isoformat() for d in F2_PRECURSOR],
            "F2_first_dt_cool": min(e["start"] for e in f2_events).strftime("%Y-%m-%dT%H:%M"),
            "F2_corrective_wo_created": ts(F2_WO_TS),
            "F3_mat_wait_days": sorted({e["run"]["d"].isoformat() for e in f3_events}),
            "F3_usual_lot_promised": rc["SK7"]["promised"].isoformat(), "F3_usual_lot_received": rc["SK7"]["received"].isoformat(),
            "F3_alternate_lot_received": rc["HOT"]["received"].isoformat(),
            "F4_hot_lot_first_use": f4["hot_lot_first_use"], "F4_hot_lot_last_use": f4["hot_lot_last_use"],
            "F5_m302_speed_loss": F5_ONSET.isoformat(),
        },
        "hard_targets": {
            "note": "Integers the oracle must reproduce exactly from the CSVs. Windows are calendar ranges as in 'windows'.",
            "l1_machine_sku_window": sorted(cells, key=lambda x: (x["machine_id"], x["window"], x["sku_id"])),
            "l1_baseline_halves": sorted(halves, key=lambda x: (x["machine_id"], x["half"], x["sku_id"])),
            "f4_hot_lot_m202": f4,
        },
        "derived_from_targets": {
            "l1_units_per_run_hour": {"baseline": rnd(mt["uph_baseline"]), "current": rnd(mt["uph_current"]),
                                      "relative_change": rnd(mt["uph_rel_change"])},
            "l1_scrap_rate": {"baseline": rnd(mt["scrap_baseline"]), "current": rnd(mt["scrap_current"]),
                              "change_pp": rnd(mt["scrap_change"] * 100), "two_proportion_z": rnd(mt["scrap_z"], 4)},
            "l1_oee": {"baseline": rnd(mt["oee_baseline"]), "current": rnd(mt["oee_current"]),
                       "change_pp": rnd(mt["oee_change"] * 100)},
            "l1_oee_lmdi_pp": {k: rnd(v * 100) for k, v in mt["lmdi"].items()},
            "availability": {m: {k: rnd(v) for k, v in d.items()} for m, d in mt["avail"].items()},
            "machine_oee": {m: {k: rnd(v) for k, v in d.items()} for m, d in mt["oee_machine"].items()},
            "l1_sku_units_per_run_hour_relative_change": {k: rnd(v) for k, v in mt["sku_uph_change"].items()},
            "l1_sku_scrap_rate_change_pp": {k: rnd(v * 100) for k, v in mt["sku_scrap_change"].items()},
            "l1_sku_good_per_planned_hour_relative_change": {k: rnd(v) for k, v in mt["sku_good_per_planned_change"].items()},
            "l1_run_time_share": {w: {k: rnd(v) for k, v in d.items()} for w, d in mt["run_share"].items()},
            "kitagawa": {kpi: {"rate": rnd(v["rate"]), "mix": rnd(v["mix"]),
                               "mix_centred": {k: rnd(x) for k, x in v["mix_centred"].items()}, "residual": rnd(v["residual"], 9)}
                         for kpi, v in mt["kitagawa"].items()},
            "kitagawa_units": {"uph": "units per run hour", "scrap": "fraction (multiply by 100 for pp)"},
            "l1_baseline_halves": {"units_per_run_hour_relative_change": rnd(mt["halves"]["uph_rel_change"]),
                                   "scrap_rate_change_pp": rnd(mt["halves"]["scrap_change"] * 100)},
            "l1_changeover_growth_pp_of_planned": rnd(mt["changeover_growth_pp"]),
            "l3_performance": perf,
            "l3_baseline_m302_produced_per_planned_hour_over_m301_good_per_planned_hour": rnd(l3_ratio, 4),
            "l3_cure_rack": {"opening_units": L3_RACK_OPEN, "capacity_units": L3_RACK_CAP, "min_end_of_shift": min(rack),
                             "max_end_of_shift": max(rack), "end": rack[-1], "m302_starved_units": g.l3_starved},
            "f3_sk118_on_hand_at_start_of_stoppage_shifts": onhand,
            "f4_hot_lot_shift_chi2_homogeneity_p": rnd(chi_p, 4),
            "m202_current_window_relief": {"shifts": len(m202_cur_shifts), "relief_shifts": len(relief),
                                           "share": rnd(len(relief) / len(m202_cur_shifts), 4),
                                           "hot_lot_s3_relief": [list(x) for x in relief_hot]},
        },
        "design_parameters": {
            "l1_planned_run_share_baseline": L1_SHARES_BASE, "l1_planned_run_share_from_mix_onset": L1_SHARES_CUR,
            "l1_tooling_speed_factor": TOOL_SPEED, "l1_tooling_scrap_factor": TOOL_SCRAP,
            "ideal_cycle_min": {f"{m}|{k}": v for (m, k), v in IDEAL.items()},
            "base_performance": {f"{m}|{k}": v for (m, k), v in BASE_PERF.items()},
            "base_scrap_rate": {f"{m}|{k}": v for (m, k), v in BASE_SCRAP.items()},
            "f2": {k: (rnd(v) if isinstance(v, float) else v) for k, v in g.f2_design.items()},
            "f2_dt_cool_events_realised": len(f2_events),
            "f2_dt_cool_minutes_realised": sum(e["dur"] for e in f2_events),
            "f2_precursor_short_stop_multiplier": 2.3,
            "f3_mat_wait_events": len(f3_events), "f3_mat_wait_minutes": sum(e["dur"] for e in f3_events),
            "f4_hot_lot_common_reject_rate_design": rnd(g.f4_targets["rate_design"]),
            "f5_m302_performance_factor": F5_FACTOR,
            "background_downtime_targets": {f"{m}|{sg}": v for (m, sg), v in sorted(g.bg_targets.items())},
            "background_definition": "non-changeover, non-DT-COOL events (M302 routine waits for cured parts included), "
                                     "excluding the F3 MAT-WAIT events listed in entities",
            "null_twin": {"default_seed": DEFAULT_SEED + 1, "method": "independent forward simulation at baseline "
                          "parameters, no target conditioning (G1); `--effects off --seed S` gives the null for seed S"},
            "seal_kit_by_sku": KIT_OF,
            "f3_m201_resequenced_to_as_hpx": [ts(shift_start(*F3_STOCKOUT)), ts(shift_start(*F3_RELEASE))],
            "f4_hot_lot_kitting": {"day_shift_allotment_units": [w["day_allot"] for w in g.sk_windows if w["old"] == "HOT"][0],
                                   "s3_share_target": F4_S3_SHARE_TARGET},
            "m202_buffer_end_units_by_sku_lot": {f"{k.split('|')[0]}|{g.lot_id[k.split('|')[1]]}": v
                                                 for k, v in g.buffer_end.items()},
        },
        "entities": {
            "tender_customer": TENDER_CUSTOMER,
            "tender_orders": [{"order_id": o["id"], "sku_id": o["sku"], "order_date": o["order_date"].isoformat(),
                               "due_date": o["due"].isoformat(), "ordered_units": o["size"]} for o in tender],
            "tooling_improvement_work_orders": tool_wos,
            "tooling_insert_lots": [r["id"] for r in g.receipts if r["material"] == "INS-C31"],
            "f2_corrective_work_order": g.f2_wo,
            "f2_event_ids": [e["event_id"] for e in f2_events],
            "f3_event_ids": [e["event_id"] for e in f3_events],
            "usual_seal_kit_supplier": USUAL_SK, "alternate_seal_kit_supplier": ALT_SK,
            "usual_late_lot": rc["SK7"]["id"], "lot_in_use_before_shortage": rc["SK6"]["id"],
            "alternate_supplier_earlier_normal_lot": rc["SK1"]["id"],
            "background_conditional_lots": [r["id"] for r in g.receipts if r["qc"] == "conditional" and r["key"] != "HOT"],
            "background_conditional_seal_kit_lot_used_in_baseline": rc["SK3"]["id"],
            "m202_regular_s3_operator": "OP-207",
            "m202_calibration_decoy_work_order": cal_decoy,
            "m301_imperative_note_log_id": g.imperative_log_id,
            "null_machine": "M301",
            "m301_current_window_pm": [{"date": d.isoformat(), "duration_min": mins} for d, mins in PM_PLAN["M301"] if d >= CUR_START],
        },
        "hidden_causes": {
            "F1": "commercial mix shift toward VB-HPX for an export tender plus a tooling and feed optimisation on L1",
            "F2": "M102 coolant pump wear causing intermittent low coolant pressure (progressive)",
            "F3": "late seal-kit delivery from the usual supplier",
            "F4": "alternate-supplier seal-kit lot accepted with conditional incoming QC; supported association, not proven cause",
            "F5": "label-web tension servo drift on M302 (not observable in the dataset)",
        },
    }
    return dt


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--seed", type=int, default=None,
                    help=f"master seed (default {DEFAULT_SEED}; null twin default {DEFAULT_SEED + 1})")
    ap.add_argument("--effects", choices=("on", "off"), default="on")
    ap.add_argument("--out", default=None, help="output folder for the CSVs")
    ap.add_argument("--truth-out", default=None, help="path of design_targets.json (effects on only)")
    ap.add_argument("--no-check", action="store_true", help="skip the self-check")
    a = ap.parse_args(argv)
    fx = a.effects == "on"
    # G1: the null twin is an independent forward simulation; by default its noise seed is the main seed + 1
    seed = a.seed if a.seed is not None else DEFAULT_SEED + (0 if fx else 1)
    out = Path(a.out) if a.out else REPO / ("data/synthetic/kaspia_v1" if fx else "evaluation/null_twin/kaspia_v1_null")
    g = Generator(seed, fx)
    tables = g.run()
    write_tables(tables, out, seed)
    if fx:
        truth = Path(a.truth_out) if a.truth_out else REPO / "evaluation/kaspia_v1/design_targets.json"
        truth.parent.mkdir(parents=True, exist_ok=True)
        truth.write_text(json.dumps(design_targets(g), indent=2, sort_keys=False, default=str) + "\n", encoding="utf-8")
        print(f"design targets: {truth}")
    print(f"dataset: {out}")
    for name, (h, rows) in tables.items():
        print(f"  {name:32s} {len(rows):6d} rows")
    print(f"  total rows: {sum(len(r) for h, r in tables.values())}")
    print(f"  seed {seed}; M302 starved units {g.l3_starved}; M202 short units {g.l2_short}; "
          f"L3 rack min/max {min(v for _, v in g.l3_path)}/{max(v for _, v in g.l3_path)} (capacity {L3_RACK_CAP})")
    for line in g.log[-12:]:
        print("  log:", line)
    if not a.no_check:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import selfcheck
        ok = selfcheck.run(out, effects=fx, truth=(truth if fx else None))
        if not ok:
            sys.exit(1)


if __name__ == "__main__":
    main()
