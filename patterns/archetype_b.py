"""
Known-good bpy patterns for Archetype B — Procedural Geometric Kaleidoscope.
Injected into Gemma's context based on what subsystems the current step touches.

All patterns validated against Blender 4.2 headless mode.
No bpy.ops requiring UI context.
"""

PATTERNS: dict[str, str] = {

"scene_setup": """
# Scene setup — engine, resolution, frame range
import bpy

scene = bpy.context.scene
scene.render.engine = 'BLENDER_EEVEE_NEXT'
scene.render.resolution_x = 1920
scene.render.resolution_y = 1080
scene.render.resolution_percentage = 100
scene.frame_start = 1
scene.frame_end = 120
scene.render.fps = 24

# Delete default objects
bpy.ops.object.select_all(action='SELECT')
bpy.ops.object.delete()
""",

"mesh_primitive_icosphere": """
# Add icosphere, set location/scale
bpy.ops.mesh.primitive_ico_sphere_add(
    subdivisions=3,
    radius=1.0,
    location=(0, 0, 0)
)
obj = bpy.context.active_object
obj.name = "MyIcosphere"
obj.scale = (0.5, 0.5, 0.5)
""",

"mesh_primitive_torus": """
# Add torus
bpy.ops.mesh.primitive_torus_add(
    major_radius=1.0,
    minor_radius=0.25,
    major_segments=48,
    minor_segments=12,
    location=(0, 0, 0)
)
obj = bpy.context.active_object
obj.name = "MyTorus"
""",

"mesh_primitive_cylinder": """
# Add cylinder
bpy.ops.mesh.primitive_cylinder_add(
    vertices=32,
    radius=0.5,
    depth=2.0,
    location=(0, 0, 0)
)
obj = bpy.context.active_object
obj.name = "MyCylinder"
""",

"material_emission": """
# Emission material — good for glowing abstract shapes
mat = bpy.data.materials.new(name="MatEmission")
mat.use_nodes = True
nodes = mat.node_tree.nodes
links = mat.node_tree.links

nodes.clear()
emission = nodes.new('ShaderNodeEmission')
emission.inputs['Color'].default_value = (0.2, 0.8, 1.0, 1.0)
emission.inputs['Strength'].default_value = 5.0

output = nodes.new('ShaderNodeOutputMaterial')
links.new(emission.outputs['Emission'], output.inputs['Surface'])

obj = bpy.data.objects['MyIcosphere']
if obj.data.materials:
    obj.data.materials[0] = mat
else:
    obj.data.materials.append(mat)
""",

"material_principled_with_noise": """
# Principled BSDF with Noise → Color Ramp → Base Color
mat = bpy.data.materials.new(name="MatNoisy")
mat.use_nodes = True
nodes = mat.node_tree.nodes
links = mat.node_tree.links

nodes.clear()
output = nodes.new('ShaderNodeOutputMaterial')
bsdf = nodes.new('ShaderNodeBsdfPrincipled')
noise = nodes.new('ShaderNodeTexNoise')
ramp = nodes.new('ShaderNodeValToRGB')

noise.inputs['Scale'].default_value = 3.0
noise.inputs['Detail'].default_value = 8.0

# Ramp: dark blue → cyan
ramp.color_ramp.elements[0].color = (0.02, 0.05, 0.2, 1.0)
ramp.color_ramp.elements[1].color = (0.0, 0.8, 1.0, 1.0)

links.new(noise.outputs['Fac'], ramp.inputs['Fac'])
links.new(ramp.outputs['Color'], bsdf.inputs['Base Color'])
links.new(bsdf.outputs['BSDF'], output.inputs['Surface'])
""",

"array_modifier": """
# Array modifier — N copies along an axis
obj = bpy.data.objects['MyIcosphere']
mod = obj.modifiers.new(name='Array', type='ARRAY')
mod.count = 6
mod.relative_offset_displace = (1.5, 0.0, 0.0)
mod.use_relative_offset = True
""",

"keyframe_rotation": """
# Keyframe rotation animation — full 360 over frame range
obj = bpy.data.objects['MyIcosphere']
scene = bpy.context.scene
import math

obj.rotation_euler = (0, 0, 0)
obj.keyframe_insert(data_path='rotation_euler', frame=1)

obj.rotation_euler = (0, 0, math.pi * 2)
obj.keyframe_insert(data_path='rotation_euler', frame=scene.frame_end)

# Set fcurve to LINEAR extrapolation + CONSTANT interp for clean loop
for fc in obj.animation_data.action.fcurves:
    fc.extrapolation = 'LINEAR'
    for kf in fc.keyframe_points:
        kf.interpolation = 'LINEAR'
""",

"keyframe_scale_pulse": """
# Scale pulse animation — grow and shrink with sine-like keyframes
import math
obj = bpy.data.objects['MyIcosphere']

keyframes = [
    (1,   (1.0, 1.0, 1.0)),
    (30,  (1.5, 1.5, 1.5)),
    (60,  (1.0, 1.0, 1.0)),
    (90,  (1.5, 1.5, 1.5)),
    (120, (1.0, 1.0, 1.0)),
]
for frame, scale in keyframes:
    obj.scale = scale
    obj.keyframe_insert(data_path='scale', frame=frame)

for fc in obj.animation_data.action.fcurves:
    for kf in fc.keyframe_points:
        kf.interpolation = 'BEZIER'
""",

"driver_sine_rotation": """
# Drive Z rotation with a sine expression (no fcurve needed)
obj = bpy.data.objects['MyIcosphere']
obj.driver_remove('rotation_euler', 2)  # remove existing if any

drv = obj.driver_add('rotation_euler', 2).driver
drv.type = 'SCRIPTED'
drv.expression = 'sin(frame * 0.1) * 3.14159'

var = drv.variables.new()
var.name = 'frame'
var.targets[0].id_type = 'SCENE'
var.targets[0].id = bpy.context.scene
var.targets[0].data_path = 'frame_current'
""",

"camera_add_and_keyframe": """
# Add camera, point at origin, keyframe orbit
import math

bpy.ops.object.camera_add(location=(0, -10, 3))
cam = bpy.context.active_object
cam.name = 'MainCam'
bpy.context.scene.camera = cam

# Point at origin
cam.rotation_euler = (math.radians(80), 0, 0)
cam.data.lens = 35

# Orbit keyframes
for i, frame in enumerate([1, 60, 120]):
    angle = math.radians(i * 180)
    cam.location = (
        10 * math.sin(angle),
        -10 * math.cos(angle),
        3
    )
    cam.rotation_euler = (math.radians(80), 0, angle)
    cam.keyframe_insert(data_path='location', frame=frame)
    cam.keyframe_insert(data_path='rotation_euler', frame=frame)
""",

"light_area": """
# Area light — soft, even illumination
bpy.ops.object.light_add(type='AREA', location=(5, -5, 8))
light = bpy.context.active_object
light.name = 'KeyLight'
light.data.energy = 500
light.data.size = 5
""",

"eevee_bloom": """
# EEVEE bloom via compositor (Blender 4.x)
scene = bpy.context.scene
scene.render.engine = 'BLENDER_EEVEE_NEXT'
scene.use_nodes = True

# EEVEE next uses bloom in render properties
scene.eevee.use_bloom = True
scene.eevee.bloom_threshold = 0.8
scene.eevee.bloom_intensity = 0.5
scene.eevee.bloom_radius = 6.5
""",

"collection_create_and_link": """
# Create a collection and link objects to it
coll = bpy.data.collections.new('FX_Layer')
bpy.context.scene.collection.children.link(coll)

obj = bpy.data.objects['MyIcosphere']
# Unlink from scene root if needed
if obj.name in bpy.context.scene.collection.objects:
    bpy.context.scene.collection.objects.unlink(obj)
coll.objects.link(obj)
""",

"render_output_path": """
# Set render output path and format
scene = bpy.context.scene
scene.render.filepath = '/tmp/blender_renders/frame_'
scene.render.image_settings.file_format = 'PNG'
scene.render.image_settings.color_mode = 'RGBA'
""",
}


def get_patterns_for_step(step_intent: str, step_hints: list[str]) -> str:
    """
    Select relevant pattern snippets based on keywords in the step intent and hints.
    Returns a formatted string to inject into Gemma's context.
    """
    intent_lower = step_intent.lower()
    hints_lower = " ".join(step_hints).lower()
    combined = intent_lower + " " + hints_lower

    selected = []

    if any(k in combined for k in ["scene", "setup", "init", "render setting", "engine"]):
        selected.append(("Scene setup", PATTERNS["scene_setup"]))
        selected.append(("Render output", PATTERNS["render_output_path"]))

    if any(k in combined for k in ["icosphere", "sphere", "ico"]):
        selected.append(("Icosphere primitive", PATTERNS["mesh_primitive_icosphere"]))

    if any(k in combined for k in ["torus", "ring", "donut"]):
        selected.append(("Torus primitive", PATTERNS["mesh_primitive_torus"]))

    if any(k in combined for k in ["cylinder", "tube", "column"]):
        selected.append(("Cylinder primitive", PATTERNS["mesh_primitive_cylinder"]))

    if any(k in combined for k in ["emission", "glow", "emissive", "neon"]):
        selected.append(("Emission material", PATTERNS["material_emission"]))

    if any(k in combined for k in ["noise", "principled", "bsdf", "texture", "voronoi"]):
        selected.append(("Principled + noise material", PATTERNS["material_principled_with_noise"]))

    if any(k in combined for k in ["array", "repeat", "copies", "duplicate"]):
        selected.append(("Array modifier", PATTERNS["array_modifier"]))

    if any(k in combined for k in ["rotat", "spin", "orbit", "keyframe"]):
        selected.append(("Rotation keyframes", PATTERNS["keyframe_rotation"]))

    if any(k in combined for k in ["scale", "pulse", "grow", "shrink", "breathe"]):
        selected.append(("Scale pulse keyframes", PATTERNS["keyframe_scale_pulse"]))

    if any(k in combined for k in ["driver", "sine", "expression", "procedural anim"]):
        selected.append(("Sine driver", PATTERNS["driver_sine_rotation"]))

    if any(k in combined for k in ["camera", "cam", "view"]):
        selected.append(("Camera + keyframes", PATTERNS["camera_add_and_keyframe"]))

    if any(k in combined for k in ["light", "lamp", "illuminate"]):
        selected.append(("Area light", PATTERNS["light_area"]))

    if any(k in combined for k in ["bloom", "glow", "eevee", "compositor"]):
        selected.append(("EEVEE bloom", PATTERNS["eevee_bloom"]))

    if any(k in combined for k in ["collection", "layer", "group"]):
        selected.append(("Collection", PATTERNS["collection_create_and_link"]))

    if not selected:
        # Fallback: give scene setup + a mesh primitive
        selected = [
            ("Scene setup", PATTERNS["scene_setup"]),
            ("Icosphere primitive", PATTERNS["mesh_primitive_icosphere"]),
        ]

    parts = ["# === BPY PATTERN LIBRARY (known-good, Blender 4.2 headless) ===\n"]
    for label, snippet in selected:
        parts.append(f"# --- {label} ---")
        parts.append(snippet.strip())
        parts.append("")

    return "\n".join(parts)
