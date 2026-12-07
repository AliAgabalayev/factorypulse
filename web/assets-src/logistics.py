"""Storage, logistics, and cutaway building assets."""

from math import cos, pi, sin

from build_assets import fasteners, hazard_bar
from components import valve
from machines import bin_box, carton, roller_deck


def castor(a, name, x, y, radius=0.077):
    a.cyl(name, (x, y, radius), radius, 0.051, "rubber", (1, 0, 0), sides=16)
    for side in (-1, 1):
        a.cyl(name, (x + side * 0.028, y, radius), radius * 0.48, 0.009,
              "steel", (1, 0, 0), sides=10)
        a.box(name, (x + side * 0.035, y, radius * 1.48),
              (0.018, 0.055, radius), "dark_steel", 0.005)
    a.box(name, (x, y, 2.10 * radius), (0.112, 0.106, 0.025), "steel", 0.005)


def rack_posts(a, name, width, depth, top, mobile=False, style="rack"):
    for x in (-width / 2, width / 2):
        for y in (-depth / 2, depth / 2):
            start = 0.17 if mobile else 0.046
            a.box(name, (x, y, (top + start) / 2), (0.078, 0.084, top - start), style, 0.012)
            a.box(name, (x, y, top - 0.01), (0.087, 0.093, 0.033), "frame", 0.006)
            if mobile:
                castor(a, "casters", x, y)
            else:
                a.box(name, (x, y, 0.024), (0.157, 0.15, 0.048), "frame", 0.008)
                fasteners(a, name, [(x + 0.054, y, 0.051), (x - 0.054, y, 0.051)], 0.011)
        a.beam(name, (x, -depth / 2, 0.26), (x, depth / 2, top * 0.62), 0.046, 0.043, style, 0.005)
        a.beam(name, (x, depth / 2, 0.26), (x, -depth / 2, top * 0.62), 0.046, 0.043, style, 0.005)


def shelf(a, name, width, depth, z, surface="dark_steel"):
    a.box(name, (0, 0, z + 0.003), (width, depth, 0.055), surface, 0.011)
    for x in (-width / 2 + 0.04, width / 2 - 0.04):
        a.box(name, (x, 0, z - 0.032), (0.079, depth, 0.08), "rack", 0.010)
    for y in (-depth / 2 + 0.022, depth / 2 - 0.022):
        a.box(name, (0, y, z - 0.03), (width, 0.065, 0.097), "rack", 0.010)


def wip_rack(a):
    rack_posts(a, "rack_frame", 1.78, 0.72, 1.79, mobile=True)
    a.beam("rack_frame", (-0.90, 0.352, 0.25), (0.90, 0.352, 1.63), 0.054, 0.050, "rack", 0.006)
    for level, z in enumerate((0.30, 0.81, 1.30)):
        shelf(a, "work_shelves", 1.86, 0.77, z)
        for i, x in enumerate((-0.58, 0, 0.58)):
            if level == 2 and i == 1:
                continue
            color = ("sage", "machine", "orange")[i]
            bin_box(a, "wip_trays", x, 0.015, z + 0.034, 0.49, 0.66, 0.17, color)
            for y in (-0.104, 0.144):
                valve(a, "cast_valve_bodies", x, y, z + 0.164, 0.73,
                      "bronze" if (i + level) % 3 else "steel")
        a.box("work_shelves", (0.67, -0.397, z - 0.033), (0.095, 0.012, 0.036), "yellow", 0.003)
    a.plate("rack_frame", (0, -0.391, 1.68), 0.49, 0.093, "WIP / BUFFER", "cream")
    a.box("rack_frame", (0, -0.350, 1.68), (1.86, 0.058, 0.091), "rack", 0.011)
    for x in (-0.90, 0.90):
        a.pipe("push_handles", [(x, -0.309, 1.24), (x * 1.16, -0.309, 1.24), (x * 1.22, -0.245, 1.24),
                               (x * 1.22, 0.215, 1.24), (x * 1.16, 0.264, 1.24), (x, 0.264, 1.24)],
               0.030, "steel")


def cure_rack(a):
    rack_posts(a, "heat_rack_frame", 1.74, 0.87, 1.99, mobile=True)
    for z in (0.263, 1.024, 1.904):
        for y in (-0.405, 0.405):
            a.box("heat_rack_frame", (0, y, z), (1.79, 0.096, 0.098), "rack", 0.013)
        for x in (-0.86, 0.86):
            a.box("heat_rack_frame", (x, 0, z), (0.088, 0.83, 0.087), "rack", 0.011)
        for i in range(11):
            a.box("slotted_trays", ((i - 5) * 0.154, 0, z + 0.050),
                  (0.066, 0.805, 0.025), "dark_steel", 0.004)
    for y in (-0.263, 0.210):
        for x in (-0.59, 0, 0.59):
            a.box("suspension_hooks", (x, y, 1.858), (0.058, 0.069, 0.09), "steel", 0.006)
            a.pipe("suspension_hooks", [(x, y, 1.86), (x, y, 1.68), (x + 0.04, y, 1.62),
                                        (x + 0.076, y, 1.639), (x + 0.093, y, 1.687)],
                   0.012, "steel", sides=8)
            hanging = (x != 0 and y < 0) or (x == 0 and y > 0)
            if hanging:
                valve(a, "coated_valves", x + 0.033, y, 1.45, 0.88, "orange" if x > 0 else "slate")
            else:
                valve(a, "coated_valves", x, y, 1.175, 0.85, "orange" if y > 0 else "machine")
            if x >= 0:
                valve(a, "coated_valves", x, y, 0.428, 0.86, "machine")
    a.plate("heat_rack_frame", (0.17, -0.459, 1.906), 0.52, 0.073, "COOLING RACK", "yellow")
    for x in (-0.905, 0.905):
        a.box("heat_rack_frame", (x, -0.435, 0.36), (0.115, 0.086, 0.285), "orange", 0.014)
        a.beam("heat_rack_frame", (x, -0.41, 1.27), (x, 0.41, 1.77), 0.045, 0.046, "rack", 0.006)


def conveyor(a):
    roller_deck(a, "roller_section", 0, 0, 4.0, 0.86, top=0.89, count=26)
    for x in (-0.67, 0.67):
        a.box("belt_drive", (x, 0.0, 0.716), (0.16, 0.87, 0.10), "slate", 0.014)
    a.cyl("belt_drive", (1.32, 0.0, 0.697), 0.128, 0.74, "dark_steel", (0, 1, 0), sides=20)
    a.box("belt_drive", (1.32, -0.470, 0.677), (0.37, 0.170, 0.24), "frame", 0.025)
    a.cyl("belt_drive", (1.31, -0.594, 0.675), 0.115, 0.108, "dark_steel", (0, 1, 0), sides=16)
    for i in range(5):
        a.box("belt_drive", (1.24 + i * 0.035, -0.659, 0.675), (0.014, 0.011, 0.11), "frame", 0.003)
    for x in (-1.75, 1.73):
        a.box("side_guides", (x, -0.465, 0.947), (0.095, 0.073, 0.16), "yellow", 0.011)
        a.box("side_guides", (x, 0.465, 0.947), (0.095, 0.073, 0.16), "yellow", 0.011)
    for y in (-0.465, 0.465):
        a.box("side_guides", (0, y, 1.012), (3.88, 0.046, 0.046), "dark_steel", 0.009)
    a.plate("roller_section", (-1.12, -0.494, 0.813), 0.37, 0.069, "ROLLER DECK", "cream")


def raw_stock(a):
    rack = "cantilever_rack"
    for x in (-1.46, 1.46):
        a.box(rack, (x, 0.31, 1.055), (0.135, 0.16, 1.99), "rack", 0.016)
        a.box(rack, (x, -0.033, 0.068), (0.21, 1.32, 0.136), "frame", 0.019)
        for y in (-0.62, 0.54):
            a.box(rack, (x, y, 0.072), (0.31, 0.20, 0.143), "rack", 0.016)
            fasteners(a, rack, [(x - 0.11, y, 0.147), (x + 0.11, y, 0.147)], 0.021)
    a.beam(rack, (-1.46, 0.333, 0.27), (1.46, 0.333, 1.87), 0.087, 0.063, "rack")
    a.beam(rack, (1.46, 0.333, 0.27), (-1.46, 0.333, 1.87), 0.087, 0.063, "rack")
    for z in (0.34, 0.86, 1.386):
        a.box(rack, (0, 0.343, z - 0.066), (3.07, 0.115, 0.110), "rack", 0.011)
        for x in (-1.46, 1.46):
            a.box(rack, (x, -0.081, z), (0.142, 0.88, 0.115), "rack", 0.015)
            a.box(rack, (x, -0.526, z + 0.074), (0.154, 0.105, 0.20), "yellow", 0.013)
            a.box(rack, (x, -0.271, z + 0.064), (0.155, 0.39, 0.024), "wood_light", 0.004)
    a.plate(rack, (0, 0.242, 1.943), 0.59, 0.086, "BAR STOCK", "cream")
    a.box(rack, (0, 0.31, 1.938), (3.05, 0.10, 0.11), "rack", 0.014)
    for z, radii, material in ((0.40, (0.143, 0.113, 0.131), "dark_steel"),
                                (0.92, (0.085, 0.094, 0.073, 0.081), "steel"),
                                (1.446, (0.095, 0.079, 0.091, 0.066), "bronze")):
        y = -0.43
        for i, radius in enumerate(radii):
            y += radius
            length = 3.72 + (i % 3) * 0.13
            x = 0.06 - (i % 2) * 0.21
            a.cyl("bar_stock", (x, y, z + radius), radius, length, material, (1, 0, 0), sides=18)
            a.cyl("bar_stock", (x + length / 2 + 0.0008, y, z + radius), radius * 0.74,
                  0.003, "steel" if material != "bronze" else "kraft_light", (1, 0, 0), sides=16, bevel=0)
            y += radius + 0.015


def seal_kit_store(a):
    rack_posts(a, "store_uprights", 1.89, 0.63, 2.10)
    a.box("store_uprights", (0, 0.312, 1.095), (1.87, 0.046, 1.94), "sage", 0.012)
    for level, z in enumerate((0.21, 0.65, 1.095, 1.52)):
        shelf(a, "bin_shelves", 1.94, 0.67, z)
        for i in range(4):
            x = (i - 1.5) * 0.444
            color = ("machine", "machine", "slate", "orange")[min(level, 3)]
            bin_box(a, "seal_kit_bins", x, -0.003, z + 0.038, 0.405, 0.60, 0.235, color)
            if level != 1 or i != 2:
                for n in range(2):
                    xx, yy = x + 0.065 * (n * 2 - 1), 0.011 + n * 0.16
                    ring = [(xx + cos(j * pi / 8) * 0.064, yy + sin(j * pi / 8) * 0.064, z + 0.109)
                            for j in range(17)]
                    a.pipe("o_ring_kits", ring, 0.012, "rubber", sides=6)
    a.box("store_uprights", (0, -0.309, 1.961), (1.94, 0.10, 0.15), "rack", 0.013)
    a.plate("store_uprights", (0, -0.367, 1.957), 0.51, 0.104, "SEAL KITS", "cream")


def timber_pallet(a, name, x, y, z=0):
    for xx in (-0.486, 0, 0.486):
        a.box(name, (x + xx, y, z + 0.014), (0.127, 0.80, 0.028), "wood", 0.006)
        for yy in (-0.338, 0, 0.338):
            a.box(name, (x + xx, y + yy, z + 0.064), (0.127, 0.12, 0.076), "wood", 0.007)
    for yy in (-0.342, 0, 0.342):
        a.box(name, (x, y + yy, z + 0.112), (1.20, 0.115, 0.028), "wood", 0.006)
    for i, xx in enumerate((-0.54, -0.278, 0, 0.278, 0.54)):
        w = (0.120, 0.171, 0.154, 0.171, 0.120)[i]
        a.box(name, (x + xx, y, z + 0.143), (w, 0.80, 0.033),
              "wood_light" if i % 2 == 0 else "wood", 0.006)
        for yy in (-0.344, 0, 0.344):
            fasteners(a, name, [(x + xx - 0.024, y + yy, z + 0.160),
                               (x + xx + 0.024, y + yy, z + 0.160)], 0.006, "dark_steel")


def pallet(a):
    timber_pallet(a, "timber_deck", 0, 0)


def shipping_dock(a):
    door_width = 2.62
    x = -0.31
    y = 0.53
    n = "dock_wall"
    a.box(n, (x, y + 0.13, 3.18), (3.51, 0.44, 0.39), "wall", 0.025)
    for xx in (x - 1.53, x + 1.53):
        a.box(n, (xx, y + 0.11, 1.49), (0.42, 0.42, 2.98), "wall", 0.025)
        a.box(n, (xx, y - 0.104, 0.26), (0.42, 0.060, 0.51), "slate", 0.012)
    a.box(n, (x, y + 0.135, 1.56), (2.68, 0.076, 2.94), "frame", 0.014)
    a.box(n, (x, y - 0.04, 2.978), (door_width + 0.23, 0.41, 0.40), "rack", 0.029, segments=2)
    for xx in (x - 1.37, x + 1.37):
        a.box(n, (xx, y - 0.052, 1.45), (0.146, 0.185, 2.89), "rubber", 0.023)
        a.box(n, (xx, y - 0.143, 1.48), (0.096, 0.014, 2.78), "dark_steel", 0.004)
    a.plate(n, (x, y - 0.261, 2.986), 0.62, 0.158, "DOCK 01", "cream")
    a.box(n, (x, y - 0.107, 0.060), (door_width, 0.50, 0.12), "dark_steel", 0.013)
    hazard_bar(a, n, x, y - 0.363, 0.044, 2.52, 0.075, 14)

    door = "door"
    a.pivot(door, (x, y, 0.142))
    for i in range(18):
        z = 0.182 + i * 0.148
        a.box(door, (x, y, z), (door_width, 0.072, 0.151),
              "sage" if i % 3 else "dark_steel", 0.008)
        a.box(door, (x, y - 0.045, z + 0.054), (door_width, 0.026, 0.027), "steel", 0.005)
    a.box(door, (x, y - 0.034, 0.16), (door_width, 0.081, 0.14), "rack", 0.011)
    a.box(door, (x + 0.42, y - 0.082, 0.31), (0.32, 0.051, 0.068), "frame", 0.012)
    for xx in (x - 1.53, x + 1.53):
        a.cyl("dock_bollards", (xx, y - 0.55, 0.026), 0.132, 0.052, "rack", sides=16)
        a.cyl("dock_bollards", (xx, y - 0.55, 0.45), 0.090, 0.88, "yellow", sides=16, bevel=0.015)
        a.cyl("dock_bollards", (xx, y - 0.55, 0.694), 0.092, 0.113, "rubber", sides=16)
    a.box("status_panel", (x + 1.545, y - 0.16, 1.47), (0.135, 0.12, 0.27), "frame", 0.017)
    for zz, color in ((1.53, "red"), (1.43, "green")):
        a.cyl("status_panel", (x + 1.545, y - 0.228, zz), 0.036, 0.037,
              color, (0, 1, 0), sides=12)

    for xx, yy in ((-1.55, -1.56), (0.97, -1.58)):
        timber_pallet(a, "staging_pallets", xx, yy)
    for dx in (-0.285, 0.285):
        for dy in (-0.183, 0.183):
            carton(a, "staged_cartons", -1.55 + dx, -1.56 + dy, 0.16, 0.54, 0.34, 0.37)
    carton(a, "staged_cartons", -1.55, -1.55, 0.535, 0.84, 0.60, 0.34)
    carton(a, "staged_cartons", 0.98, -1.58, 0.16, 0.99, 0.66, 0.59)
    for xband in (0.66, 1.27):
        a.box("cargo_straps", (xband, -1.58, 0.754), (0.041, 0.68, 0.012), "slate", 0.003)
        for yband in (-1.922, -1.239):
            a.box("cargo_straps", (xband, yband, 0.46), (0.041, 0.013, 0.59), "slate", 0.003)


def forklift(a):
    body = "counterweight_body"
    a.box(body, (0, 0.22, 0.42), (1.23, 1.86, 0.34), "frame", 0.075, segments=2)
    a.box(body, (0, 0.77, 0.63), (1.29, 0.91, 0.62), "yellow", 0.115, segments=2)
    a.box(body, (0, 0.62, 0.942), (1.15, 0.55, 0.123), "yellow", 0.048, segments=2)
    a.box(body, (0, 1.227, 0.483), (1.11, 0.085, 0.16), "rubber", 0.027)
    for side in (-1, 1):
        x = side * 0.58
        a.box(body, (x, -0.24, 0.525), (0.217, 0.64, 0.21), "yellow", 0.048, segments=2)
        a.box(body, (side * 0.466, 0.26, 0.508), (0.27, 0.49, 0.10), "dark_steel", 0.014)
        a.box(body, (side * 0.607, 0.22, 0.406), (0.13, 0.28, 0.063), "steel", 0.013)
        a.box(body, (side * 0.636, 0.775, 0.702), (0.021, 0.42, 0.245), "frame", 0.016)
        for i in range(5):
            a.box(body, (side * 0.651, 0.777, 0.627 + i * 0.039),
                  (0.019, 0.303, 0.015), "dark_steel", 0.004)
        a.box(body, (side * 0.435, 1.210, 0.828), (0.23, 0.067, 0.088), "red", 0.015)

    for label, y, radius, width in (("drive_wheels", -0.48, 0.333, 0.238),
                                     ("steering_wheels", 0.81, 0.262, 0.170)):
        for side, lr in ((-1, "left"), (1, "right")):
            x = side * 0.542
            n = lr + "_" + label
            a.pivot(n, (x, y, radius))
            a.cyl(n, (x, y, radius), radius, width, "rubber", (1, 0, 0), sides=24, bevel=0.035)
            for i in range(16):
                angle = i * pi / 8
                yy = y + cos(angle) * (radius - 0.006)
                zz = radius + sin(angle) * (radius - 0.006)
                a.box(n, (x, yy, zz), (width * 0.77, 0.020, 0.036), "frame", 0.002,
                      rotation=(angle, 0, 0))
            a.cyl(n, (x + side * (width / 2 + 0.002), y, radius), radius * 0.61, 0.03,
                  "dark_steel", (1, 0, 0), sides=20)
            a.cyl(n, (x + side * (width / 2 + 0.026), y, radius), radius * 0.29, 0.031,
                  "steel", (1, 0, 0), sides=16)
            fasteners(a, n, [(x + side * (width / 2 + 0.021), y + radius * 0.46 * cos(i * pi / 3),
                              radius + radius * 0.46 * sin(i * pi / 3)) for i in range(6)],
                      0.018, "steel", (1, 0, 0))

    guard = "operator_guard"
    for x in (-0.49, 0.49):
        a.beam(guard, (x, 0.77, 0.78), (x, 0.61, 2.21), 0.092, 0.104, "frame", 0.013)
        a.beam(guard, (x, -0.43, 0.58), (x, -0.54, 2.21), 0.092, 0.104, "frame", 0.013)
        a.box(guard, (x, 0.036, 2.22), (0.104, 1.34, 0.102), "frame", 0.015)
        a.box(guard, (x, -0.51, 1.982), (0.14, 0.11, 0.089), "steel", 0.012)
    for i in range(7):
        a.box(guard, (0, -0.55 + i * 0.199, 2.221), (1.00, 0.068, 0.061), "rack", 0.010)
    a.cyl("signal_light", (0.45, 0.42, 2.293), 0.059, 0.064, "frame", sides=14)
    a.cyl("signal_light", (0.45, 0.42, 2.34), 0.060, 0.060, "yellow", sides=16, bevel=0.012)
    a.box("operator_controls", (0.018, 0.472, 0.945), (0.438, 0.383, 0.131), "rubber", 0.053, segments=2)
    a.box("operator_controls", (0.018, 0.64, 1.138), (0.400, 0.126, 0.36), "rubber", 0.049,
          rotation=(-0.18, 0, 0), segments=2)
    a.box("operator_controls", (0.018, 0.672, 1.373), (0.25, 0.099, 0.124), "rubber", 0.027)
    a.box("status_panel", (0, -0.37, 0.951), (0.70, 0.34, 0.209), "frame", 0.033)
    a.box("status_panel", (0.22, -0.329, 1.071), (0.16, 0.105, 0.030), "screen", 0.007)
    a.beam("operator_controls", (-0.091, -0.335, 1.022), (-0.091, -0.233, 1.262), 0.051, 0.047, "dark_steel")
    wheel = [(-0.091 + cos(i * pi / 12) * 0.153, -0.227 + sin(i * pi / 12) * 0.127,
              1.273 + sin(i * pi / 12) * 0.054) for i in range(25)]
    a.pipe("operator_controls", wheel, 0.021, "rubber", sides=8)
    a.beam("operator_controls", (-0.219, -0.227, 1.272), (0.038, -0.227, 1.272), 0.027, 0.029, "rubber")
    for i in range(3):
        x = 0.245 + i * 0.074
        a.beam("operator_controls", (x, -0.13, 0.981), (x, -0.047, 1.198 + i * 0.026),
               0.018, 0.019, "steel", 0.003)
        a.cyl("operator_controls", (x, -0.047, 1.198 + i * 0.026), 0.023, 0.046, "rubber", sides=12)

    mast = "lift_mast"
    a.pivot(mast, (0, -0.719, 0.38))
    for x in (-0.371, 0.371):
        a.box(mast, (x, -0.773, 1.25), (0.113, 0.152, 2.04), "rack", 0.012)
        a.box(mast, (x * 0.77, -0.820, 1.244), (0.051, 0.106, 1.88), "steel", 0.006)
        a.cyl(mast, (x * 0.51, -0.711, 0.95), 0.051, 0.91, "dark_steel", sides=14)
        a.cyl(mast, (x * 0.51, -0.711, 1.52), 0.025, 0.71, "steel", sides=12)
        a.pipe(mast, [(x, -0.639, 0.510), (x * 1.09, -0.609, 0.717), (x * 1.15, -0.526, 0.731),
                      (x * 1.09, -0.387, 0.618)], 0.020, "rubber", sides=8)
    for z in (0.286, 1.104, 2.244):
        a.box(mast, (0, -0.769, z), (0.816, 0.128, 0.091), "rack", 0.013)
    hazard_bar(a, mast, 0, -0.845, 2.244, 0.59, 0.063, 5)

    forks = "fork_carriage"
    a.pivot(forks, (0, -0.895, 0.32))
    a.parent(forks, mast)
    a.box(forks, (0, -0.901, 0.564), (0.945, 0.102, 0.161), "rack", 0.017)
    a.box(forks, (0, -0.911, 0.383), (0.945, 0.089, 0.12), "dark_steel", 0.013)
    for x in (-0.268, 0.268):
        a.box(forks, (x, -0.986, 0.429), (0.131, 0.111, 0.426), "dark_steel", 0.013)
        a.box(forks, (x, -1.452, 0.245), (0.133, 0.941, 0.056), "dark_steel", 0.012)
        a.box(forks, (x, -1.975, 0.238), (0.129, 0.171, 0.038), "steel", 0.011,
              rotation=(-0.12, 0, 0))
    for x in (-0.448, -0.23, 0, 0.23, 0.448):
        a.box(forks, (x, -0.895, 0.813), (0.042, 0.052, 0.488), "frame", 0.008)
    a.box(forks, (0, -0.911, 1.034), (0.95, 0.067, 0.062), "frame", 0.010)


def building_shell(a):
    """Open south/east faces, with separate trusses that can be hidden at runtime."""
    west, east = -24.62, 24.62
    near, far = -9.09, 9.09
    wall = "low_perimeter_walls"
    for i in range(10):
        pitch = (east - west) / 10
        x = west + (i + 0.5) * pitch
        a.box(wall, (x, far, 0.432), (pitch - 0.047, 0.215, 0.864), "wall", 0.014)
        a.box(wall, (x, far, 0.887), (pitch - 0.043, 0.28, 0.065), "sage", 0.009)
    for i in range(4):
        pitch = (far - near) / 4
        y = near + (i + 0.5) * pitch
        height = 0.46 + i * 0.105
        a.box(wall, (west, y, height / 2), (0.22, pitch - 0.045, height), "wall", 0.014)
        a.box(wall, (west, y, height + 0.024), (0.28, pitch - 0.046, 0.056), "sage", 0.009)

    def column(x, y, height=3.56):
        name = "steel_columns"
        a.box(name, (x, y, 0.044), (0.45, 0.38, 0.088), "dark_steel", 0.015)
        a.box(name, (x, y, height / 2 + 0.04), (0.105, 0.227, height), "column", 0.008)
        for dx in (-0.113, 0.113):
            a.box(name, (x + dx, y, height / 2 + 0.04), (0.039, 0.28, height), "column", 0.009)
        fasteners(a, name, [(x + dx, y + dy, 0.093) for dx in (-0.17, 0.17) for dy in (-0.125, 0.125)], 0.025)
        a.box(name, (x, y, height + 0.03), (0.36, 0.31, 0.08), "dark_steel", 0.010)

    xs = [west + 0.33 + i * (east - west - 0.66) / 8 for i in range(9)]
    for x in xs:
        column(x, far - 0.29)
    for y in (-5.74, -0.81, 4.10):
        column(west + 0.33, y)

    n = "edge_trusses"
    for z in (3.34, 3.77):
        a.box(n, (0, far - 0.29, z), (east - west - 0.39, 0.15, 0.115), "column", 0.011)
        a.box(n, (west + 0.33, 1.41, z), (0.15, 14.79, 0.113), "column", 0.011)
    for left, right in zip(xs, xs[1:]):
        nodes = [left + j * (right - left) / 4 for j in range(5)]
        for i, (x1, x2) in enumerate(zip(nodes, nodes[1:])):
            a.beam(n, (x1, far - 0.29, 3.42 if i % 2 == 0 else 3.71),
                   (x2, far - 0.29, 3.71 if i % 2 == 0 else 3.42), 0.078, 0.062, "column", 0.006)
    for i in range(12):
        y1 = -5.74 + i * (far - 0.29 + 5.74) / 12
        y2 = -5.74 + (i + 1) * (far - 0.29 + 5.74) / 12
        a.beam(n, (west + 0.33, y1, 3.42 if i % 2 == 0 else 3.71),
               (west + 0.33, y2, 3.71 if i % 2 == 0 else 3.42), 0.075, 0.060, "column", 0.006)
    for x in xs[1:-1]:
        a.beam(n, (x, far - 0.29, 2.95), (x + 0.88, far - 0.29, 3.34), 0.07, 0.066, "column", 0.006)
