"""Machining, test, assembly, finishing and packaging equipment."""

from math import cos, hypot, pi, sin

from build_assets import fasteners, hazard_bar, signal, status_panel, vents
from components import flange, valve


def machine_feet(asset, name, xs, ys, height=0.18, radius=0.09):
    for x in xs:
        for y in ys:
            asset.cyl(name, (x, y, 0.027), radius, 0.054, "rubber")
            asset.cyl(name, (x, y, height / 2 + 0.023), radius * 0.56, height, "steel", sides=8)


def cnc_centre(a):
    base = "machine_frame"
    a.box(base, (0, 0.10, 0.18), (3.19, 2.09, 0.34), "frame", 0.026, segments=2)
    a.box(base, (0, 0.04, 0.51), (3.12, 2.00, 0.39), "machine", 0.022)
    a.box(base, (0, 0.17, 2.50), (3.12, 1.86, 0.26), "machine", 0.024, segments=2)
    a.box(base, (0, 0.17, 2.620), (3.16, 1.89, 0.055), "frame", 0.013)
    a.box(base, (0, 0.17, 2.658), (3.05, 1.81, 0.061), "sage", 0.014)
    a.box(base, (0, 1.01, 1.56), (3.096, 0.22, 1.83), "slate", 0.023)
    a.box(base, (-1.40, 0.12, 1.56), (0.30, 1.82, 1.78), "cream", 0.021)
    a.box(base, (1.28, 0.20, 1.56), (0.56, 1.75, 1.78), "cream", 0.024, segments=2)
    a.box(base, (1.48, 0.30, 1.60), (0.19, 1.42, 1.40), "machine", 0.035)
    a.box(base, (1.583, 0.30, 1.58), (0.021, 1.13, 1.18), "slate", 0.027)
    a.box(base, (1.604, 0.30, 1.58), (0.025, 1.06, 1.11), "machine", 0.029)
    for i in range(6):
        a.box(base, (1.622, 0.46, 1.69 + i * 0.069), (0.019, 0.32, 0.024), "frame", 0.006)
    a.box(base, (1.629, -0.12, 1.58), (0.036, 0.083, 0.25), "frame", 0.014)
    a.box(base, (-0.14, -0.846, 2.29), (2.37, 0.22, 0.17), "frame", 0.023)
    a.box(base, (-0.14, -0.85, 0.77), (2.35, 0.20, 0.13), "steel", 0.014)
    a.box(base, (-0.12, -0.897, 0.705), (2.28, 0.081, 0.040), "rubber", 0.007)
    a.box(base, (-0.12, -0.960, 0.44), (2.84, 0.051, 0.27), "slate", 0.016)
    a.box(base, (-0.27, -1.001, 0.44), (1.58, 0.038, 0.23), "machine", 0.014)
    for x in (-0.91, 0.38):
        a.box(base, (x, -1.026, 0.475), (0.105, 0.014, 0.069), "frame", 0.010)
    a.plate(base, (-0.79, -0.772, 2.51), 0.48, 0.103, "KPS / V5", "slate", "paper")
    a.plate(base, (0.73, -0.772, 2.51), 0.34, 0.071, "5 AXIS", "cream", "slate")
    fasteners(a, base, [(-1.41, -0.823, 0.89), (-1.41, -0.823, 2.23),
                        (1.31, -0.686, 0.89), (1.31, -0.686, 2.25)], axis=(0, 1, 0))

    # Two leaves share one track. This leaf can slide along its local X axis.
    for name, x, fixed in (("door", -0.62, False), ("fixed_door", 0.46, True)):
        y = -0.951 if not fixed else -0.795
        a.pivot(name, (x, y, 0.80))
        a.box(name, (x, y, 0.995), (1.058, 0.14, 0.43), "machine", 0.021)
        a.box(name, (x, y, 2.113), (1.058, 0.14, 0.27), "sage", 0.019)
        for dx in (-0.467, 0.467):
            a.box(name, (x + dx, y, 1.58), (0.128, 0.14, 1.02), "machine", 0.024)
            a.box(name, (x + dx * 0.86, y - 0.054, 1.59), (0.041, 0.035, 0.78), "rubber", 0.008)
        for z in (1.215, 1.975):
            a.box(name, (x, y - 0.056, z), (0.867, 0.034, 0.048), "rubber", 0.010)
        a.box(name, (x, y - 0.032, 1.594), (0.836, 0.012, 0.735), "glass_dark", 0.002)
        if not fixed:
            x_handle = x + 0.44
            a.beam(name, (x_handle, y - 0.143, 1.39), (x_handle, y - 0.143, 1.72),
                   0.042, 0.046, "steel", 0.012)
            for z in (1.41, 1.70):
                a.box(name, (x_handle, y - 0.101, z), (0.068, 0.12, 0.058), "frame", 0.012)
        a.box(name, (x, y - 0.072, 0.928), (0.985, 0.020, 0.058), "slate", 0.008)

    cavity = "five_axis_trunnion"
    a.box(cavity, (-0.10, 0.30, 1.47), (2.31, 0.09, 1.61), "frame", 0.02)
    a.box(cavity, (-0.10, -0.19, 1.198), (2.10, 0.76, 0.10), "dark_steel", 0.022)
    for x in (-0.73, 0.45):
        a.box(cavity, (x, -0.39, 1.32), (0.22, 0.46, 0.26), "steel", 0.024)
        a.cyl(cavity, (x, -0.40, 1.41), 0.145, 0.13, "dark_steel", (1, 0, 0), sides=20)
    a.cyl(cavity, (-0.14, -0.42, 1.436), 0.34, 0.095, "steel", sides=24)
    for i in range(5):
        a.box(cavity, (-0.14 + (i - 2) * 0.103, -0.42, 1.486), (0.017, 0.35, 0.009), "frame", 0.002)
    a.cyl(cavity, (-0.14, -0.42, 1.971), 0.128, 0.24, "steel", sides=20)
    a.cyl(cavity, (-0.14, -0.42, 1.842), 0.041, 0.086, "dark_steel", sides=12)
    a.box(cavity, (-0.14, -0.04, 2.04), (1.31, 0.040, 0.034), "paper", 0.008)
    valve(a, "workpiece_sku", -0.14, -0.42, 1.594, 0.88, "bronze")
    a.box(cavity, (-0.39, -0.42, 1.532), (0.113, 0.26, 0.10), "dark_steel", 0.008)
    a.box(cavity, (0.11, -0.42, 1.532), (0.113, 0.26, 0.10), "dark_steel", 0.008)

    spindle = "spindle_column"
    a.box(spindle, (-0.18, 0.41, 2.77), (1.14, 1.06, 0.21), "frame", 0.022)
    a.box(spindle, (-0.18, 0.56, 2.955), (0.81, 0.76, 0.22), "machine", 0.022, segments=2)
    a.box(spindle, (-0.18, 0.59, 3.076), (0.77, 0.68, 0.043), "sage", 0.011)
    a.cyl(spindle, (-0.18, 0.67, 3.119), 0.172, 0.095, "frame", sides=20)
    a.cyl(spindle, (-0.18, 0.67, 3.185), 0.151, 0.074, "dark_steel", sides=20)
    vents(a, spindle, -0.18, 0.176, 2.960, 3, 0.26, 0.029)
    fasteners(a, spindle, [(x, y, 3.101) for x in (-0.47, 0.11) for y in (0.31, 0.84)], 0.021)
    atc = "tool_carousel"
    a.box(atc, (-1.56, 0.47, 2.38), (0.25, 0.75, 0.50), "frame", 0.021)
    a.cyl(atc, (-1.674, 0.51, 2.365), 0.395, 0.376, "machine", sides=24, bevel=0.020)
    a.cyl(atc, (-1.674, 0.51, 2.569), 0.375, 0.043, "frame", sides=24)
    a.cyl(atc, (-1.674, 0.51, 2.624), 0.328, 0.074, "sage", sides=24, bevel=0.014)
    a.cyl(atc, (-1.674, 0.51, 2.692), 0.104, 0.069, "dark_steel", sides=16)
    fasteners(a, atc, [(-1.674 + cos(i * pi / 3) * 0.26, 0.51 + sin(i * pi / 3) * 0.26, 2.666)
                       for i in range(6)], 0.016)

    a.pivot("pendant_arm", (1.37, -0.60, 2.12))
    a.cyl("pendant_arm", (1.40, -0.65, 2.12), 0.082, 0.23, "frame")
    a.beam("pendant_arm", (1.40, -0.65, 2.12), (1.70, -1.04, 2.12), 0.106, 0.12, "frame")
    a.cyl("pendant_arm", (1.70, -1.04, 2.03), 0.055, 0.22, "steel")
    status_panel(a, 1.70, -1.12, 1.78, 1.08)
    a.parent("status_panel", "pendant_arm")
    a.pipe("pendant_arm", [(1.72, -1.07, 1.54), (1.78, -1.04, 1.41),
                            (1.81, -0.92, 1.42), (1.66, -0.81, 1.58)], 0.021, "rubber")

    tank = "coolant_tank"
    a.box(tank, (1.83, 0.29, 0.24), (0.77, 1.25, 0.43), "machine", 0.043)
    a.box(tank, (1.85, 0.30, 0.469), (0.77, 1.27, 0.070), "dark_steel", 0.018)
    a.box(tank, (1.89, -0.345, 0.26), (0.23, 0.054, 0.066), "frame", 0.012)
    a.plate(tank, (1.89, -0.349, 0.138), 0.38, 0.058, "COOLANT", "cream")
    for y in (0.07, 0.49):
        a.cyl(tank, (1.83, y, 0.565), 0.10, 0.16, "frame")
        a.cyl(tank, (1.83, y, 0.644), 0.078, 0.045, "steel")

    chip = "chip_conveyor"
    a.box(chip, (1.32, 0.34, 0.61), (0.62, 0.41, 0.33), "frame", 0.028)
    a.beam(chip, (1.45, 0.38, 0.67), (2.31, 0.38, 1.34), 0.397, 0.29, "slate", 0.025)
    for y in (0.248, 0.512):
        a.beam(chip, (1.61, y, 0.76), (2.44, y, 1.40), 0.080, 0.11, "dark_steel", 0.012)
    a.box(chip, (2.42, 0.38, 1.33), (0.38, 0.47, 0.24), "frame", 0.033)
    a.box(chip, (2.53, 0.38, 1.184), (0.19, 0.36, 0.102), "rubber", 0.012)
    a.cyl(chip, (2.40, 0.115, 1.35), 0.130, 0.17, "dark_steel", (0, 1, 0))
    a.cyl(chip, (2.40, 0.017, 1.35), 0.084, 0.044, "frame", (0, 1, 0), sides=12)
    a.box(chip, (2.45, 0.37, 0.23), (0.51, 0.52, 0.45), "slate", 0.033)
    a.box(chip, (2.45, 0.37, 0.452), (0.56, 0.56, 0.051), "frame", 0.017)
    a.box(chip, (2.45, 0.37, 0.486), (0.44, 0.42, 0.017), "rubber", 0.006)
    a.plate(chip, (2.44, 0.095, 0.32), 0.26, 0.062, "CHIPS", "cream")
    hazard_bar(a, base, -0.18, -1.028, 0.606, 1.38, 0.061, 8)
    signal(a, (1.10, -0.42, 2.690), scale=0.91)


def gauge(a, node, x, y, z, radius, needle_angle):
    a.cyl(node, (x, y, z), radius, 0.083, "dark_steel", (0, 1, 0), sides=24)
    a.cyl(node, (x, y - 0.044, z), radius * 0.92, 0.020, "frame", (0, 1, 0), sides=24)
    a.cyl(node, (x, y - 0.057, z), radius * 0.82, 0.011, "paper", (0, 1, 0), sides=24)
    for i in range(9):
        angle = (0.74 + i * 0.44) * pi / 1.48
        start = (x + radius * 0.58 * cos(angle), y - 0.065, z + radius * 0.58 * sin(angle))
        end = (x + radius * 0.73 * cos(angle), y - 0.065, z + radius * 0.73 * sin(angle))
        a.beam(node, start, end, 0.008, 0.006, "frame", 0.001)
    a.beam(node, (x, y - 0.071, z),
           (x + radius * 0.72 * cos(needle_angle), y - 0.071, z + radius * 0.72 * sin(needle_angle)),
           0.011, 0.008, "red", 0.001)
    a.cyl(node, (x, y - 0.075, z), 0.016, 0.013, "frame", (0, 1, 0), sides=12)


def hydro_test_rig(a):
    n = "test_bench"
    machine_feet(a, n, (-1.15, 1.15), (-0.52, 0.52))
    a.box(n, (0, 0, 0.47), (2.58, 1.38, 0.67), "slate", 0.023)
    a.box(n, (0, 0, 0.86), (2.66, 1.43, 0.16), "steel", 0.026)
    for x in (-0.65, 0.09, 0.88):
        a.box(n, (x, -0.696, 0.46), (0.64, 0.044, 0.51), "machine", 0.022)
        a.box(n, (x + 0.17, -0.725, 0.57), (0.12, 0.022, 0.037), "frame", 0.008)
    vents(a, n, -0.65, -0.723, 0.42, 4, 0.27, 0.041)
    a.plate(n, (0.19, -0.736, 0.73), 0.49, 0.079, "HYDROSTATIC TEST", "cream")

    chamber = "test_chamber"
    for x in (-1.12, 0.69):
        for y in (-0.57, 0.57):
            a.box(chamber, (x, y, 1.51), (0.107, 0.11, 1.20), "frame", 0.022)
    for z in (0.96, 2.07):
        for y in (-0.57, 0.57):
            a.box(chamber, (-0.215, y, z), (1.90, 0.105, 0.105), "frame", 0.016)
        for x in (-1.12, 0.69):
            a.box(chamber, (x, 0, z), (0.105, 1.16, 0.105), "frame", 0.016)
    a.box(chamber, (-0.214, 0.565, 1.61), (1.76, 0.071, 0.91), "slate", 0.02)
    a.box(chamber, (-0.21, 0.379, 2.116), (1.89, 0.39, 0.065), "machine", 0.013)
    a.box(chamber, (-0.21, 0.189, 2.124), (1.89, 0.048, 0.080), "rack", 0.010)
    a.box("top_guard", (-0.218, -0.176, 2.104), (1.71, 0.67, 0.021), "guard_clear", 0.003)
    for x in (-1.107, 0.680):
        a.box("side_guards", (x, 0, 1.53), (0.024, 1.03, 0.99), "guard_clear", 0.003)
    a.box(chamber, (-0.21, 0.012, 1.008), (1.74, 0.68, 0.09), "dark_steel", 0.014)
    for side in (-1, 1):
        x = -0.21 + side * 0.64
        ram = "clamp_rams"
        a.box(ram, (x, 0.011, 1.139), (0.35, 0.48, 0.23), "frame", 0.023)
        a.cyl(ram, (x, 0.012, 1.391), 0.148, 0.36, "machine", (1, 0, 0), sides=20)
        a.cyl(ram, (x - side * 0.17, 0.012, 1.391), 0.158, 0.072, "dark_steel", (1, 0, 0), sides=20)
        a.cyl(ram, (x - side * 0.291, 0.012, 1.391), 0.058, 0.215, "steel", (1, 0, 0), sides=16)
        flange(a, ram, (-0.21 + side * 0.253, 0.012, 1.391),
               0.129, 0.050, 0.055, "steel", sides=20)
        a.pipe(ram, [(x + side * 0.15, 0.107, 1.398), (x + side * 0.14, 0.241, 1.449),
                     (x + side * 0.069, 0.345, 1.436), (x, 0.423, 1.257),
                     (x, 0.457, 1.090)], 0.017, "rubber", sides=8)
    valve(a, "workpiece_sku", -0.21, 0.012, 1.391)

    a.pivot("door", (-1.071, -0.626, 1.50))
    for x in (-1.025, 0.60):
        a.box("door", (x, -0.619, 1.52), (0.073, 0.065, 1.03), "frame", 0.010)
    for z in (1.037, 2.002):
        a.box("door", (-0.21, -0.619, z), (1.67, 0.069, 0.073), "frame", 0.010)
    a.box("door", (-0.215, -0.60, 1.52), (1.55, 0.017, 0.914), "guard_clear", 0.002)
    a.box("door", (0.525, -0.695, 1.47), (0.083, 0.12, 0.30), "frame", 0.021)
    for z in (1.18, 1.81):
        a.box("door", (-1.074, -0.679, z), (0.094, 0.054, 0.15), "dark_steel", 0.012)
    a.plate("door", (0.33, -0.659, 1.040), 0.39, 0.046, "PRESSURE GUARD", "yellow")

    panel = "pressure_gauges"
    a.box(panel, (1.024, 0.23, 1.53), (0.57, 0.56, 1.14), "machine", 0.021, segments=2)
    a.box(panel, (1.024, -0.067, 1.70), (0.52, 0.066, 0.52), "slate", 0.022)
    gauge(a, panel, 0.91, -0.132, 1.771, 0.078, 0.9)
    gauge(a, panel, 1.14, -0.132, 1.771, 0.078, 1.9)
    a.plate(panel, (1.025, -0.107, 1.58), 0.395, 0.075, "PRESSURE / BAR", "cream")
    status_panel(a, 1.022, -0.178, 1.232, 0.73)
    accum = "pressure_accumulator"
    a.cyl(accum, (1.290, 0.511, 1.427), 0.141, 0.90, "steel", sides=20, bevel=0.037)
    for z in (1.21, 1.66):
        a.cyl(accum, (1.290, 0.511, z), 0.148, 0.061, "dark_steel", sides=20)
        a.box(accum, (1.270, 0.354, z), (0.161, 0.14, 0.053), "rack", 0.008)
    a.cyl(accum, (1.290, 0.511, 1.909), 0.074, 0.105, "dark_steel", sides=12)
    a.pipe(accum, [(1.290, 0.511, 1.95), (1.290, 0.511, 2.045), (1.131, 0.527, 2.092),
                   (0.904, 0.548, 2.065), (0.822, 0.562, 1.993), (0.822, 0.562, 1.926)],
           0.026, "dark_steel", sides=10)
    for i in range(3):
        x = 0.80 + i * 0.16
        a.pipe("pressure_hoses", [(x, -0.06, 1.27), (x, -0.24, 1.13 - i * 0.03),
                                  (x + 0.06, -0.39, 1.03), (x + 0.10, -0.51, 0.76),
                                  (x + 0.07, -0.59, 0.62), (x, -0.60, 0.61),
                                  (x - 0.06, -0.53, 0.67)], 0.024, ("rubber", "dark_steel", "rubber")[i])
        a.cyl("pressure_hoses", (x, -0.06, 1.26), 0.047, 0.060, "steel", sides=8)
    signal(a, (1.035, 0.20, 2.101), ("beacon_amber",), scale=0.72)


def bin_box(a, name, x, y, z, w, d, h, color="machine", label=True):
    """Open-front parts bin. z is the lower outside edge."""
    a.box(name, (x, y, z + 0.027), (w, d, 0.054), color, 0.009)
    a.box(name, (x, y + d / 2 - 0.017, z + h / 2), (w, 0.038, h), color, 0.009)
    for dx in (-w / 2 + 0.018, w / 2 - 0.018):
        profile = [(-d / 2, 0), (d / 2, 0), (d / 2, h), (-d / 2 + d * 0.32, h), (-d / 2, h * 0.54)]
        verts = [(x + dx + offset, y + yy, z + zz) for offset in (-0.018, 0.018) for yy, zz in profile]
        faces = [(4, 3, 2, 1, 0), (5, 6, 7, 8, 9)] + [
            (i, (i + 1) % 5, (i + 1) % 5 + 5, i + 5) for i in range(5)]
        a.add(name, verts, faces, color)
    a.box(name, (x, y - d / 2 + 0.014, z + h * 0.24), (w, 0.035, h * 0.48), color, 0.009)
    a.box(name, (x, y - d / 2 - 0.010, z + h * 0.35), (w * 0.55, 0.024, h * 0.14), "frame", 0.005)
    if label:
        a.box(name, (x, y - d / 2 - 0.023, z + h * 0.35), (w * 0.43, 0.004, h * 0.083), "paper", 0.001)


def assembly_cell(a):
    n = "workbench"
    for x in (-1.25, 1.25):
        for y in (-0.41, 0.45):
            a.box(n, (x, y, 0.49), (0.105, 0.105, 0.90), "slate", 0.015)
            a.box(n, (x, y, 0.03), (0.18, 0.17, 0.06), "frame", 0.012)
    a.box(n, (0, 0.02, 0.875), (2.69, 1.04, 0.12), "machine", 0.025)
    a.box(n, (0, 0.02, 0.954), (2.78, 1.09, 0.085), "steel", 0.022)
    a.box(n, (0, 0.16, 0.33), (2.60, 0.72, 0.078), "slate", 0.017)
    a.box(n, (-0.82, 0.08, 0.57), (0.83, 0.70, 0.41), "machine", 0.023)
    for z in (0.447, 0.578, 0.708):
        a.box(n, (-0.82, -0.277, z), (0.76, 0.028, 0.109), "sage", 0.012)
        a.box(n, (-0.82, -0.301, z + 0.016), (0.22, 0.033, 0.027), "frame", 0.005)
    for x in (-1.24, 1.24):
        a.box(n, (x, 0.45, 1.53), (0.10, 0.12, 1.24), "frame", 0.017)
    a.box(n, (0, 0.45, 2.10), (2.59, 0.12, 0.13), "frame", 0.023)
    a.box(n, (0, 0.19, 2.096), (2.25, 0.38, 0.108), "slate", 0.019)
    a.box(n, (0, 0.14, 2.036), (1.68, 0.074, 0.037), "paper", 0.008)
    a.box(n, (0, 0.49, 1.48), (2.42, 0.048, 0.82), "sage", 0.013)
    for z in (1.19, 1.67):
        a.box(n, (-0.05, 0.405, z), (2.26, 0.31, 0.052), "slate", 0.011)
    a.plate(n, (-0.74, 0.375, 2.103), 0.57, 0.094, "KPS / ASSEMBLY", "cream")

    for z, count, center, color in ((1.70, 5, -0.08, "machine"), (1.22, 4, -0.11, "orange")):
        for i in range(count):
            x = center + (i - (count - 1) / 2) * 0.415
            bin_box(a, "parts_bins", x, 0.359, z, 0.37, 0.29, 0.21,
                    color if i % 3 else "slate")
            if i % 2 == 0:
                a.cyl("parts_bins", (x, 0.352, z + 0.078), 0.076, 0.070, "steel", sides=12)

    fixture = "assembly_fixtures"
    a.box(fixture, (-0.36, -0.246, 1.025), (0.67, 0.46, 0.071), "dark_steel", 0.018)
    for x in (-0.61, -0.11):
        a.box(fixture, (x, -0.25, 1.087), (0.12, 0.34, 0.095), "frame", 0.011)
        a.cyl(fixture, (x, -0.25, 1.157), 0.079, 0.12, "steel", (1, 0, 0), sides=12)
    valve(a, "workpiece_sku", -0.36, -0.25, 1.171, 0.87, "bronze")
    a.box(fixture, (0.49, -0.25, 1.028), (0.47, 0.44, 0.077), "dark_steel", 0.017)
    for x in (0.34, 0.63):
        a.cyl(fixture, (x, -0.26, 1.10), 0.097, 0.091, "steel", sides=16)
        a.cyl(fixture, (x, -0.26, 1.153), 0.065, 0.025, "frame", sides=16)
    a.pipe("air_line", [(0.95, 0.37, 1.99), (0.95, 0.34, 1.77), (0.89, 0.19, 1.57),
                        (0.80, 0.11, 1.40), (0.87, 0.02, 1.21), (0.77, -0.07, 1.11)],
           0.018, "dark_steel")
    a.beam("air_line", (0.76, -0.08, 1.106), (0.59, -0.16, 1.106), 0.062, 0.048, "frame")

    for x in (-1.27, 1.27):
        a.box("light_curtain", (x, -0.397, 1.007), (0.128, 0.114, 0.045), "frame", 0.010)
        a.box("light_curtain", (x, -0.397, 1.259), (0.047, 0.055, 0.49), "frame", 0.008)
        a.box("light_curtain", (x, -0.429, 1.264), (0.037, 0.015, 0.40), "rubber", 0.003)
        for z in (1.125, 1.243, 1.361):
            a.box("light_curtain", (x, -0.438, z), (0.021, 0.006, 0.033), "dark_steel", 0.002)
        a.box("light_curtain", (x, -0.422, 1.490), (0.048, 0.021, 0.048), "yellow", 0.004)
    a.box("torque_balancer", (-0.34, 0.414, 2.192), (0.137, 0.132, 0.254), "frame", 0.015)
    a.beam("torque_balancer", (-0.34, 0.43, 2.269), (-0.34, -0.323, 2.269), 0.084, 0.095, "frame", 0.010)
    a.beam("torque_balancer", (-0.34, 0.43, 2.126), (-0.34, 0.038, 2.268), 0.047, 0.058, "rack", 0.007)
    a.cyl("torque_balancer", (-0.34, -0.286, 2.208), 0.081, 0.080, "machine", (1, 0, 0), sides=16)
    a.pipe("torque_balancer", [(-0.34, -0.297, 2.158), (-0.34, -0.301, 1.975),
                              (-0.34, -0.297, 1.846)], 0.012, "rubber", sides=8)
    a.cyl("torque_balancer", (-0.34, -0.297, 1.738), 0.050, 0.225, "slate", sides=14)
    a.cyl("torque_balancer", (-0.34, -0.297, 1.611), 0.031, 0.067, "steel", sides=12)
    a.cyl("torque_balancer", (-0.34, -0.297, 1.569), 0.018, 0.050, "dark_steel", sides=10)
    status_panel(a, 1.08, 0.19, 1.24, 0.64)


def continuous_rail(a, name, path, width, height, z_offset, color):
    """Sweep a rectangular track around a closed horizontal path."""
    vertices, faces = [], []
    count = len(path)
    profile = ((width / 2, -height / 2), (width / 2, height / 2),
               (-width / 2, height / 2), (-width / 2, -height / 2))
    for i, (x, y, z) in enumerate(path):
        previous, following = path[i - 1], path[(i + 1) % count]
        dx, dy = following[0] - previous[0], following[1] - previous[1]
        length = hypot(dx, dy)
        vertices.extend((x - offset * dy / length, y + offset * dx / length, z + z_offset + rise)
                        for offset, rise in profile)
        here, there = i * 4, ((i + 1) % count) * 4
        for corner in range(4):
            next_corner = (corner + 1) % 4
            faces.append((here + corner, here + next_corner, there + next_corner, there + corner))
    a.add(name, vertices, faces, color)


def powder_coat_line(a):
    booth = "spray_booth"
    left, right = -3.0, -0.88
    center = (left + right) / 2
    a.box(booth, (center, -0.47, 0.148), (2.20, 1.81, 0.29), "slate", 0.031)
    a.box(booth, (center, -0.49, 2.56), (2.23, 1.92, 0.31), "machine", 0.024, segments=2)
    a.box(booth, (center, -0.49, 2.719), (2.25, 1.94, 0.043), "frame", 0.009)
    a.box(booth, (center, -0.49, 2.747), (2.16, 1.85, 0.023), "sage", 0.006)
    a.box(booth, (center, 0.40, 1.42), (2.12, 0.15, 2.29), "cream", 0.028)
    for x in (left + 0.16, right - 0.16):
        a.box(booth, (x, -1.32, 1.39), (0.32, 0.22, 2.34), "machine", 0.027)
        a.box(booth, (x, -1.44, 1.38), (0.24, 0.042, 2.20), "sage", 0.012)
        a.box(booth, (x, 0.03, 1.45), (0.23, 0.74, 2.19), "cream", 0.025)
        fasteners(a, booth, [(x, -1.467, z) for z in (0.39, 1.04, 2.23)], 0.024, axis=(0, 1, 0))
    for x in (left + 0.40, center, right - 0.40):
        a.box(booth, (x, 0.317, 1.35), (0.42, 0.057, 1.50), "dark_steel", 0.013)
        for j in range(9):
            a.box(booth, (x, 0.283, 0.73 + j * 0.15), (0.30, 0.018, 0.046), "frame", 0.004)
    for i in range(15):
        a.box(booth, (left + 0.115 + i * 0.137, -0.56, 0.303), (0.056, 1.37, 0.036), "steel", 0.005)
    a.box(booth, (center, -1.432, 2.40), (1.70, 0.061, 0.095), "frame", 0.012)
    a.box(booth, (center, -1.385, 2.31), (1.32, 0.065, 0.046), "paper", 0.008)
    a.plate(booth, (center, -1.463, 2.578), 0.73, 0.112, "KPS / POWDER", "slate", "paper")
    hazard_bar(a, booth, center, -1.382, 0.171, 1.42, 0.087, 9)
    for x, y in ((-2.52, 0.16), (-1.36, 0.16)):
        a.cyl("extraction_ducts", (x, y, 2.77), 0.226, 0.22, "dark_steel", sides=20)
        a.cyl("extraction_ducts", (x, y, 2.90), 0.190, 0.093, "steel", sides=20)
        a.pipe("extraction_ducts", [(x, y, 2.90), (x, y, 3.00), (x, y + 0.11, 3.11),
                                   (x, y + 0.26, 3.15), (x, y + 0.52, 3.15)], 0.153, "dark_steel", sides=12)
    status_panel(a, -2.82, -1.547, 1.42, 0.81)
    signal(a, (-2.83, -1.16, 2.759), ("beacon_amber",), scale=0.60)

    oven = "curing_oven"
    x = 2.10
    a.box(oven, (x, -0.55, 0.153), (3.04, 1.76, 0.30), "frame", 0.039)
    a.box(oven, (x, -0.55, 2.58), (3.08, 1.80, 0.32), "machine", 0.023, segments=2)
    a.box(oven, (x, -0.55, 2.748), (3.10, 1.82, 0.036), "frame", 0.009)
    for y in (-1.32, 0.22):
        a.box(oven, (x, y, 1.42), (3.03, 0.25, 2.44), "sage", 0.021)
    a.box(oven, (x, -0.55, 0.307), (3.07, 1.47, 0.075), "dark_steel", 0.018)
    for side in (0.57, 3.65):
        for y in (-1.27, 0.17):
            a.box(oven, (side, y, 1.45), (0.096, 0.18, 2.34), "rack", 0.018)
        a.box(oven, (side, -0.55, 2.48), (0.094, 1.51, 0.20), "rack", 0.021)
        a.box(oven, (side, -0.55, 0.37), (0.115, 1.40, 0.046), "steel", 0.007)
    for i in range(5):
        a.box(oven, (2.34 + i * 0.20, -0.281, 0.40), (0.09, 1.02, 0.047), "dark_steel", 0.007)

    a.pivot("oven_service_door", (1.05, -1.467, 1.40))
    for x in (1.56, 2.66):
        a.box("oven_service_door", (x, -1.467, 1.43), (1.06, 0.087, 1.88), "frame", 0.023)
        a.box("oven_service_door", (x, -1.515, 1.43), (0.98, 0.061, 1.79), "cream", 0.021)
        for z in (0.78, 2.04):
            a.box("oven_service_door", (x - 0.50, -1.55, z), (0.095, 0.048, 0.19), "dark_steel", 0.009)
        a.box("oven_service_door", (x + 0.36, -1.568, 1.21), (0.09, 0.096, 0.23), "frame", 0.020)
        a.plate("oven_service_door", (x, -1.547, 1.75), 0.42, 0.086, "HOT SURFACE", "yellow")
    a.plate(oven, (2.43, -1.457, 2.60), 0.88, 0.105, "CURING TUNNEL", "cream")
    status_panel(a, 0.79, -1.497, 1.59, 0.72, name="oven_status_panel")
    a.cyl("oven_exhaust", (2.72, -0.05, 2.88), 0.177, 0.31, "dark_steel", sides=20)
    a.cyl("oven_exhaust", (2.72, -0.05, 3.027), 0.226, 0.070, "steel", sides=20)

    rail = "overhead_conveyor"
    track_z = 2.29
    for x in (-3.37, -0.48, 0.35, 3.59):
        a.box(rail, (x, 1.07, 0.051), (0.25, 0.25, 0.102), "frame", 0.018)
        a.box(rail, (x, 1.07, 1.30), (0.124, 0.12, 2.51), "slate", 0.018)
        a.box(rail, (x, 0.06, 2.537), (0.113, 2.15, 0.119), "slate", 0.014)
        for y in (-0.75, 0.84):
            a.box(rail, (x, y, 2.405), (0.074, 0.076, 0.24), "dark_steel", 0.008)
    x_edge = 3.54
    track_center = 0.04
    curve_radius = 0.80
    points = [(-x_edge, track_center - curve_radius, track_z),
              (x_edge, track_center - curve_radius, track_z)]
    points.extend((x_edge + curve_radius * cos(angle), track_center + curve_radius * sin(angle), track_z)
                  for angle in (-pi / 2 + i * pi / 14 for i in range(1, 15)))
    points.append((-x_edge, track_center + curve_radius, track_z))
    points.extend((-x_edge + curve_radius * cos(angle), track_center + curve_radius * sin(angle), track_z)
                  for angle in (pi / 2 + i * pi / 14 for i in range(1, 15)))
    continuous_rail(a, rail, points[:-1], 0.091, 0.061, 0, "dark_steel")
    continuous_rail(a, rail, points[:-1], 0.047, 0.032, -0.042, "orange")
    for i, (x, y) in enumerate(((-4.16, -0.46), (-3.42, -0.76), (-2.07, -0.76), (-0.24, -0.76),
                                (0.28, -0.76), (3.87, -0.69), (4.24, -0.31),
                                (3.38, 0.84), (1.37, 0.84), (0.07, 0.84), (-1.88, 0.84), (-3.55, 0.84))):
        name = "hanging_parts"
        a.box(name, (x, y, 2.22), (0.16, 0.11, 0.088), "frame", 0.010)
        a.pipe(name, [(x, y, 2.20), (x, y, 2.005), (x + 0.038, y, 1.926),
                      (x + 0.078, y, 1.928), (x + 0.093, y, 1.974)], 0.014, "steel", sides=8)
        valve(a, "workpiece_sku", x + 0.059, y, 1.756, 0.89,
              ("machine", "bronze", "dark_steel")[i % 3])
    a.parent("workpiece_sku", "hanging_parts")


def roller_deck(a, name, x, y, length, width, top=0.86, count=None):
    count = count or int(length / 0.148)
    for offset in (-width / 2, width / 2):
        yy = y + offset
        a.box(name, (x, yy, top - 0.065), (length, 0.103, 0.14), "machine", 0.018)
        a.box(name, (x, yy, top - 0.132), (length - 0.10, 0.111, 0.036), "slate", 0.006)
    pitch = (length - 0.045) / count
    for i in range(count):
        xx = x + (i - (count - 1) / 2) * pitch
        a.cyl(name, (xx, y, top - 0.052), min(0.054, pitch * 0.43), width - 0.075,
              "dark_steel" if i % 5 == 0 else "steel", (0, 1, 0), sides=12)
        a.cyl(name, (xx, y, top - 0.050), 0.018, width + 0.120, "frame", (0, 1, 0), sides=8, bevel=0.002)
    for xx in (x - length * 0.37, x + length * 0.37):
        for dy in (-width * 0.42, width * 0.42):
            a.box(name, (xx, y + dy, (top - 0.095) / 2), (0.10, 0.11, top - 0.095), "slate", 0.013)
            a.box(name, (xx, y + dy, 0.030), (0.18, 0.19, 0.060), "frame", 0.010)
        a.box(name, (xx, y, top * 0.33), (0.078, width - 0.025, 0.075), "slate", 0.011)
    a.beam(name, (x - length * 0.35, y + width * 0.42, 0.26),
           (x + length * 0.35, y + width * 0.42, top - 0.22), 0.072, 0.064, "slate", 0.010)


def carton(a, name, x, y, z, w, d, h, open_top=False):
    if open_top:
        a.box(name, (x, y, z + 0.016), (w, d, 0.032), "kraft", 0.005)
        for dx in (-w / 2 + 0.015, w / 2 - 0.015):
            a.box(name, (x + dx, y, z + h / 2), (0.029, d, h), "kraft", 0.004)
            sign = 1 if dx > 0 else -1
            a.box(name, (x + dx + sign * 0.056, y, z + h + 0.060), (0.176, d * 0.96, 0.022),
                  "kraft_light", 0.004, rotation=(0, -sign * 0.72, 0))
        for dy in (-d / 2 + 0.014, d / 2 - 0.014):
            a.box(name, (x, y + dy, z + h / 2), (w, 0.028, h), "kraft_light", 0.005)
    else:
        a.box(name, (x, y, z + h / 2), (w, d, h), "kraft", 0.010)
        a.box(name, (x, y, z + h + 0.002), (0.076, d * 0.985, 0.006), "kraft_light", 0.002)
    a.box(name, (x - w * 0.17, y - d / 2 - 0.004, z + h * 0.55),
          (w * 0.29, 0.009, h * 0.23), "paper", 0.002)
    for i in range(8):
        a.box(name, (x - w * 0.27 + i * w * 0.028, y - d / 2 - 0.010, z + h * 0.55),
              (w * (0.012 if i % 3 else 0.020), 0.003, h * 0.135), "frame", 0.001)


def pack_station(a):
    n = "carton_erector"
    x = -1.02
    machine_feet(a, n, (-1.83, -0.27), (-0.52, 0.52), 0.16)
    a.box(n, (x, 0.02, 0.46), (1.80, 1.31, 0.64), "machine", 0.023)
    a.box(n, (x, 0.02, 0.819), (1.85, 1.35, 0.093), "frame", 0.025)
    for xx in (-1.85, -0.24):
        for y in (-0.56, 0.60):
            a.box(n, (xx, y, 1.34), (0.12, 0.13, 1.02), "slate", 0.017)
    a.box(n, (x, 0.02, 1.866), (1.78, 1.28, 0.15), "machine", 0.020, segments=2)
    a.box(n, (x, 0.02, 1.927), (1.80, 1.30, 0.041), "frame", 0.008)
    a.box(n, (x, 0.02, 1.952), (1.73, 1.23, 0.021), "sage", 0.006)
    a.box(n, (x, 0.65, 1.28), (1.68, 0.081, 0.92), "sage", 0.019)
    a.box(n, (x, -0.64, 1.84), (1.60, 0.077, 0.15), "cream", 0.020)
    a.plate(n, (-1.30, -0.68, 1.85), 0.62, 0.090, "CARTON ERECTOR", "slate", "paper")
    vents(a, n, -1.10, -0.659, 0.49, 5, 0.32, 0.05)
    for xx in (-1.31, -0.72):
        a.box(n, (xx, 0.10, 1.43), (0.19, 0.12, 0.53), "steel", 0.018)
        a.box(n, (xx, -0.045, 1.20), (0.12, 0.29, 0.083), "yellow", 0.012)
    carton(a, "cartons", -0.97, -0.01, 0.875, 0.52, 0.48, 0.325, open_top=True)

    a.pivot("door", (-1.79, -0.590, 1.30))
    for xx in (-1.75, -0.54):
        a.box("door", (xx, -0.564, 1.33), (0.061, 0.073, 0.86), "frame", 0.011)
    for z in (0.93, 1.73):
        a.box("door", (-1.146, -0.564, z), (1.27, 0.073, 0.061), "frame", 0.011)
    a.box("door", (-1.146, -0.557, 1.33), (1.157, 0.019, 0.742), "glass", 0.003)
    a.box("door", (-0.62, -0.613, 1.27), (0.076, 0.072, 0.23), "rubber", 0.014)
    status_panel(a, -0.316, -0.630, 1.48, 0.63)
    signal(a, (-0.28, -0.39, 1.963), ("green", "beacon_amber"), scale=0.59)

    feed = "flat_blank_magazine"
    for y in (-0.36, 0.40):
        a.beam(feed, (-2.71, y, 0.48), (-1.92, y, 1.00), 0.084, 0.102, "slate")
        a.box(feed, (-2.61, y, 0.24), (0.11, 0.11, 0.48), "slate", 0.013)
    a.box(feed, (-2.31, 0.03, 0.71), (0.87, 0.78, 0.094), "frame", 0.020, rotation=(0, -0.50, 0))
    for i in range(9):
        a.box(feed, (-2.32 + i * 0.015, 0.03, 0.77 + i * 0.027), (0.76, 0.65, 0.019),
              "kraft_light" if i % 2 else "kraft", 0.004, rotation=(0, -0.50, 0))

    roller_deck(a, "roller_conveyor", 1.19, 0.01, 2.64, 0.82, 0.89)
    carton(a, "cartons", 0.42, 0.005, 0.895, 0.45, 0.48, 0.33)
    carton(a, "cartons", 1.58, 0.005, 0.895, 0.47, 0.48, 0.31)
    e = "label_printer"
    a.box(e, (0.87, 0.58, 0.037), (0.37, 0.34, 0.074), "frame", 0.013)
    a.box(e, (0.87, 0.58, 0.69), (0.12, 0.12, 1.34), "slate", 0.015)
    a.box(e, (0.87, 0.53, 1.30), (0.51, 0.46, 0.08), "dark_steel", 0.015)
    a.box(e, (0.87, 0.51, 1.50), (0.42, 0.39, 0.34), "cream", 0.041, segments=2)
    a.box(e, (0.87, 0.305, 1.49), (0.36, 0.036, 0.242), "frame", 0.015)
    a.box(e, (0.82, 0.282, 1.541), (0.23, 0.017, 0.073), "screen", 0.007)
    a.box(e, (0.81, 0.271, 1.55), (0.138, 0.006, 0.011), "display", 0.002)
    a.box(e, (0.87, 0.277, 1.434), (0.27, 0.026, 0.031), "rubber", 0.007)
    a.box(e, (0.87, 0.235, 1.411), (0.19, 0.106, 0.012), "paper", 0.003, rotation=(0.20, 0, 0))
    a.cyl(e, (1.011, 0.276, 1.547), 0.028, 0.023, "green", (0, 1, 0), sides=12)
    a.beam(e, (0.865, 0.56, 1.19), (0.865, 0.068, 1.24), 0.080, 0.090, "frame", 0.008)
    a.box(e, (0.865, 0.083, 1.165), (0.14, 0.12, 0.13), "dark_steel", 0.012)
