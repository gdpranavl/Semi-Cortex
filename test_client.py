import base64
import json
import socket
import sys
import time

HOST, PORT = "127.0.0.1", 8765


def send(req, timeout=30):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    s.connect((HOST, PORT))
    s.sendall((json.dumps(req) + "\n").encode())
    f = s.makefile("rb")
    line = f.readline()
    s.close()
    return json.loads(line.decode())


def wait_for_server(max_wait=40):
    t0 = time.time()
    while time.time() - t0 < max_wait:
        try:
            r = send({"cmd": "ping"}, timeout=3)
            if r.get("ok"):
                return r
        except Exception:
            time.sleep(1)
    return None


print("Waiting for Blender socket server...")
ping = wait_for_server()
if not ping:
    print("FAIL: server never came up")
    sys.exit(1)
print("PING OK:", ping)

print("Resetting scene...")
print(send({"cmd": "reset"}))

code = """
bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=4, radius=1.5, location=(0,0,0))
o = bpy.context.active_object
o.name = "TestBlob"
for p in o.data.polygons:
    p.use_smooth = True
mat = bpy.data.materials.new("Glow")
mat.use_nodes = True
nt = mat.node_tree
nt.nodes.clear()
out = nt.nodes.new("ShaderNodeOutputMaterial")
em = nt.nodes.new("ShaderNodeEmission")
em.inputs["Color"].default_value = (0.0, 0.8, 1.0, 1.0)
em.inputs["Strength"].default_value = 3.0
nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
o.data.materials.append(mat)
"""
print("Sending exec (add glowing blob)...")
print(send({"cmd": "exec", "code": code}))

print("Requesting screenshot...")
shot = send({"cmd": "shot"})
if shot.get("ok"):
    data = base64.b64decode(shot["image_b64"])
    with open("D:/Groups/Inchara/Hackathons/Cerebras/test_shot.png", "wb") as fp:
        fp.write(data)
    print(f"SHOT OK: {len(data)} bytes -> test_shot.png")
else:
    print("SHOT FAIL:", shot.get("traceback"))
