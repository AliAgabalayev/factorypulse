"""Validate the public pack and assemble the contact sheet from the actual assets."""

from pathlib import Path
import json
import re

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

from generate_textures import font_file

SOURCE = Path(__file__).resolve().parent
PUBLIC = SOURCE.parent.parent / "public" / "textures"
PAPER = "#F6F4EF"
INK = "#181B1E"
SECONDARY = "#474E56"
RULE = "#D3CEC4"
FLOOR = "#DDD9D0"
STEEL = "#52606D"
RESAMPLING = Image.Resampling.LANCZOS


def open_image(manifest, key, mode=None):
    with Image.open(PUBLIC / manifest[key]["file"]) as image:
        return image.convert(mode) if mode else image.copy()


def validate(manifest):
    public_files = {item.name for item in PUBLIC.iterdir() if item.is_file()}
    expected_files = {entry["file"] for entry in manifest.values()} | {"manifest.json"}
    if public_files != expected_files:
        raise ValueError(f"Manifest/files mismatch: {sorted(public_files ^ expected_files)}")
    total = sum((PUBLIC / filename).stat().st_size for filename in expected_files)
    if total >= 12_000_000:
        raise ValueError(f"Public pack has {total:,} bytes, above the 12 MB limit")

    for key, entry in manifest.items():
        if entry["file"].endswith(".hdr"):
            with (PUBLIC / entry["file"]).open("rb") as hdr:
                header = hdr.read(256)
            if b"FORMAT=32-bit_rle_rgbe" not in header or not re.search(rb"-Y 1024 \+X 2048\n", header):
                raise ValueError(f"{key} is missing a 2048 × 1024 RGBE header")
            continue

        image = open_image(manifest, key)
        if any(dimension not in (1024, 2048) for dimension in image.size):
            raise ValueError(f"{key} has unexpected dimensions {image.size}")
        if entry["type"] == "environment" and image.size != (2048, 1024):
            raise ValueError(f"{key} is not a 2048 × 1024 panorama")
        if entry["type"] == "decal":
            if image.mode != "RGBA":
                raise ValueError(f"{key} has no alpha channel")
            minimum, maximum = image.getchannel("A").getextrema()
            if minimum != 0 or maximum < 200:
                raise ValueError(f"{key} has unusable alpha range {(minimum, maximum)}")
        for axis, wrapping in enumerate(reversed(entry.get("wrap", ("clamp", "clamp")))):
            if wrapping != "repeat":
                continue
            oriented = np.moveaxis(np.asarray(image, dtype=np.float32), axis, 0)
            seam = np.abs(oriented[0] - oriented[-1]).mean()
            nearby = (
                np.abs(np.diff(oriented[:24], axis=0)).mean()
                + np.abs(np.diff(oriented[-24:], axis=0)).mean()
            ) / 2
            if seam > 1.0 + 2 * nearby:
                raise ValueError(f"{key} axis {axis} seam ({seam:.2f}) exceeds nearby deltas ({nearby:.2f})")

    print(f"Validated {len(manifest)} public textures, {total:,} bytes including manifest.")


def repeat_tile(image, size, repeats):
    columns, rows = repeats
    width, height = size
    tile = image.resize((width // columns, height // rows), RESAMPLING)
    result = Image.new(image.mode, size)
    for row in range(rows):
        for column in range(columns):
            result.paste(tile, (column * tile.width, row * tile.height))
    return result


def composite_decal(canvas, image, box):
    x, y, width, height = box
    content = image.crop(image.getchannel("A").getbbox())
    stamp = ImageOps.contain(content, (width, height), RESAMPLING)
    ox, oy = x + (width - stamp.width) // 2, y + (height - stamp.height) // 2
    canvas.paste(stamp, (ox, oy), stamp)


def draw_contact_sheet(manifest):
    canvas = Image.new("RGB", (1664, 1600), PAPER)
    draw = ImageDraw.Draw(canvas)

    def font(pattern, size):
        return ImageFont.truetype(font_file(pattern), size)

    title = font("Noto Sans:style=Condensed Bold", 46)
    section = font("Noto Sans:style=Condensed Bold", 28)
    label = font("JetBrains Mono:style=Medium", 17)
    note = font("Noto Sans:style=Regular", 17)

    def text(position, value, face=label, color=INK):
        draw.text(position, value, font=face, fill=color)

    def rule(y):
        draw.line((48, y, 1616, y), fill=RULE, width=2)

    def panel(x, y, width, height, fill):
        draw.rectangle((x, y, x + width - 1, y + height - 1), fill=fill, outline=RULE)

    text((48, 28), "FactoryPulse", title)
    text((48, 86), "TEXTURE CONTACT SHEET", label, SECONDARY)
    text((1100, 85), "PBR REFLECTIONS  /  MATERIALS  /  DECALS", label, SECONDARY)
    rule(126)

    albedo = open_image(manifest, "concrete_albedo", "RGB")
    canvas.paste(repeat_tile(albedo, (510, 510), (2, 2)), (48, 151))
    rendered = open_image(manifest, "factory_environment_ldr", "RGB")
    panorama = rendered.resize((1034, 517), RESAMPLING)
    canvas.paste(panorama, (582, 151))
    text((48, 675), "Concrete albedo · 2 × 2 UV repeat")
    text((582, 675), "Factory hall · AgX PNG fallback, same HDR capture")
    rule(712)

    text((48, 724), "Material maps", section)
    swatches = (
        ("concrete_roughness", "Concrete roughness"),
        ("concrete_normal", "Concrete normal +Y"),
        ("steel_grime", "Painted steel grime"),
        ("steel_roughness", "Painted steel roughness"),
        ("hazard_stripe", "Hazard stripe"),
    )
    for index, (key, title_text) in enumerate(swatches):
        x = 48 + 315 * index
        width, height = 308, 137
        image = open_image(manifest, key, "RGB")
        preview = image.crop((176, 258, 848, 558))
        canvas.paste(preview.resize((width, height), RESAMPLING), (x, 770))
        text((x, 918), title_text)

    rule(953)
    text((48, 964), "Painted floor markings", section)
    for x, width in ((48, 780), (845, 771)):
        panel(x, 1009, width, 319, FLOOR)
        backing = albedo.crop((264, 248, 990, 556)).resize((width - 2, 317), RESAMPLING)
        canvas.paste(backing, (x + 1, 1010))

    keys = ("zone_l1", "zone_l2", "zone_l3", "zone_raw_stock", "zone_shipping")
    for index, key in enumerate(keys):
        y = 1021 + 59 * index
        decal = open_image(manifest, key, "RGBA")
        composite_decal(canvas, decal, (72, y, 725, 43))

    examples = (
        ("lane_solid", "Solid lane", (877, 1031, 309, 17)),
        ("lane_dashed", "Dashed lane", (1258, 1031, 311, 17)),
        ("walkway_arrow", "Walkway arrow", (862, 1147, 151, 68)),
        ("walkway_chevrons", "Flow chevrons", (1032, 1147, 166, 68)),
        ("keep_out_hatching", "Keep-out hatching", (1225, 1116, 355, 134)),
    )
    for key, title_text, box in examples:
        composite_decal(canvas, open_image(manifest, key, "RGBA"), box)
        x, y, _, height = box
        text((x, y + height + 11), title_text, note)
    rule(1350)

    text((48, 1362), "Engraved machine plates", section)
    plates = (key for key, entry in manifest.items() if entry.get("label", "").startswith("M"))
    for index, key in enumerate(plates):
        x = 48 + 262 * index
        panel(x, 1409, 250, 146, STEEL)
        composite_decal(canvas, open_image(manifest, key, "RGBA"), (x + 12, 1418, 226, 128))

    canvas.save(SOURCE / "contact.png", optimize=True)


def main():
    manifest = json.loads((PUBLIC / "manifest.json").read_text(encoding="utf-8"))
    validate(manifest)
    draw_contact_sheet(manifest)


if __name__ == "__main__":
    main()
