"""Render a scene-linear Radiance panorama and a display-referred QA image.

Run from any directory with blender -b --factory-startup --python-exit-code 1 -P render_environment.py.
"""

from math import pi
from pathlib import Path

import bpy
from mathutils import Vector

SOURCE = Path(__file__).resolve().parent
PUBLIC = SOURCE.parent.parent / "public" / "textures"


def srgb(value):
    channels = (int(value[offset:offset + 2], 16) / 255 for offset in (0, 2, 4))
    return tuple(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)


def material(name, color, roughness, metalness=0):
    result = bpy.data.materials.new(name)
    result.use_nodes = True
    shader = result.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = (*srgb(color), 1)
    shader.inputs["Roughness"].default_value = roughness
    shader.inputs["Metallic"].default_value = metalness
    return result


def diffuser(name, color, strength):
    result = bpy.data.materials.new(name)
    result.use_nodes = True
    nodes = result.node_tree.nodes
    nodes.clear()
    output = nodes.new("ShaderNodeOutputMaterial")
    emission = nodes.new("ShaderNodeEmission")
    emission.inputs["Color"].default_value = (*srgb(color), 1)
    # Diffuse fill is supplied by the matching area lights. Keep the luminous
    # glazing visible to the capture camera and to specular reflections.
    ray = nodes.new("ShaderNodeLightPath")
    visible = nodes.new("ShaderNodeMath")
    visible.operation = "MAXIMUM"
    level = nodes.new("ShaderNodeMath")
    level.operation = "MULTIPLY_ADD"
    level.inputs[1].default_value = 0.94 * strength
    level.inputs[2].default_value = 0.06 * strength
    links = result.node_tree.links
    links.new(ray.outputs["Is Camera Ray"], visible.inputs[0])
    links.new(ray.outputs["Is Glossy Ray"], visible.inputs[1])
    links.new(visible.outputs[0], level.inputs[0])
    links.new(level.outputs[0], emission.inputs["Strength"])
    links.new(emission.outputs[0], output.inputs["Surface"])
    result.cycles.emission_sampling = "NONE"
    return result


def add_floor_albedo(slab):
    path = PUBLIC / "concrete_albedo.jpg"
    if not path.is_file():
        return
    nodes = slab.node_tree.nodes
    links = slab.node_tree.links
    coordinates = nodes.new("ShaderNodeTexCoord")
    scale = nodes.new("ShaderNodeVectorMath")
    scale.operation = "MULTIPLY"
    scale.inputs[1].default_value = (26 / 6, 50 / 6, 1)
    texture = nodes.new("ShaderNodeTexImage")
    texture.image = bpy.data.images.load(str(path), check_existing=True)
    links.new(coordinates.outputs["Generated"], scale.inputs[0])
    links.new(scale.outputs["Vector"], texture.inputs["Vector"])
    links.new(texture.outputs["Color"], nodes.get("Principled BSDF").inputs["Base Color"])


def box(name, position, dimensions, surface):
    bpy.ops.mesh.primitive_cube_add(size=1, location=position)
    item = bpy.context.object
    item.name = name
    item.dimensions = dimensions
    item.data.materials.append(surface)
    return item


def area(name, position, target, dimensions, power, color):
    source = bpy.data.lights.new(name, "AREA")
    source.shape = "RECTANGLE"
    source.size, source.size_y = dimensions
    source.energy = power
    source.color = srgb(color)
    # The glazing mesh supplies the reflection. This light fills the same bay.
    source.specular_factor = 0.0
    item = bpy.data.objects.new(name, source)
    bpy.context.collection.objects.link(item)
    item.location = position
    item.rotation_euler = (Vector(target) - item.location).to_track_quat("-Z", "Y").to_euler()


def build_hall():
    slab = material("Warm concrete", "DDD9D0", 0.88)
    add_floor_albedo(slab)
    plaster = material("Warm plaster", "E4E0D7", 0.9)
    cladding = material("Ceiling cladding", "D8D8D2", 0.75)
    steel = material("Structural steel", "8C9298", 0.55, 0.45)
    door = material("Painted service doors", "697074", 0.5, 0.12)
    ochre = material("Safety aisle paint", "C9A23F", 0.72)
    north_light = diffuser("North-light skylight glazing", "ECF4FF", 4.0)
    clerestory = diffuser("Clerestory glazing", "FFF8ED", 1.55)
    box("Slab", (0, 0, -0.12), (26, 50, 0.24), slab)
    box("Ceiling", (0, 0, 7.18), (26, 50, 0.26), cladding)

    for x in (-12, 12):
        box("Long plaster wall", (x, 0, 3.5), (0.22, 48, 7), plaster)
        box("Base rail", (x * 0.984, 0, 0.23), (0.19, 48, 0.46), steel)
        box("Clerestory sill", (x * 0.98, 0, 4.43), (0.29, 48, 0.12), steel)
        box("Clerestory lintel", (x * 0.98, 0, 6.22), (0.29, 48, 0.12), steel)

    for y in (-24, 24):
        box("End wall", (0, y, 3.5), (24, 0.22, 7), plaster)
        box("Service door", (3.7, y * 0.992, 1.65), (5.2, 0.13, 3.3), door)
        for z in (0.42, 0.84, 1.26, 1.68, 2.10, 2.52, 2.94):
            box("Door leaf seam", (3.7, y * 0.988, z), (5.0, 0.035, 0.025), steel)

    for y in range(-21, 22, 7):
        box("Transverse roof girder", (0, y, 6.74), (24, 0.20, 0.32), steel)
        for x in (-11.65, 11.65):
            box("Bay column", (x, y, 3.4), (0.29, 0.36, 6.8), steel)
        if y == 21:
            continue
        mid = y + 3.5
        for x in (-11.81, 11.81):
            box("Clerestory bay", (x, mid, 5.34), (0.08, 5.85, 1.67), clerestory)
            for offset in (-2.92, -0.97, 0.97, 2.92):
                box("Window mullion", (x * 0.994, mid + offset, 5.34), (0.1, 0.075, 1.69), steel)
            area("Clerestory diffuse fill", (x * 0.979, mid, 5.30), (x * 0.25, mid + 0.1, 0),
                 (1.58, 5.60), 44, "FFF8ED")
        for x in (-5.25, 4.20):
            box("Skylight glazing", (x, mid, 6.99), (3.25, 5.85, 0.07), north_light)
            for side in (-1, 1):
                box("Skylight rail", (x + side * 1.63, mid, 6.94), (0.11, 5.95, 0.11), steel)
                box("Skylight end bar", (x, mid + side * 2.95, 6.94), (3.31, 0.11, 0.11), steel)
            box("Skylight mullion", (x, mid, 6.942), (3.30, 0.075, 0.10), steel)
            area("Skylight diffuse fill", (x, mid, 6.86), (x, mid, 0), (3.2, 5.66), 140, "EFF5FF")

    for x in (-2.6, 2.6):
        box("Walkway edge", (x, 0, 0.001), (0.14, 43, 0.003), ochre)


def main():
    PUBLIC.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    build_hall()
    scene.world = bpy.data.worlds.new("Daylight")
    scene.world.use_nodes = True
    background = scene.world.node_tree.nodes.get("Background")
    background.inputs["Color"].default_value = (*srgb("F5F5F0"), 1)
    background.inputs["Strength"].default_value = 0.20

    bpy.ops.object.camera_add(location=(0.7, -2.3, 1.62), rotation=(pi / 2, 0, 0))
    scene.camera = bpy.context.object
    scene.camera.data.type = "PANO"
    scene.camera.data.panorama_type = "EQUIRECTANGULAR"
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 32
    scene.cycles.adaptive_threshold = 0.04
    scene.cycles.use_denoising = True
    scene.cycles.max_bounces = 5
    scene.cycles.diffuse_bounces = 3
    scene.render.threads_mode = "FIXED"
    scene.render.threads = 8
    scene.render.resolution_x = 2048
    scene.render.resolution_y = 1024
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "HDR"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.filepath = str(PUBLIC / "factory_environment.hdr")
    bpy.ops.render.render(write_still=True)

    scene.view_settings.view_transform = "AgX"
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_depth = "8"
    scene.render.image_settings.compression = 85
    bpy.data.images["Render Result"].save_render(str(PUBLIC / "factory_environment_ldr.png"), scene=scene)


if __name__ == "__main__":
    main()
