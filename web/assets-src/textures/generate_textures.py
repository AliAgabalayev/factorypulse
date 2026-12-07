"""Generate FactoryPulse's material maps, painted decals, and texture manifest."""

from functools import lru_cache
from pathlib import Path
import json
import subprocess

import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageFilter, ImageFont

SOURCE = Path(__file__).resolve().parent
PUBLIC = SOURCE.parent.parent / "public" / "textures"
TILE = 1024
SQUARE = (TILE, TILE)
WIDE = (2048, 1024)
CONCRETE = "#DDD9D0"
LANE = "#C9A23F"
STENCIL = "#C6C0B5"
HAZARD_YELLOW = "#D19A2A"
HAZARD_DARK = "#2C3238"

ZONES = {
    "zone_l1": ("L1 · MEXANİKİ EMAL", [4.0, 2.0]),
    "zone_l2": ("L2 · YIĞIM VƏ SINAQ", [4.0, 2.0]),
    "zone_l3": ("L3 · ÖRTÜK VƏ QABLAŞDIRMA", [4.0, 2.0]),
    "zone_raw_stock": ("XAMMAL", [2.1, 1.05]),
    "zone_shipping": ("GÖNDƏRİŞ", [2.3, 1.15]),
}
MACHINES = ("M101", "M102", "M201", "M202", "M301", "M302")


def rgb(hex_code):
    return np.array(ImageColor.getrgb(hex_code), dtype=np.float32)


def quantize(values):
    return np.clip(np.rint(values), 0, 255).astype(np.uint8)


def grid(size):
    width, height = size
    return np.ogrid[:height, :width]


def ring_distance(coordinate, center, length):
    return (coordinate - center + length / 2) % length - length / 2


def noise(size, cells, rng):
    """Periodic bicubic value noise, including the interpolation at the seam."""
    count_x, count_y = cells
    if size[0] % count_x or size[1] % count_y:
        raise ValueError(f"Grid {cells} must divide image {size}")
    field = rng.normal(0, 1, (count_y, count_x)).astype(np.float32)
    padded = Image.fromarray(np.pad(field, 2, mode="wrap"))
    step_x, step_y = size[0] // count_x, size[1] // count_y
    upsampled = padded.resize(
        ((count_x + 4) * step_x, (count_y + 4) * step_y), Image.Resampling.BICUBIC
    )
    return np.asarray(upsampled)[2 * step_y:2 * step_y + size[1], 2 * step_x:2 * step_x + size[0]]


def save(values, name, jpeg=False):
    image = Image.fromarray(quantize(values))
    if jpeg:
        image.save(PUBLIC / f"{name}.jpg", quality=91, subsampling=0, optimize=True)
    else:
        image.save(PUBLIC / f"{name}.png", optimize=True)


def concrete_maps():
    rng = np.random.default_rng(12694)
    yy, xx = grid(SQUARE)
    cloud = noise(SQUARE, (8, 8), rng)
    trowel = noise(SQUARE, (32, 32), rng)
    aggs = noise(SQUARE, (256, 256), rng)
    pores = np.maximum(aggs - 1.25, 0)
    scrapes = np.zeros((TILE, TILE), dtype=np.float32)
    stain = np.zeros_like(scrapes)

    for cx, cy, width, length, angle, strength in (
        (180, 330, 84, 43, 0.50, 0.77),
        (410, 220, 56, 32, -0.28, 0.65),
        (650, 98, 92, 30, -0.12, 0.45),
        (805, 660, 26, 48, 0.50, 0.9),
        (81, 819, 45, 73, -0.42, 0.5),
        (560, 990, 82, 35, 0.12, 0.54),
        (439, 651, 14, 23, 0.65, 0.65),
        (932, 471, 38, 34, -0.35, 0.64),
    ):
        dx = ring_distance(xx, cx, TILE)
        dy = ring_distance(yy, cy, TILE)
        along = (dx * np.cos(angle) + dy * np.sin(angle)) / width
        across = (dy * np.cos(angle) - dx * np.sin(angle)) / length
        stain += strength * np.exp(-0.5 * (along ** 2 + across ** 2))
    stain *= np.clip(0.82 + 0.13 * trowel + 0.10 * cloud, 0.25, 1.2)

    # Restrained rubber scuffs from handling traffic. Each tapers along its length.
    for cx, cy in ((416, 517), (446, 510), (538, 548), (584, 549), (892, 890), (903, 921)):
        dx = ring_distance(xx, cx, TILE)
        dy = ring_distance(yy, cy, TILE)
        across = dy - 0.19 * dx - 0.003 * dx ** 2
        scrapes += np.exp(-0.5 * ((dx / 24) ** 2 + (across / 2.4) ** 2))

    # Saw-cut joints are narrow grooves with a slightly worn arris.
    waviness = 0.33 * trowel
    cross_joint = ring_distance(xx, 207 + waviness, TILE)
    long_joint = ring_distance(yy, 700 + waviness, TILE)
    joint = np.minimum(np.abs(cross_joint), np.abs(long_joint))
    core = np.exp(-0.5 * (joint / 1.18) ** 2)
    shoulder = np.exp(-0.5 * (joint / 2.8) ** 2)
    rim = np.exp(-0.5 * ((joint - 3.3) / 1.45) ** 2)
    tones = 1.75 * cloud + 1.7 * trowel + 1.1 * aggs - 1.0 * pores
    tones += -8.0 * stain - 5.2 * scrapes - 15.0 * core - 6.0 * shoulder + 2.4 * rim
    albedo = rgb(CONCRETE) + tones[..., None]
    albedo += stain[..., None] * np.array([0.0, -0.9, -2.6])
    save(albedo, "concrete_albedo", jpeg=True)

    roughness = 224 + 3.0 * cloud + 2.2 * trowel
    roughness += 2.0 * aggs + 4.5 * stain - 3.5 * scrapes + 11.0 * core
    save(np.clip(roughness, 200, 244), "concrete_roughness")

    relief = 0.28 * trowel + 0.11 * aggs - 0.19 * pores - 1.3 * shoulder + 0.08 * rim
    normal_x = -0.5 * (np.roll(relief, -1, axis=1) - np.roll(relief, 1, axis=1))
    # Image rows increase downwards, opposite to the texture's +V axis.
    normal_y = 0.5 * (np.roll(relief, -1, axis=0) - np.roll(relief, 1, axis=0))
    normal_z = np.ones_like(normal_x)
    vector = np.stack((normal_x, normal_y, normal_z), axis=-1)
    lengths = np.linalg.norm(vector, axis=-1, keepdims=True)
    save(127.5 + 127.5 * vector / lengths, "concrete_normal")


def steel_maps():
    rng = np.random.default_rng(331)
    cloud = noise(SQUARE, (8, 8), rng)
    drip = noise(SQUARE, (64, 8), rng)
    orange_peel = noise(SQUARE, (256, 256), rng)
    dust = np.clip(0.28 + 0.20 * cloud + 0.16 * drip, 0, 1)
    save(255 - 20 * dust - 1.8 * np.maximum(orange_peel, 0), "steel_grime")
    save(np.clip(116 + 19 * dust + 3.2 * orange_peel, 107, 149), "steel_roughness")


def hazard_tile():
    yy, xx = grid(SQUARE)
    rng = np.random.default_rng(130)
    medium = noise(SQUARE, (32, 32), rng)
    fine = noise(SQUARE, (256, 256), rng)
    period = TILE / 4
    signed_distance = period / 4 - np.abs((xx + yy + 0.45 * medium) % period - period / 2)
    band = np.clip(signed_distance + 0.5, 0, 1)[..., None]
    ochre = rgb(HAZARD_YELLOW)
    graphite = rgb(HAZARD_DARK)
    result = graphite + band * (ochre - graphite)
    result += (1.7 * medium + 1.1 * fine)[..., None]
    save(result, "hazard_stripe", jpeg=True)


def painted(alpha, name, color, seed):
    rng = np.random.default_rng(seed)
    mask = np.asarray(alpha, dtype=np.float32) / 255
    wear = noise(alpha.size, (32, 32), rng)
    fine = noise(alpha.size, (256, 256), rng)
    islands = np.maximum(wear - 0.95, 0) * np.maximum(fine - 0.15, 0)
    opacity = np.clip(0.99 - 0.018 * np.abs(wear) - 0.09 * islands, 0.64, 1)
    pixels = np.empty((*mask.shape, 4), dtype=np.uint8)
    pixels[..., :3] = quantize(rgb(color) + (1.9 * wear + 0.8 * fine)[..., None])
    pixels[..., 3] = quantize(255 * mask * opacity)
    # Keep edge colors under transparent pixels for filtered decals.
    pixels[..., :3][pixels[..., 3] == 0] = ImageColor.getrgb(color)
    save(pixels, name)


def lane_and_direction_decals():
    width, height = WIDE
    lane = Image.new("L", WIDE)
    ImageDraw.Draw(lane).rectangle((0, 440, width - 1, 583), fill=255)
    painted(lane, "lane_solid", LANE, 207)

    lane = Image.new("L", WIDE)
    draw = ImageDraw.Draw(lane)
    for start, stop in ((156, 866), (1180, 1890)):
        draw.rectangle((start, 440, stop, 583), fill=255)
    painted(lane, "lane_dashed", LANE, 207)

    arrow = Image.new("L", SQUARE)
    ImageDraw.Draw(arrow).polygon(
        ((138, 447), (560, 447), (560, 306), (867, 512),
         (560, 718), (560, 577), (138, 577)), fill=255
    )
    painted(arrow, "walkway_arrow", LANE, 830)

    chevron = Image.new("L", SQUARE)
    draw = ImageDraw.Draw(chevron)
    for x in (244, 496):
        draw.polygon(
            ((x, 299), (x + 136, 299), (x + 298, 512), (x + 136, 725),
             (x, 725), (x + 163, 512)), fill=255
        )
    painted(chevron, "walkway_chevrons", LANE, 613)

    hatch = Image.new("L", WIDE)
    draw = ImageDraw.Draw(hatch)
    for left in range(-512, 2048, 270):
        draw.polygon(
            ((left, 865), (left + 67, 865), (left + 591, 159), (left + 524, 159)),
            fill=212,
        )
    trim = Image.new("L", WIDE)
    trim_draw = ImageDraw.Draw(trim)
    trim_draw.rectangle((72, 158, width - 73, height - 159), fill=255)
    clipped = Image.fromarray(np.minimum(np.asarray(hatch), np.asarray(trim)))
    ImageDraw.Draw(clipped).rectangle((56, 140, width - 57, height - 141), outline=255, width=20)
    painted(clipped, "keep_out_hatching", LANE, 75)


@lru_cache
def font_file(pattern):
    return subprocess.check_output(
        ["fc-match", "-f", "%{file}", f"{pattern}:lang=az"], text=True
    ).strip()


def zone_stencil(name, label, seed):
    width, height = WIDE
    font_path = font_file("Noto Sans:style=Condensed Bold")
    point_size = {"zone_raw_stock": 285, "zone_shipping": 272}.get(name, 184)
    font = ImageFont.truetype(font_path, point_size)
    fit = min(1, 1870 / font.getlength(label))
    font = ImageFont.truetype(font_path, int(point_size * fit))
    left, top, right, bottom = font.getbbox(label)
    x = round((width - right + left) / 2 - left)
    y = round((height - bottom + top) / 2 - top)
    mask = Image.new("L", WIDE)
    draw = ImageDraw.Draw(mask)
    draw.text((x, y), label, font=font, fill=255)
    for index, letter in enumerate(label):
        if letter not in "ABDPQRÖO":
            continue
        start = x + font.getlength(label[:index + 1]) - font.getlength(letter)
        l, t, r, b = font.getbbox(letter)
        cut_y = round(y + t + (b - t) * (0.67 if letter == "Ö" else 0.49))
        cut_x = round(start + l + (r - l) * 0.60)
        draw.rectangle((cut_x, cut_y, round(start + r), cut_y + 4), fill=0)
    painted(mask, name, STENCIL, seed)


def nameplate(machine):
    width, height = WIDE
    yy, xx = grid(WIDE)
    rng = np.random.default_rng(941)
    mask = Image.new("L", WIDE)
    draw = ImageDraw.Draw(mask)
    plate_box = (47, 78, width - 48, height - 79)
    draw.rounded_rectangle(plate_box, radius=39, fill=255)
    parts = Image.new("RGB", WIDE, "#BAC0C3")
    draw = ImageDraw.Draw(parts)
    draw.rounded_rectangle(plate_box, radius=39, fill="#606769")
    draw.rounded_rectangle((54, 85, width - 55, height - 86), radius=34, fill="#D4D7D6")
    draw.rounded_rectangle((65, 96, width - 66, height - 97), radius=30, fill="#A7ADB0")
    draw.rounded_rectangle((77, 107, width - 78, height - 108), radius=26, fill="#BDC2C4")
    draw.rounded_rectangle(
        (117, 146, width - 118, height - 147), radius=14, outline="#949B9F", width=4
    )

    for x in (226, width - 227):
        y = height // 2
        for radius, color in ((42, "#737D80"), (35, "#D5D8D6"), (29, "#A6ACAD")):
            draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=color)
        draw.line((x - 18, y + 9, x + 18, y - 9), fill="#687174", width=9)
        draw.line((x - 16, y + 14, x + 20, y - 4), fill="#C1C5C4", width=4)

    font_path = font_file("JetBrains Mono:style=Bold")
    font = ImageFont.truetype(font_path, 500)
    l, t, r, b = font.getbbox(machine)
    origin = ((width - r - l) // 2, (height - b - t) // 2)
    draw.text((origin[0] + 4, origin[1] + 6), machine, font=font, fill="#E0E1DD")
    draw.text((origin[0], origin[1]), machine, font=font, fill="#4B5356")
    draw.text((origin[0], origin[1] - 2), machine, font=font, fill="#444B4E")

    brush = 0.80 * noise(WIDE, (8, 512), rng) + 0.55 * rng.normal(0, 1, (height, 1))
    broad = 2.3 * np.cos(2 * np.pi * (xx / width - 0.29)) - 1.6 * yy / height
    pixels = np.asarray(parts).astype(np.float32) + (brush + broad)[..., None]
    alpha = np.asarray(mask)
    pixels[alpha == 0] = ImageColor.getrgb("#BAC0C3")
    save(np.dstack((pixels, alpha)), f"nameplate_{machine.lower()}")


def manifest():
    entries = {}

    def entry(name, extension, kind, repeat, use, **metadata):
        entries[name] = {
            "file": f"{name}.{extension}",
            "type": kind,
            "repeat": repeat,
            "use": use,
            **metadata,
        }

    concrete = {"tileMeters": [6, 6], "wrap": ["repeat", "repeat"]}
    entry("concrete_albedo", "jpg", "albedo", [4, 4],
          "Warm poured floor slab. Use a white material tint to retain the base color.",
          colorSpace="srgb", **concrete)
    entry("concrete_roughness", "png", "roughness", [4, 4],
          "Match the albedo UVs. Set the scalar roughness to 1 so the map targets 0.88.",
          colorSpace="linear", **concrete)
    entry("concrete_normal", "png", "normal", [4, 4],
          "Match the albedo UVs. Tangent-space OpenGL +Y. Start with normalScale of 0.45.",
          colorSpace="linear", **concrete)
    entry("hazard_stripe", "jpg", "albedo", [1, 1],
          "Diagonal ochre and graphite guard bands. Repeat along the long edge of a beam or curb.",
          colorSpace="srgb", wrap=["repeat", "repeat"])
    entry("steel_grime", "png", "grime", [1, 1],
          "Linear grayscale multiplier for painted enclosure color. White is clean paint.",
          colorSpace="linear", wrap=["repeat", "repeat"])
    entry("steel_roughness", "png", "roughness", [1, 1],
          "Linear grayscale roughness near 0.48. Sample green and set scalar roughness to 1.",
          colorSpace="linear", wrap=["repeat", "repeat"])

    def decal(name, use, meters, wrap=("clamp", "clamp"), **metadata):
        entry(name, "png", "decal", [1, 1], use, suggestedSizeM=meters,
              colorSpace="srgb", alpha="straight", wrap=list(wrap), **metadata)

    decal("lane_solid", "Solid aisle edge, horizontal along U. Paint is 0.14 m wide at this scale.",
          [4, 1], ("repeat", "clamp"))
    decal("lane_dashed", "Dashed fork-lane edge, horizontal along U. Paint is 0.14 m wide.",
          [4, 1], ("repeat", "clamp"))
    decal("walkway_arrow", "Walkway direction. Points right in UV space, toward +U.", [1.25, 1.25])
    decal("walkway_chevrons", "Paired flow chevrons pointing toward +U.", [1.2, 1.2])
    decal("keep_out_hatching", "Bounded diagonal safety hatch for a marked exclusion area.", [3.6, 1.8])
    for name, (label, size) in ZONES.items():
        decal(name, "Subtle matte floor stencil, centered in the plane.", size, label=label)
    for machine in MACHINES:
        decal(f"nameplate_{machine.lower()}", "Engraved brushed-metal ID plate for the machine fascia.",
              [0.42, 0.21], label=machine)
    # The PNG is usable by the scene's generic image loader.
    entry("factory_environment_ldr", "png", "environment", [1, 1],
          "AgX display-referred fallback for standard image loaders.",
          colorSpace="srgb", projection="equirectangular", suggestedIntensity=0.30)
    entry("factory_environment", "hdr", "environment", [1, 1],
          "Radiance RGBE panorama for PMREM and scene.environment. Keep the stage background separate.",
          colorSpace="linear", projection="equirectangular", suggestedIntensity=0.35,
          fallback="factory_environment_ldr")

    (PUBLIC / "manifest.json").write_text(
        json.dumps(entries, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def main():
    PUBLIC.mkdir(parents=True, exist_ok=True)
    concrete_maps()
    steel_maps()
    hazard_tile()
    lane_and_direction_decals()
    for seed, (name, (label, _)) in enumerate(ZONES.items(), start=241):
        zone_stencil(name, label, seed)
    for machine in MACHINES:
        nameplate(machine)
    manifest()


if __name__ == "__main__":
    main()
