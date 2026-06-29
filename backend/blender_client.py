"""Sync socket client for the in-Blender server (blender_server.py)."""

import json
import socket
import time

from config import BLENDER_HOST, BLENDER_PORT


def _send(req: dict, timeout: float = 30.0) -> dict:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    s.connect((BLENDER_HOST, BLENDER_PORT))
    s.sendall((json.dumps(req) + "\n").encode())
    f = s.makefile("rb")
    line = f.readline()
    s.close()
    return json.loads(line.decode())


def ping(timeout: float = 3.0) -> dict:
    return _send({"cmd": "ping"}, timeout=timeout)


def is_up() -> bool:
    try:
        return ping().get("ok", False)
    except Exception:
        return False


def reset() -> dict:
    return _send({"cmd": "reset"})


def execute(code: str) -> dict:
    return _send({"cmd": "exec", "code": code})


def screenshot() -> dict:
    return _send({"cmd": "shot"}, timeout=30.0)
