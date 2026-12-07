"""Render the 800 × 600 overview from the individual Blender studio previews."""

from pathlib import Path
import sys
import bpy

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_assets import REGISTRY, RENDERS, linear_rgb, reset_scene


LABELS = {
    "cnc_centre": "CNC centre",
    "hydro_test_rig": "Hydro-test rig",
    "assembly_cell": "Assembly cell",
    "powder_coat_line": "Powder-coat line",
    "pack_station": "Pack station",
    "wip_rack": "WIP rack",
    "cure_rack": "Cure rack",
    "conveyor": "4 m conveyor",
    "raw_stock": "Raw stock",
    "seal_kit_store": "Seal-kit store",
    "shipping_dock": "Shipping dock",
    "pallet": "Pallet",
    "forklift": "Forklift",
    "building_shell": "Building cutaway",
}


def emission(name, color=None, picture=None):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    nodes.clear()
    output = nodes.new("ShaderNodeOutputMaterial")
    emitter = nodes.new("ShaderNodeEmission")
    if picture:
        source = nodes.new("ShaderNodeTexImage")
        source.image = bpy.data.images.load(str(picture))
        mat.node_tree.links.new(source.outputs["Color"], emitter.inputs["Color"])
    else:
        emitter.inputs["Color"].default_value = (*linear_rgb(color), 1)
    mat.node_tree.links.new(emitter.outputs["Emission"], output.inputs["Surface"])
    return mat


def rectangle(x, y, w, h, z, mat, v_range=None):
    bpy.ops.mesh.primitive_plane_add(size=2, location=(x + w / 2 - 400, 300 - y - h / 2, z))
    obj = bpy.context.object
    obj.scale = (w / 2, h / 2, 1)
    obj.data.materials.append(mat)
    if v_range:
        low, high = v_range
        for point in obj.data.uv_layers.active.data:
            point.uv.y = low + point.uv.y * (high - low)


def lettering(label, x, y, size, mat, align="LEFT"):
    curve = bpy.data.curves.new(label, "FONT")
    curve.body = label
    curve.size = size
    curve.align_x = align
    curve.align_y = "CENTER"
    obj = bpy.data.objects.new(label, curve)
    obj.location = (x - 400, 300 - y, 2)
    curve.materials.append(mat)
    bpy.context.collection.objects.link(obj)


def main():
    missing = [name for name in REGISTRY if not (RENDERS / (name + ".png")).is_file()]
    if missing:
        raise FileNotFoundError("Preview PNGs are missing: " + ", ".join(missing))
    reset_scene()
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_EEVEE_NEXT"
    scene.eevee.taa_render_samples = 16
    scene.view_settings.view_transform = "Standard"
    scene.render.resolution_x = 800
    scene.render.resolution_y = 600
    scene.render.resolution_percentage = 100
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.file_format = "PNG"
    scene.render.filepath = str(RENDERS / "contact_sheet.png")

    lens = bpy.data.cameras.new("Contact sheet camera")
    lens.type = "ORTHO"
    lens.ortho_scale = 800
    lens.clip_end = 100
    camera = bpy.data.objects.new("Contact sheet camera", lens)
    camera.location.z = 15
    bpy.context.collection.objects.link(camera)
    scene.camera = camera

    paper = emission("Drafting paper", "efebe3")
    card = emission("Sample border", "f8f6f0")
    line = emission("Rule", "c7c1b6")
    ink = emission("Graphite", "222c31")
    muted = emission("Slate", "565d62")
    accent = emission("Safety ochre", "b88b2d")

    rectangle(0, 0, 800, 600, 0, paper)
    rectangle(16, 13, 4, 26, 1, accent)
    lettering("FACTORYPULSE / 3D ASSETS", 30, 27, 19, ink)
    lettering("14 MODELS   /   GLB   /   Y-UP", 782, 27, 11, muted, "RIGHT")
    rectangle(16, 44, 768, 1, 1, line)

    for index, name in enumerate(REGISTRY):
        x, y = 16 + (index % 4) * 194, 53 + (index // 4) * 130
        picture = emission(name, picture=RENDERS / (name + ".png"))
        wide = name == "building_shell"
        card_width = 574 if wide else 186
        picture_width = 316 if wide else 132
        height = 99
        crop = (1 - height / (picture_width * 0.75)) / 2
        rectangle(x, y, card_width, 122, 0.1, card)
        rectangle(x + (card_width - picture_width) / 2, y + 3, picture_width, height,
                  1, picture, (crop, 1 - crop) if wide else None)
        lettering(LABELS[name], x + card_width / 2, y + 112, 13, ink, "CENTER")
    bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    main()
