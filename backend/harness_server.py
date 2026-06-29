"""
Runs INSIDE headless Blender (blender --background --python harness_server.py).
Reads JSON commands from stdin, writes JSON responses to stdout.

Commands:
  {"cmd": "execute", "code": "..."}
  {"cmd": "check", "expressions": ["...", "..."]}
  {"cmd": "render", "camera": "MainCam", "crop": null, "res": [512, 288]}
  {"cmd": "quit"}
"""

import base64
import json
import sys
import traceback
import os
from pathlib import Path

import bpy

RENDER_OUTPUT_DIR = Path(os.getenv("RENDER_OUTPUT_DIR", "/tmp/blender_renders"))
RENDER_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

_render_counter = 0


def serialize_manifest() -> dict:
    scene = bpy.context.scene
    objects = {}
    for obj in scene.objects:
        if obj.type not in ("MESH", "CURVE", "SURFACE", "META", "FONT", "GPENCIL", "ARMATURE", "EMPTY"):
            continue
        entry = {
            "type": obj.type,
            "location": list(obj.location),
            "scale": list(obj.scale),
            "rotation_euler": list(obj.rotation_euler),
            "material": obj.active_material.name if obj.active_material else None,
            "particle_systems": [ps.name for ps in (obj.particle_systems if hasattr(obj, 'particle_systems') else [])],
            "modifiers": [m.name for m in obj.modifiers],
            "collections": [c.name for c in obj.users_collection],
            "keyframes": [],
        }
        if obj.animation_data and obj.animation_data.action:
            frames = set()
            for fc in obj.animation_data.action.fcurves:
                for kp in fc.keyframe_points:
                    frames.add(int(kp.co.x))
            entry["keyframes"] = sorted(frames)
        objects[obj.name] = entry

    materials = {}
    for mat in bpy.data.materials:
        if mat.use_nodes and mat.node_tree:
            node_names = [n.name for n in mat.node_tree.nodes]
            materials[mat.name] = {
                "type": "nodes",
                "nodes": node_names,
            }
        else:
            materials[mat.name] = {"type": "simple"}

    cameras = {}
    for obj in scene.objects:
        if obj.type == "CAMERA":
            cameras[obj.name] = {
                "location": list(obj.location),
                "rotation_euler": list(obj.rotation_euler),
                "focal_length": obj.data.lens,
                "animated": bool(obj.animation_data),
                "keyframes": [],
            }

    return {
        "blender_version": ".".join(str(x) for x in bpy.app.version),
        "frame_range": [scene.frame_start, scene.frame_end],
        "fps": scene.render.fps,
        "objects": objects,
        "materials": materials,
        "cameras": cameras,
        "collections": [c.name for c in bpy.data.collections],
        "completed_steps": [],
        "last_render_path": None,
    }


def cmd_execute(code: str) -> dict:
    try:
        exec(code, {"bpy": bpy})  # noqa: S102
        return {"success": True, "manifest": serialize_manifest()}
    except Exception:
        return {"success": False, "traceback": traceback.format_exc(), "manifest": None}


def cmd_check(expressions: list[str]) -> dict:
    items = []
    context = {"bpy": bpy}
    for expr in expressions:
        try:
            value = eval(expr, context)  # noqa: S307
            items.append({
                "expression": expr,
                "passed": bool(value),
                "actual_value": repr(value),
                "error": None,
            })
        except Exception as e:
            items.append({
                "expression": expr,
                "passed": False,
                "actual_value": None,
                "error": str(e),
            })
    return {"items": items}


def cmd_render(camera: str, crop: list | None, res: list) -> dict:
    global _render_counter
    _render_counter += 1

    scene = bpy.context.scene
    scene.render.engine = "BLENDER_EEVEE_NEXT"
    scene.render.resolution_x = res[0]
    scene.render.resolution_y = res[1]
    scene.render.resolution_percentage = 100

    # Set camera
    cam_obj = bpy.data.objects.get(camera)
    if cam_obj:
        scene.camera = cam_obj

    render_path = str(RENDER_OUTPUT_DIR / f"render_{_render_counter:04d}.png")
    scene.render.filepath = render_path
    scene.render.image_settings.file_format = "PNG"

    try:
        bpy.ops.render.render(write_still=True)
        with open(render_path, "rb") as f:
            image_b64 = base64.b64encode(f.read()).decode()
        return {"success": True, "image_b64": image_b64, "render_path": render_path}
    except Exception:
        return {"success": False, "traceback": traceback.format_exc()}


def main():
    # Signal ready to parent process
    sys.stdout.write("READY\n")
    sys.stdout.flush()

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as e:
            sys.stdout.write(json.dumps({"error": f"Invalid JSON: {e}"}) + "\n")
            sys.stdout.flush()
            continue

        cmd = msg.get("cmd")
        if cmd == "execute":
            result = cmd_execute(msg["code"])
        elif cmd == "check":
            result = cmd_check(msg["expressions"])
        elif cmd == "render":
            result = cmd_render(
                msg.get("camera", "MainCam"),
                msg.get("crop"),
                msg.get("res", [512, 288]),
            )
        elif cmd == "quit":
            break
        else:
            result = {"error": f"Unknown command: {cmd}"}

        sys.stdout.write(json.dumps(result) + "\n")
        sys.stdout.flush()


main()
