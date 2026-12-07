"""FactoryPulse asset exporter and studio preview renderer.

Run from any directory with Blender 4.5:
    blender -b -t 6 --python web/assets-src/build_assets.py -- [asset ...] [--export-only | --render-only]
"""

import argparse
import importlib
import json
import math
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
import sys

import bmesh
import bpy
from mathutils import Euler, Vector


SOURCE = Path(__file__).resolve().parent
PUBLIC = SOURCE.parent / "public" / "assets"
RENDERS = SOURCE / "renders"
sys.path.insert(0, str(SOURCE))
sys.dont_write_bytecode = True
if __name__ == "__main__":
    sys.modules["build_assets"] = sys.modules[__name__]

REGISTRY = {
    "cnc_centre": "machines",
    "hydro_test_rig": "machines",
    "assembly_cell": "machines",
    "powder_coat_line": "machines",
    "pack_station": "machines",
    "wip_rack": "logistics",
    "cure_rack": "logistics",
    "conveyor": "logistics",
    "raw_stock": "logistics",
    "seal_kit_store": "logistics",
    "shipping_dock": "logistics",
    "pallet": "logistics",
    "forklift": "logistics",
    "building_shell": "logistics",
}

# Display-referred swatches, converted to linear for Blender and glTF.
PALETTE = {
    "machine": ("70847d", 0.16, 0.48),
    "enclosure_l1": ("52606d", 0.15, 0.48),
    "enclosure_l2": ("5a656b", 0.15, 0.48),
    "enclosure_l3": ("697074", 0.12, 0.50),
    "cream": ("c2c8ce", 0.12, 0.48),
    "sage": ("7e8890", 0.12, 0.50),
    "slate": ("3a434b", 0.20, 0.51),
    "frame": ("2c3238", 0.35, 0.62),
    "rubber": ("33373b", 0.00, 0.85),
    "steel": ("aeb6be", 0.82, 0.32),
    "dark_steel": ("68777a", 0.62, 0.43),
    "yellow": ("d19a2a", 0.10, 0.45),
    "orange": ("9a6244", 0.14, 0.55),
    "red": ("bd4a37", 0.08, 0.42),
    "green": ("647b62", 0.09, 0.40),
    "beacon_red": ("80483d", 0.08, 0.39),
    "beacon_amber": ("a18448", 0.09, 0.42),
    "paper": ("efe9da", 0.00, 0.75),
    "kraft": ("ae8153", 0.00, 0.83),
    "kraft_light": ("c3996c", 0.00, 0.83),
    "wood": ("997350", 0.00, 0.84),
    "wood_light": ("b39068", 0.00, 0.82),
    "bronze": ("8f6b4e", 0.65, 0.42),
    "rack": ("464e56", 0.50, 0.55),
    "column": ("8c9298", 0.45, 0.55),
    "wall": ("e4e0d7", 0.00, 0.90),
    "glass": ("9fbbba", 0.03, 0.18),
    "guard_clear": ("a3b5bf", 0.03, 0.19),
    "glass_dark": ("3e4d57", 0.10, 0.18),
    "screen": ("193134", 0.10, 0.36),
    "display": ("98c1a7", 0.00, 0.49),
    "floor": ("ddd9d0", 0.00, 0.88),
}
MATERIAL_TITLES = {
    "machine": "Green-grey powder-coated steel",
    "cream": "Warm-grey powder-coated steel",
    "frame": "Graphite frame enamel",
    "steel": "Brushed stainless steel",
    "yellow": "Safety yellow enamel",
    "glass": "Tinted polycarbonate guard",
    "guard_clear": "Clear pressure-test polycarbonate",
    "glass_dark": "Tinted machine glazing",
    "display": "Instrument phosphor",
    "enclosure_l1": "L1 | Slate-blue enclosure enamel",
    "enclosure_l2": "L2 | Cool-grey enclosure enamel",
    "enclosure_l3": "L3 | Light industrial-grey enclosure enamel",
}
ENCLOSURES = {
    "cnc_centre": "enclosure_l1",
    "hydro_test_rig": "enclosure_l2",
    "assembly_cell": "enclosure_l2",
    "powder_coat_line": "enclosure_l3",
    "pack_station": "enclosure_l3",
}
PAINTED_SURFACES = {"cream", "sage", "slate", *ENCLOSURES.values()}


def linear_rgb(hex_code):
    channels = [int(hex_code[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return tuple(x / 12.92 if x < 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in channels)


def material(key):
    name = MATERIAL_TITLES.get(key, key.replace("_", " ").title())
    existing = bpy.data.materials.get(name)
    if existing is not None:
        return existing
    hex_code, metalness, roughness = PALETTE[key]
    color = linear_rgb(hex_code)
    alpha = {"glass": 0.30, "guard_clear": 0.17, "glass_dark": 0.45}.get(key, 1.0)
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = (*color, alpha)
    mat.use_nodes = True
    shader = mat.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = (*color, 1)
    shader.inputs["Metallic"].default_value = metalness
    shader.inputs["Roughness"].default_value = roughness
    shader.inputs["Alpha"].default_value = alpha
    if alpha < 1:
        mat.surface_render_method = "BLENDED"
        mat.use_backface_culling = True
    if key == "display":
        shader.inputs["Emission Color"].default_value = (*color, 1)
        shader.inputs["Emission Strength"].default_value = 0.18
    return mat


@lru_cache(maxsize=2048)
def rounded_box(size, bevel, segments):
    width, depth, height = size
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1)
    for vert in bm.verts:
        vert.co.x *= width
        vert.co.y *= depth
        vert.co.z *= height
    if bevel > 0:
        bmesh.ops.bevel(
            bm, geom=list(bm.edges), affect="EDGES",
            offset=min(bevel, min(size) * 0.44), segments=segments,
            clamp_overlap=True,
        )
    bm.verts.index_update()
    verts = [tuple(v.co) for v in bm.verts]
    faces = [tuple(v.index for v in f.verts) for f in bm.faces]
    bm.free()
    return verts, faces


def map_paint_uvs(mesh, local_min, span):
    """Project faces at one asset-wide scale for optional paint overlays."""
    layer = mesh.uv_layers.new(name="Factory paint projection")
    positions = [(vertex.co - local_min) / span for vertex in mesh.vertices]
    axes = ((1, 2), (0, 2), (0, 1))
    for poly in mesh.polygons:
        dominant = max(range(3), key=lambda axis: abs(poly.normal[axis]))
        u, v = axes[dominant]
        for index in poly.loop_indices:
            point = positions[mesh.loops[index].vertex_index]
            layer.data[index].uv = (point[u], point[v])


class Asset:
    def __init__(self, name):
        self.name = name
        self.batches = defaultdict(lambda: {"verts": [], "faces": [], "materials": [], "smooth": []})
        self.pivots = {}
        self.parents = {}

    def add(self, name, verts, faces, mat, smooth=()):
        batch = self.batches[name]
        offset = len(batch["verts"])
        batch["verts"].extend(verts)
        batch["faces"].extend(tuple(offset + index for index in face) for face in faces)
        if mat == "machine":
            mat = ENCLOSURES.get(self.name, mat)
        batch["materials"].extend([mat] * len(faces))
        batch["smooth"].extend(smooth or [False] * len(faces))

    def pivot(self, name, point):
        self.pivots[name] = Vector(point)

    def parent(self, name, parent):
        self.parents[name] = parent

    def box(self, name, location, size, mat, bevel=0.018, rotation=None, segments=1):
        verts, faces = rounded_box(tuple(size), bevel, segments)
        position = Vector(location)
        if rotation is None:
            placed = [position + Vector(v) for v in verts]
        else:
            matrix = Euler(rotation).to_matrix()
            placed = [position + matrix @ Vector(v) for v in verts]
        self.add(name, placed, faces, mat)

    def beam(self, name, start, end, width, depth, mat, bevel=0.008):
        start, end = Vector(start), Vector(end)
        axis = end - start
        self.box(name, (start + end) / 2, (width, depth, axis.length), mat, bevel,
                 axis.to_track_quat("Z", "Y").to_euler())

    def cyl(self, name, location, radius, length, mat, axis=(0, 0, 1), sides=16, bevel=0.005):
        frame = Vector(axis).to_track_quat("Z", "Y").to_matrix()
        center = Vector(location)
        inset = min(bevel, radius * 0.34, length * 0.24)
        profile = [(-length / 2, radius), (length / 2, radius)]
        if inset:
            profile = [(-length / 2, radius - inset), (-length / 2 + inset, radius),
                       (length / 2 - inset, radius), (length / 2, radius - inset)]
        verts = []
        for z, r in profile:
            for i in range(sides):
                angle = math.tau * i / sides
                verts.append(center + frame @ Vector((r * math.cos(angle), r * math.sin(angle), z)))
        faces = [tuple(reversed(range(sides)))]
        for j in range(len(profile) - 1):
            for i in range(sides):
                nxt = (i + 1) % sides
                faces.append((j * sides + i, j * sides + nxt,
                              (j + 1) * sides + nxt, (j + 1) * sides + i))
        faces.append(tuple(range(len(verts) - sides, len(verts))))
        self.add(name, verts, faces, mat, [False] + [True] * (len(faces) - 2) + [False])

    def pipe(self, name, points, radius, mat, sides=10):
        points = [Vector(p) for p in points]
        verts = []
        for i, point in enumerate(points):
            direction = points[min(i + 1, len(points) - 1)] - points[max(i - 1, 0)]
            frame = direction.to_track_quat("Z", "Y").to_matrix()
            for j in range(sides):
                angle = math.tau * j / sides
                verts.append(point + frame @ Vector((radius * math.cos(angle), radius * math.sin(angle), 0)))
        faces = [tuple(reversed(range(sides)))]
        for i in range(len(points) - 1):
            for j in range(sides):
                nxt = (j + 1) % sides
                faces.append((i * sides + j, i * sides + nxt, (i + 1) * sides + nxt, (i + 1) * sides + j))
        faces.append(tuple(range(len(verts) - sides, len(verts))))
        self.add(name, verts, faces, mat, [False] + [True] * (len(faces) - 2) + [False])

    def plate(self, name, location, width, height, label, background="yellow", ink="frame"):
        x, y, z = location
        self.box(name, (x, y, z), (width, 0.014, height), background, 0.005)
        self.text(name, (x, y - 0.009, z), label, height * 0.62, ink, width * 0.84)

    def text(self, name, location, label, size, mat, max_width=None):
        curve = bpy.data.curves.new("Temporary lettering", "FONT")
        curve.body = label
        curve.size = size
        curve.align_x = "CENTER"
        curve.align_y = "CENTER"
        obj = bpy.data.objects.new("Temporary lettering", curve)
        bpy.context.collection.objects.link(obj)
        depsgraph = bpy.context.evaluated_depsgraph_get()
        evaluated = obj.evaluated_get(depsgraph)
        mesh = evaluated.to_mesh()
        verts = [v.co.copy() for v in mesh.vertices]
        faces = [tuple(p.vertices) for p in mesh.polygons]
        if verts:
            width = max(v.x for v in verts) - min(v.x for v in verts)
            scale = min(1.0, max_width / width) if max_width and width else 1.0
            x, y, z = location
            placed = [(x + v.x * scale, y, z + v.y * scale) for v in verts]
            self.add(name, placed, faces, mat)
        evaluated.to_mesh_clear()
        bpy.data.objects.remove(obj, do_unlink=True)
        bpy.data.curves.remove(curve)

    def finish(self):
        all_verts = [v for batch in self.batches.values() for v in batch["verts"]]
        low = Vector([min(v[dim] for v in all_verts) for dim in range(3)])
        high = Vector([max(v[dim] for v in all_verts) for dim in range(3)])
        offset = Vector(((low.x + high.x) / 2, (low.y + high.y) / 2, low.z))
        root = bpy.data.objects.new(self.name, None)
        bpy.context.collection.objects.link(root)
        objects = {}
        for name, batch in self.batches.items():
            pivot = self.pivots.get(name, offset)
            mesh = bpy.data.meshes.new(name)
            mesh.from_pydata([Vector(v) - pivot for v in batch["verts"]], [], batch["faces"])
            mesh.update()
            slots = {key: i for i, key in enumerate(dict.fromkeys(batch["materials"]))}
            for key in slots:
                mesh.materials.append(material(key))
            for poly, key, smooth in zip(mesh.polygons, batch["materials"], batch["smooth"]):
                poly.material_index = slots[key]
                poly.use_smooth = smooth
            if self.name in ENCLOSURES and PAINTED_SURFACES.intersection(slots):
                map_paint_uvs(mesh, low - pivot, max(high - low))
            obj = bpy.data.objects.new(name, mesh)
            bpy.context.collection.objects.link(obj)
            objects[name] = obj
        for name, obj in objects.items():
            parent = self.parents.get(name)
            obj.parent = objects[parent] if parent else root
            obj.location = self.pivots.get(name, offset) - self.pivots.get(parent, offset)
        return high - low


def hazard_bar(asset, name, x, y, z, width, height=0.09, bands=8):
    asset.box(name, (x, y, z), (width, 0.024, height), "yellow", 0.006)
    lead = height * 0.60
    spacing = (width - lead) / bands
    for i in range(bands):
        left = x - width / 2 + (i + 0.12) * spacing
        right = left + 0.43 * spacing
        front = y - 0.0126
        half = height * 0.43
        verts = [(left, front, z - half), (right, front, z - half),
                 (right + lead, front, z + half), (left + lead, front, z + half)]
        asset.add(name, verts, [(0, 1, 2, 3)], "rubber")


def signal(asset, location, colors=("green", "beacon_amber", "beacon_red"), scale=1.0):
    x, y, z = location
    name = "signal_light"
    asset.pivot(name, location)
    asset.cyl(name, (x, y, z + 0.018 * scale), 0.073 * scale, 0.036 * scale, "frame")
    asset.cyl(name, (x, y, z + 0.104 * scale), 0.023 * scale, 0.167 * scale, "steel", sides=12)
    for i, color in enumerate(colors):
        ring_base = 0.18 + i * 0.060
        asset.cyl(name, (x, y, z + (ring_base + 0.030) * scale),
                  0.054 * scale, 0.060 * scale, "frame")
        asset.cyl(name, (x, y, z + (ring_base + 0.031) * scale),
                  0.057 * scale, 0.046 * scale, color)
    cap = 0.18 + len(colors) * 0.060
    asset.cyl(name, (x, y, z + (cap + 0.014) * scale), 0.058 * scale, 0.027 * scale, "frame")


def vents(asset, name, x, y, z, count=6, width=0.25, pitch=0.043):
    asset.box(name, (x, y, z), (width + 0.085, 0.024, count * pitch + 0.065), "slate")
    for i in range(count):
        zi = z + (i - (count - 1) / 2) * pitch
        asset.box(name, (x, y - 0.017, zi), (width, 0.015, pitch * 0.40), "rubber", 0.004)
        asset.box(name, (x, y - 0.023, zi + pitch * 0.17), (width, 0.014, 0.007), "dark_steel", 0.002)


def status_panel(asset, x, y, z, scale=1.0, name="status_panel"):
    asset.pivot(name, (x, y, z))
    asset.box(name, (x, y, z), (0.39 * scale, 0.19 * scale, 0.51 * scale), "frame", 0.035 * scale, segments=2)
    asset.box(name, (x, y - 0.101 * scale, z + 0.091 * scale),
              (0.32 * scale, 0.021 * scale, 0.228 * scale), "dark_steel", 0.012)
    asset.box(name, (x, y - 0.116 * scale, z + 0.091 * scale),
              (0.28 * scale, 0.016 * scale, 0.184 * scale), "screen", 0.01)
    for i, width in enumerate((0.161, 0.111, 0.135)):
        asset.box(name, (x - (0.19 - width) * scale / 2, y - 0.126 * scale, z + (0.13 - i * 0.034) * scale),
                  (width * scale, 0.003, 0.007 * scale), "display", 0.001)
    for j in range(2):
        for i in range(4):
            asset.box(name, (x + (i * 0.046 - 0.115) * scale, y - 0.108 * scale, z - (0.071 + 0.049 * j) * scale),
                      (0.032 * scale, 0.026 * scale, 0.031 * scale), "cream", 0.004)
    for dx, radius, color in ((0.113, 0.038, "yellow"), (0.138, 0.016, "green")):
        asset.cyl(name, (x + dx * scale, y - 0.114 * scale, z - 0.13 * scale),
                  radius * scale, 0.038 * scale, color, (0, 1, 0), sides=12)
    asset.cyl(name, (x + 0.113 * scale, y - 0.139 * scale, z - 0.13 * scale),
              0.027 * scale, 0.028 * scale, "red", (0, 1, 0), sides=12)


def fasteners(asset, name, points, radius=0.022, mat="steel", axis=(0, 0, 1)):
    for point in points:
        asset.cyl(name, point, radius, radius * 0.55, mat, axis, sides=6, bevel=0.002)


def reset_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.scene.unit_settings.system = "METRIC"


def point_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat("-Z", "Y").to_euler()


def area_light(name, location, target, watts, size):
    light = bpy.data.lights.new(name, "AREA")
    light.energy = watts
    light.shape = "DISK"
    light.size = size
    obj = bpy.data.objects.new(name, light)
    bpy.context.collection.objects.link(obj)
    obj.location = location
    point_at(obj, target)


def preview(name, size, engine):
    scene = bpy.context.scene
    bpy.context.view_layer.update()
    vertices = [mesh.matrix_world @ vert.co for mesh in scene.objects if mesh.type == "MESH"
                for vert in mesh.data.vertices]
    scene.render.engine = engine
    scene.render.resolution_x = 800
    scene.render.resolution_y = 600
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.compression = 55
    scene.render.filepath = str(RENDERS / (name + ".png"))
    if engine == "BLENDER_EEVEE_NEXT":
        scene.eevee.taa_render_samples = 48
    scene.view_settings.view_transform = "AgX" if engine == "BLENDER_EEVEE_NEXT" else "Standard"
    if engine == "BLENDER_EEVEE_NEXT":
        scene.view_settings.look = "AgX - Medium High Contrast"
        scene.view_settings.exposure = -0.28

    radius = max(size)
    camera = bpy.data.cameras.new("Isometric preview")
    camera.type = "ORTHO"
    obj = bpy.data.objects.new("Isometric preview", camera)
    bpy.context.collection.objects.link(obj)
    scene.camera = obj
    target = Vector((0.0, 0.0, size.z / 2))
    direction = Vector((0.93, -1.56, 0.94))
    if name == "building_shell":
        direction = Vector((0.84, -1.52, 1.02))
    obj.location = target + direction * radius * 1.65
    point_at(obj, target)
    rotation = obj.rotation_euler.to_matrix()
    inverse = rotation.transposed()
    projected = [inverse @ (v - target) for v in vertices]
    left, right = min(v.x for v in projected), max(v.x for v in projected)
    bottom, top = min(v.y for v in projected), max(v.y for v in projected)
    obj.location += rotation @ Vector(((left + right) / 2, (bottom + top) / 2, 0))
    camera.ortho_scale = max(right - left, (top - bottom) * 4 / 3) * 1.21
    camera.clip_end = radius * 25

    if engine == "BLENDER_WORKBENCH":
        shading = scene.display.shading
        shading.light = "STUDIO"
        shading.studiolight_rotate_z = 0.3
        shading.color_type = "MATERIAL"
        shading.show_shadows = True
        shading.show_cavity = True
        shading.cavity_type = "BOTH"
        shading.curvature_ridge_factor = 1.03
        shading.curvature_valley_factor = 0.68
        shading.cavity_ridge_factor = 1.16
        shading.cavity_valley_factor = 0.75

    scene.world = bpy.data.worlds.new("Studio ambience")
    scene.world.use_nodes = True
    background = scene.world.node_tree.nodes.get("Background")
    background.inputs["Color"].default_value = (0.75, 0.79, 0.83, 1)
    background.inputs["Strength"].default_value = 0.30
    for label, point, watts, extent in (
        ("Key", (-0.70, -0.90, 1.40), 635, 0.96),
        ("Fill", (0.96, -0.38, 0.82), 255, 0.82),
        ("Rim", (0.17, 0.92, 1.08), 460, 0.85),
    ):
        area_light(label, Vector(point) * radius, target, watts * (radius / 2.5) ** 2, extent * radius)
    bpy.ops.mesh.primitive_plane_add(size=radius * 12, location=(0, 0, -0.012))
    bpy.context.object.name = "Preview stage"
    bpy.context.object.data.materials.append(material("floor"))
    bpy.ops.render.render(write_still=True)


def load_manifest():
    path = PUBLIC / "manifest.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))["assets"]
    return {}


def save_manifest(assets):
    path = PUBLIC / "manifest.json"
    partial = path.with_suffix(".tmp")
    ordered = {name: assets[name] for name in REGISTRY if name in assets}
    partial.write_text(json.dumps({"assets": ordered}, indent=2) + "\n", encoding="utf-8")
    partial.replace(path)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("assets", nargs="*", metavar="ASSET")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--export-only", action="store_true")
    mode.add_argument("--render-only", action="store_true")
    parser.add_argument("--engine", choices=("BLENDER_EEVEE_NEXT", "BLENDER_WORKBENCH"), default="BLENDER_EEVEE_NEXT")
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    names = args.assets or list(REGISTRY)
    unknown = set(names) - REGISTRY.keys()
    if unknown:
        parser.error(f"Unknown assets: {', '.join(sorted(unknown))}")
    PUBLIC.mkdir(parents=True, exist_ok=True)
    RENDERS.mkdir(parents=True, exist_ok=True)
    assets = load_manifest()
    for name in names:
        reset_scene()
        artist = Asset(name)
        getattr(importlib.import_module(REGISTRY[name]), name)(artist)
        size = artist.finish()
        if not args.render_only:
            target = PUBLIC / (name + ".glb")
            pending = target.with_suffix(".pending.glb")
            bpy.ops.export_scene.gltf(
                filepath=str(pending), export_format="GLB", export_yup=True,
                export_animations=False, export_cameras=False, export_lights=False,
                export_texcoords=True, export_normals=True,
            )
            pending.replace(target)
            assets[name] = {
                "file": name + ".glb", "footprint": [round(size.x, 3), round(size.y, 3)],
                "height": round(size.z, 3), "anchor": "base-center", "y_up": True,
            }
            save_manifest(assets)
        if not args.export_only:
            preview(name, size, args.engine)


if __name__ == "__main__":
    main()
