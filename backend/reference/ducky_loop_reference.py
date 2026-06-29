"""
HAND-TUNED REFERENCE SCENE — Ducky 3D style abstract looping motion graphic.

Run headless:
    blender --background --python ducky_loop_reference.py

Produces a seamless 120-frame loop: a subdivided surface undulating via an
animated displacement texture, vibrant emission gradient, EEVEE bloom, slow
camera push, gradient world. NO geometry nodes — classic modifiers + shaders
only, so the agent (Gemma) can reproduce this pattern reliably.

This is the LOOK TARGET. The agent's job is to regenerate scenes in this family.
Render to frames, then encode to a looping webm/mp4.
"""

import bpy
import math


def iter_fcurves(obj):
    """Yield fcurves for an object across Blender's legacy and 5.x slotted actions."""
    ad = obj.animation_data
    if not ad or not ad.action:
        return
    action = ad.action
    # Legacy (<=4.3) actions expose .fcurves directly
    if hasattr(action, "fcurves") and getattr(action, "is_action_legacy", False):
        yield from action.fcurves
        return
    # Slotted actions (4.4+/5.x)
    slot = ad.action_slot
    for layer in action.layers:
        for strip in layer.strips:
            cb = strip.channelbag(slot)
            if cb:
                yield from cb.fcurves


# ---------------------------------------------------------------------------
# 0. Clean slate + scene config
# ---------------------------------------------------------------------------

bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete()
for block in (bpy.data.materials, bpy.data.meshes, bpy.data.textures, bpy.data.worlds):
    for item in list(block):
        block.remove(item)

scene = bpy.context.scene
scene.render.engine = "BLENDER_EEVEE"          # Blender 5.x dropped the _NEXT suffix
scene.render.resolution_x = 1920
scene.render.resolution_y = 1920          # square — motion-graphics social format
scene.render.resolution_percentage = 100
scene.frame_start = 1
scene.frame_end = 120
scene.render.fps = 30

# Loop length in frames — the displacement phase advances exactly 2*pi over this.
LOOP_FRAMES = scene.frame_end - scene.frame_start + 1

# ---------------------------------------------------------------------------
# 1. The hero surface — subdivided plane, displaced
# ---------------------------------------------------------------------------

bpy.ops.mesh.primitive_grid_add(x_subdivisions=200, y_subdivisions=200, size=8.0)
surf = bpy.context.active_object
surf.name = "DuckySurface"

# Smooth shading
for poly in surf.data.polygons:
    poly.use_smooth = True

# Subdivision surface for extra smoothness on top of the grid
subsurf = surf.modifiers.new("Subsurf", "SUBSURF")
subsurf.levels = 1
subsurf.render_levels = 2

# Procedural displacement texture
tex = bpy.data.textures.new("DispNoise", type="MUSGRAVE") if hasattr(bpy.data.textures, "new") else None
# MUSGRAVE may not exist in 4.2 as a texture type; fall back to CLOUDS/NOISE
try:
    tex = bpy.data.textures.new("DispNoise", type="MUSGRAVE")
except TypeError:
    tex = bpy.data.textures.new("DispNoise", type="CLOUDS")
tex.noise_scale = 0.6
if hasattr(tex, "noise_depth"):
    tex.noise_depth = 4

disp = surf.modifiers.new("Displace", "DISPLACE")
disp.texture = tex
disp.strength = 1.6
disp.mid_level = 0.0
disp.texture_coords = "OBJECT"

# An empty drives the texture coordinates; we animate it to scroll the noise,
# producing the undulation. Moving the empty by exactly one tile over the loop
# keeps it seamless.
bpy.ops.object.empty_add(type="PLAIN_AXES", location=(0, 0, 0))
tex_driver = bpy.context.active_object
tex_driver.name = "TexDriver"
disp.texture_coords_object = tex_driver

# Seamless loop: move the driver a full noise period over the frame range.
tex_driver.location = (0, 0, 0)
tex_driver.keyframe_insert("location", frame=scene.frame_start)
tex_driver.location = (0, 3.0, 0)        # 3.0 ~ one noise_scale period — tune for seamlessness
tex_driver.keyframe_insert("location", frame=scene.frame_end + 1)  # +1 so f1 != f_end duplicate
for fc in iter_fcurves(tex_driver):
    fc.extrapolation = "LINEAR"
    for kp in fc.keyframe_points:
        kp.interpolation = "LINEAR"

# ---------------------------------------------------------------------------
# 2. Material — emission gradient (vibrant, Ducky palette)
# ---------------------------------------------------------------------------

mat = bpy.data.materials.new("DuckyEmission")
mat.use_nodes = True
nt = mat.node_tree
nt.nodes.clear()
links = nt.links

out = nt.nodes.new("ShaderNodeOutputMaterial")
emis = nt.nodes.new("ShaderNodeEmission")
ramp = nt.nodes.new("ShaderNodeValToRGB")
geo = nt.nodes.new("ShaderNodeNewGeometry")
sep = nt.nodes.new("ShaderNodeSeparateXYZ")
mapr = nt.nodes.new("ShaderNodeMapRange")

# Color by height (Z position) → gradient ramp
links.new(geo.outputs["Position"], sep.inputs["Vector"])
links.new(sep.outputs["Z"], mapr.inputs["Value"])
mapr.inputs["From Min"].default_value = -1.5
mapr.inputs["From Max"].default_value = 1.5
links.new(mapr.outputs["Result"], ramp.inputs["Fac"])

# Vibrant cool→warm gradient: deep violet → magenta → cyan
ramp.color_ramp.elements[0].position = 0.0
ramp.color_ramp.elements[0].color = (0.18, 0.02, 0.45, 1.0)   # violet
ramp.color_ramp.elements[1].position = 1.0
ramp.color_ramp.elements[1].color = (0.0, 0.85, 1.0, 1.0)     # cyan
mid = ramp.color_ramp.elements.new(0.5)
mid.color = (1.0, 0.1, 0.6, 1.0)                              # magenta

links.new(ramp.outputs["Color"], emis.inputs["Color"])
emis.inputs["Strength"].default_value = 2.2
links.new(emis.outputs["Emission"], out.inputs["Surface"])

surf.data.materials.append(mat)

# ---------------------------------------------------------------------------
# 3. World — dark gradient background
# ---------------------------------------------------------------------------

world = bpy.data.worlds.new("DuckyWorld")
scene.world = world
world.use_nodes = True
wnt = world.node_tree
wnt.nodes.clear()
wout = wnt.nodes.new("ShaderNodeOutputWorld")
wbg = wnt.nodes.new("ShaderNodeBackground")
wbg.inputs["Color"].default_value = (0.02, 0.01, 0.05, 1.0)
wbg.inputs["Strength"].default_value = 1.0
wnt.links.new(wbg.outputs["Background"], wout.inputs["Surface"])

# ---------------------------------------------------------------------------
# 4. Camera — slow push-in, looks down at an angle
# ---------------------------------------------------------------------------

bpy.ops.object.camera_add(location=(0, -6.5, 5.0))
cam = bpy.context.active_object
cam.name = "MainCam"
cam.rotation_euler = (math.radians(55), 0, 0)
cam.data.lens = 50
cam.data.dof.use_dof = True
cam.data.dof.focus_distance = 8.0
cam.data.dof.aperture_fstop = 2.8
scene.camera = cam

# gentle push: dolly slightly over the loop, return to start for seamlessness
cam.location = (0, -6.5, 5.0)
cam.keyframe_insert("location", frame=scene.frame_start)
cam.location = (0, -6.0, 5.3)
cam.keyframe_insert("location", frame=scene.frame_end // 2)
cam.location = (0, -6.5, 5.0)
cam.keyframe_insert("location", frame=scene.frame_end + 1)

# ---------------------------------------------------------------------------
# 5. EEVEE bloom / glow
# ---------------------------------------------------------------------------

# Blender 5.x: the compositor is a node-group datablock assigned to
# scene.compositing_node_group, with Group Input/Output nodes. Glow = Glare node.
# Wrapped defensively — bloom is polish; a failure here must not abort the build.
try:
    ng = bpy.data.node_groups.new("DuckyComp", "CompositorNodeTree")
    ng.interface.new_socket("Image", in_out="INPUT", socket_type="NodeSocketColor")
    ng.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    gin = ng.nodes.new("NodeGroupInput")
    gout = ng.nodes.new("NodeGroupOutput")
    gin.location = (-400, 0)
    gout.location = (400, 0)
    glare = ng.nodes.new("CompositorNodeGlare")
    _glare_opts = [i.identifier for i in glare.bl_rna.properties["glare_type"].enum_items]
    glare.glare_type = "BLOOM" if "BLOOM" in _glare_opts else "FOG_GLOW"
    glare.threshold = 0.8
    ng.links.new(gin.outputs["Image"], glare.inputs["Image"])
    ng.links.new(glare.outputs["Image"], gout.inputs["Image"])
    scene.compositing_node_group = ng
    print("BLOOM_OK type=%s" % glare.glare_type)
except Exception as e:
    print("BLOOM_SKIPPED %s: %s" % (type(e).__name__, e))

# ---------------------------------------------------------------------------
# 6. Output
# ---------------------------------------------------------------------------

scene.render.image_settings.file_format = "PNG"
scene.render.filepath = "//renders/ducky_loop_"

print("DUCKY_REFERENCE_BUILT objects=%d frames=%d" % (len(scene.objects), LOOP_FRAMES))
