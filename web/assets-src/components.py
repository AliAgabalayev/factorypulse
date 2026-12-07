"""Reusable plant components with consistent process dimensions."""

from math import cos, pi, sin


def flange(a, name, point, radius, bore, length, color, sides=16):
    """Machined annular flange around local X."""
    x, y, z = point
    profile = [(-length / 2, radius), (length / 2, radius),
               (length / 2, bore), (-length / 2, bore)]
    vertices = [(x + xx, y + r * cos(i * 2 * pi / sides), z + r * sin(i * 2 * pi / sides))
                for xx, r in profile for i in range(sides)]
    faces, smooth = [], []
    for row in range(4):
        next_row = (row + 1) % 4
        for i in range(sides):
            nxt = (i + 1) % sides
            faces.append((row * sides + i, row * sides + nxt,
                          next_row * sides + nxt, next_row * sides + i))
            smooth.append(row % 2 == 0)
    a.add(name, vertices, faces, color, smooth)


def valve(a, name, x, y, z, scale=1.0, coat="bronze"):
    """0.46 m flanged valve casting with a bonnet and machined bore."""
    flange_color = "steel" if coat == "bronze" else coat
    for side in (-1, 1):
        a.cyl(name, (x + side * 0.129 * scale, y, z), 0.088 * scale, 0.125 * scale,
              coat, (1, 0, 0), sides=14)
        flange(a, name, (x + side * 0.212 * scale, y, z),
               0.117 * scale, 0.057 * scale, 0.036 * scale, flange_color)
    a.cyl(name, (x, y, z), 0.125 * scale, 0.212 * scale, coat, (1, 0, 0), sides=16)
    a.cyl(name, (x, y, z + 0.110 * scale), 0.067 * scale, 0.15 * scale, coat, sides=14)
    a.cyl(name, (x, y, z + 0.174 * scale), 0.084 * scale, 0.038 * scale,
          flange_color, sides=14)
    a.box(name, (x, y, z + 0.203 * scale), (0.074 * scale, 0.058 * scale, 0.028 * scale),
          "dark_steel", 0.005 * scale)
