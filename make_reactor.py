"""Models the reactor and renders its layers into art/.

blender -b --factory-startup --python make_reactor.py
"""
import math
import os

import bpy

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "art")
TAU = math.tau
COLOURS = {"cyan": (0.02, 0.62, 1.0), "red": (1.0, 0.015, 0.008)}

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene


def material(name, colour, metal=0.0, rough=0.4, glow=0.0):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (*colour, 1)
    bsdf.inputs["Metallic"].default_value = metal
    bsdf.inputs["Roughness"].default_value = rough
    if glow:
        bsdf.inputs["Emission Color"].default_value = (*colour, 1)
        bsdf.inputs["Emission Strength"].default_value = glow
    return mat


steel = material("steel", (0.30, 0.33, 0.37), 1, 0.32)
dark = material("dark", (0.035, 0.042, 0.052), 1, 0.42)
black = material("black", (0.006, 0.008, 0.012), 0.6, 0.6)
copper = material("copper", (0.75, 0.30, 0.11), 1, 0.28)
accent = material("accent", COLOURS["cyan"], glow=4)
soft = material("soft", COLOURS["cyan"], glow=1.4)

layers = {"base": [], "ring": []}
layer = "base"


def add(obj, mat, bevel=0.0):
    obj.data.materials.append(mat)
    if bevel:
        mod = obj.modifiers.new("bevel", "BEVEL")
        mod.width, mod.segments = bevel, 3
    layers[layer].append(obj)
    return obj


def mesh(name, verts, faces):
    data = bpy.data.meshes.new(name)
    data.from_pydata(verts, [], faces)
    data.update()
    obj = bpy.data.objects.new(name, data)
    scene.collection.objects.link(obj)
    return obj


def sector(r0, r1, a0, a1, z0, z1, mat, bevel=0.006):
    """A solid slice of a ring."""
    n = max(2, int(abs(a1 - a0) / TAU * 160))
    verts, faces = [], []
    for i in range(n + 1):
        a = a0 + (a1 - a0) * i / n
        c, s = math.cos(a), math.sin(a)
        verts += [(r0 * c, r0 * s, z0), (r1 * c, r1 * s, z0), (r1 * c, r1 * s, z1), (r0 * c, r0 * s, z1)]
    for i in range(n):
        b = i * 4
        faces += [(b + 3, b + 2, b + 6, b + 7), (b, b + 4, b + 5, b + 1),
                  (b + 1, b + 5, b + 6, b + 2), (b, b + 3, b + 7, b + 4)]
    faces += [(0, 1, 2, 3), (n * 4, n * 4 + 3, n * 4 + 2, n * 4 + 1)]
    return add(mesh("sector", verts, faces), mat, bevel)


def ring(r0, r1, z0, z1, mat, bevel=0.008):
    # two halves, so no sector has to close on itself
    sector(r0, r1, 0, math.pi, z0, z1, mat, bevel)
    sector(r0, r1, math.pi, TAU, z0, z1, mat, bevel)


def torus(r, thickness, z, mat):
    bpy.ops.mesh.primitive_torus_add(major_radius=r, minor_radius=thickness, location=(0, 0, z),
                                     major_segments=160, minor_segments=10)
    return add(bpy.context.object, mat)


def cylinder(x, y, z, radius, depth, mat, sides=24, turn=0.0):
    bpy.ops.mesh.primitive_cylinder_add(vertices=sides, radius=radius, depth=depth,
                                        location=(x, y, z), rotation=(0, 0, turn))
    return add(bpy.context.object, mat, 0.004)


def tube(points, thickness, mat):
    curve = bpy.data.curves.new("wire", "CURVE")
    curve.dimensions, curve.bevel_depth, curve.bevel_resolution = "3D", thickness, 3
    spline = curve.splines.new("POLY")
    spline.points.add(len(points) - 1)
    for point, co in zip(spline.points, points):
        point.co = (*co, 1)
    obj = bpy.data.objects.new("wire", curve)
    scene.collection.objects.link(obj)
    return add(obj, mat)


def polar(r, a, z=0.0):
    return (r * math.cos(a), r * math.sin(a), z)


def bolt(r, a, z, size=0.024):
    cylinder(*polar(r, a, z), size, 0.03, steel)
    cylinder(*polar(r, a, z + 0.018), size * 0.55, 0.012, black, sides=6, turn=a)


# back plate and outer housing
cylinder(0, 0, -0.14, 1.92, 0.10, black, sides=160)
ring(1.80, 1.98, -0.10, 0.04, dark, 0.02)
ring(1.84, 1.90, 0.02, 0.10, steel)
torus(1.945, 0.018, 0.045, steel)
for i in range(72):
    a = i * TAU / 72
    sector(1.91, 1.965, a, a + TAU / 160, 0.04, 0.07, steel, 0.003)
for i in range(12):
    a = i * TAU / 12
    sector(1.76, 2.04, a - 0.075, a + 0.075, -0.06, 0.12, dark, 0.018)
    sector(1.93, 2.00, a - 0.045, a + 0.045, 0.11, 0.14, steel)
    bolt(1.84, a - 0.045, 0.14)
    bolt(1.84, a + 0.045, 0.14)
    sector(1.955, 1.975, a - 0.03, a + 0.03, 0.139, 0.150, accent, 0)

# vented ring with light slots
ring(1.56, 1.76, -0.12, -0.04, dark)
for i in range(120):
    a = i * TAU / 120
    sector(1.63, 1.74, a, a + TAU / 260, -0.04, 0.01, steel, 0.002)
for i in range(36):
    a = i * TAU / 36
    sector(1.575, 1.605, a, a + TAU / 58, -0.04, -0.025, soft, 0)
torus(1.765, 0.014, -0.01, steel)
torus(1.545, 0.022, 0.0, steel)

# ten copper coils between clamps
ring(0.96, 1.50, -0.11, -0.05, black)
for i in range(10):
    mid = i * TAU / 10 + TAU / 20
    half = TAU / 20 * 0.66
    sector(1.00, 1.46, mid - half, mid + half, -0.05, 0.08, dark, 0.012)
    for k in range(17):  # windings
        a = mid - half * 0.88 + k * half * 1.76 / 16
        tube([polar(0.975, a, 0.02), polar(1.01, a, 0.125), polar(1.45, a, 0.125), polar(1.485, a, 0.02)],
             0.0125, copper)
    sector(1.19, 1.27, mid - half, mid + half, 0.12, 0.155, steel, 0.008)
    for side in (-0.6, 0.6):
        bolt(1.23, mid + side * half, 0.165, 0.019)
    clamp = i * TAU / 10
    sector(0.98, 1.52, clamp - 0.055, clamp + 0.055, -0.04, 0.13, steel, 0.016)
    sector(1.08, 1.40, clamp - 0.016, clamp + 0.016, 0.128, 0.142, accent, 0)
    bolt(1.03, clamp, 0.145)
    bolt(1.46, clamp, 0.145)
    tube([polar(1.50, clamp + 0.07, 0.05), polar(1.60, clamp + 0.13, 0.09), polar(1.60, clamp + 0.24, 0.07),
          polar(1.50, clamp + 0.30, 0.04)], 0.012, black)

# glowing channel and inner collar
ring(0.90, 0.95, -0.06, -0.02, accent, 0)
torus(0.965, 0.016, 0.02, steel)
torus(0.885, 0.016, 0.02, steel)
ring(0.66, 0.875, -0.10, 0.01, dark, 0.012)
for i in range(60):
    a = i * TAU / 60
    sector(0.79, 0.855 if i % 5 == 0 else 0.825, a, a + 0.012, 0.01, 0.022, steel, 0.001)
for i in range(30):
    a = i * TAU / 30
    sector(0.685, 0.755, a, a + TAU / 48, 0.01, 0.045, steel, 0.006)

# the slowly turning ring
layer = "ring"
ring(0.575, 0.605, 0.05, 0.09, steel)
for i in range(3):
    a = i * TAU / 3
    sector(0.605, 0.665, a, a + 1.35, 0.06, 0.085, dark)
    sector(0.625, 0.645, a + 0.10, a + 1.25, 0.084, 0.094, accent, 0)
    sector(0.545, 0.665, a + 1.62, a + 1.80, 0.06, 0.12, steel, 0.01)
    bolt(0.60, a + 1.71, 0.13, 0.02)
layer = "base"

# core: lattice, struts and lens
ring(0.47, 0.54, -0.08, 0.06, steel, 0.012)
torus(0.445, 0.014, 0.05, soft)
ring(0.27, 0.43, -0.10, -0.04, black)
for i in range(3):
    a = i * TAU / 3 + math.pi / 2
    tube([polar(0.47, a, 0.04), polar(0.47, a + TAU / 3, 0.04)], 0.021, steel)
    tube([polar(0.47, a + math.pi, 0.0), polar(0.47, a + math.pi + TAU / 3, 0.0)], 0.011, soft)
    sector(0.28, 0.50, a - 0.07, a + 0.07, -0.02, 0.075, dark, 0.012)
    bolt(0.42, a, 0.09, 0.022)
ring(0.245, 0.30, -0.06, 0.10, steel, 0.014)
for i in range(24):
    a = i * TAU / 24
    sector(0.255, 0.292, a, a + 0.09, 0.098, 0.112, black, 0.002)
cylinder(0, 0, -0.01, 0.235, 0.05, accent, sides=96)
for r in (0.085, 0.14, 0.195):
    torus(r, 0.008, 0.025, black if r != 0.14 else steel)
for i in range(6):
    a = i * TAU / 6
    tube([polar(0.06, a, 0.03), polar(0.235, a, 0.03)], 0.007, black)

# camera, lights, render settings
camera = bpy.data.cameras.new("cam")
camera.type, camera.ortho_scale = "ORTHO", 4.2
cam = bpy.data.objects.new("cam", camera)
cam.location = (0, 0, 6)
scene.collection.objects.link(cam)
scene.camera = cam


def light(kind, location, energy, colour=(1, 1, 1), size=1.0):
    data = bpy.data.lights.new("light", kind)
    data.energy, data.color = energy, colour
    if kind == "AREA":
        data.size = size
    else:
        data.shadow_soft_size = size
    obj = bpy.data.objects.new("light", data)
    obj.location = location
    obj.rotation_euler = (-math.atan2(location[1], location[2]), math.atan2(location[0], location[2]), 0)
    scene.collection.objects.link(obj)
    return data


light("AREA", (-2.4, 2.2, 2.6), 130, (0.9, 0.95, 1.0), 1.6)
light("AREA", (2.8, -1.4, 2.0), 60, (0.7, 0.8, 1.0), 2.2)
light("AREA", (0.3, -2.8, 1.2), 30, size=0.8)
tinted = [light("POINT", (0, 0, 0.45), 9, size=0.2)]
tinted += [light("POINT", polar(1.62, i * TAU / 6, 0.22), 3, size=0.15) for i in range(6)]

world = bpy.data.worlds.new("world")
scene.world = world
world.use_nodes = True
world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.05, 0.07, 0.10, 1)

scene.render.engine = "CYCLES"
scene.cycles.samples = 96
scene.cycles.use_denoising = True
try:  # use the graphics card when Cycles can
    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = "OPTIX"
    prefs.get_devices()
    for device in prefs.devices:
        device.use = True
    scene.cycles.device = "GPU"
except (KeyError, TypeError):
    pass
scene.render.film_transparent = True
scene.render.resolution_x = scene.render.resolution_y = 1100
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGBA"
scene.view_settings.view_transform = "Standard"

for name, colour in COLOURS.items():
    for mat in (accent, soft):
        bsdf = mat.node_tree.nodes["Principled BSDF"]
        bsdf.inputs["Base Color"].default_value = (*colour, 1)
        bsdf.inputs["Emission Color"].default_value = (*colour, 1)
    accent.node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value = 1.8
    for data in tinted:
        data.color = colour
    for shown, objects in layers.items():
        for other, others in layers.items():
            for obj in others:
                obj.hide_render = other != shown
        scene.render.filepath = os.path.join(OUT, f"{shown}_{name}.png")
        bpy.ops.render.render(write_still=True)
print("rendered", sorted(os.listdir(OUT)))
