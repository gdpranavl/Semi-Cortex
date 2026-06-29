"""
Runs INSIDE a *visible* Blender 5.1 GUI session:

    blender.exe --python blender_server.py

Starts a localhost socket server (on a background thread) that accepts
newline-delimited JSON commands. Code is executed on Blender's MAIN thread via
a bpy.app.timers callback, so the 3D viewport updates live and the window stays
responsive — the user watches the scene build itself.

Protocol (newline-delimited JSON, one request -> one response):
    {"cmd": "ping"}                       -> {"ok": true, "version": "5.1.0"}
    {"cmd": "exec", "code": "..."}        -> {"ok": true} | {"ok": false, "traceback": "..."}
    {"cmd": "shot"}                       -> {"ok": true, "image_b64": "..."}
    {"cmd": "reset"}                      -> {"ok": true}   (clears the scene)
"""

import base64
import json
import os
import queue
import socket
import tempfile
import threading
import traceback

import bpy

HOST = "127.0.0.1"
PORT = int(os.environ.get("BLENDER_SERVER_PORT", "8765"))
SHOT_PATH = os.path.join(tempfile.gettempdir(), "blendermind_shot.png")

# Each item: (request_dict, response_queue). Main thread fills the response queue.
_work = queue.Queue()


# ---------------------------------------------------------------------------
# Main-thread command handlers (called from the timer)
# ---------------------------------------------------------------------------

def _find_view3d():
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                region = next((r for r in area.regions if r.type == "WINDOW"), None)
                return window, area, region
    return None, None, None


def _handle(req: dict) -> dict:
    cmd = req.get("cmd")

    if cmd == "ping":
        return {"ok": True, "version": bpy.app.version_string}

    if cmd == "reset":
        bpy.ops.object.select_all(action="SELECT")
        bpy.ops.object.delete()
        return {"ok": True}

    if cmd == "exec":
        code = req.get("code", "")
        try:
            exec(code, {"bpy": bpy, "__name__": "__blendermind__"})
            # Nudge the viewport to redraw so the user sees the change immediately
            for area in bpy.context.screen.areas:
                area.tag_redraw()
            return {"ok": True}
        except Exception:
            return {"ok": False, "traceback": traceback.format_exc()}

    if cmd == "shot":
        try:
            window, area, region = _find_view3d()
            if area is None:
                return {"ok": False, "traceback": "No VIEW_3D area found"}
            with bpy.context.temp_override(window=window, area=area, region=region):
                bpy.ops.render.opengl(write_still=False)
            # opengl render result -> save to file
            bpy.data.images["Render Result"].save_render(filepath=SHOT_PATH)
            with open(SHOT_PATH, "rb") as f:
                b64 = base64.b64encode(f.read()).decode()
            return {"ok": True, "image_b64": b64}
        except Exception:
            return {"ok": False, "traceback": traceback.format_exc()}

    return {"ok": False, "traceback": f"unknown cmd: {cmd}"}


def _timer():
    """Runs on the main thread; drains the work queue."""
    try:
        while True:
            req, resp_q = _work.get_nowait()
            try:
                resp_q.put(_handle(req))
            except Exception:
                resp_q.put({"ok": False, "traceback": traceback.format_exc()})
    except queue.Empty:
        pass
    return 0.05  # call again in 50ms


# ---------------------------------------------------------------------------
# Background socket thread
# ---------------------------------------------------------------------------

def _serve():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((HOST, PORT))
    srv.listen(5)
    print(f"[blendermind] socket server listening on {HOST}:{PORT}")

    while True:
        conn, _ = srv.accept()
        try:
            conn_file = conn.makefile("rwb")
            line = conn_file.readline()
            if not line:
                conn.close()
                continue
            req = json.loads(line.decode())

            resp_q = queue.Queue()
            _work.put((req, resp_q))
            result = resp_q.get()  # block until main thread handles it

            conn_file.write((json.dumps(result) + "\n").encode())
            conn_file.flush()
        except Exception:
            try:
                conn.sendall((json.dumps({"ok": False, "traceback": traceback.format_exc()}) + "\n").encode())
            except Exception:
                pass
        finally:
            conn.close()


def register():
    bpy.app.timers.register(_timer, persistent=True)
    t = threading.Thread(target=_serve, daemon=True)
    t.start()
    print("[blendermind] ready")


register()
