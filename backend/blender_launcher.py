"""Auto-launch + manage a separate visible Blender instance."""

import subprocess
import time

import blender_client as bl
from config import BLENDER_EXE, BLENDER_SERVER_SCRIPT

_proc: subprocess.Popen | None = None


def ensure_running(wait: float = 25.0) -> bool:
    """If no Blender socket server is reachable, launch a fresh visible instance.
    Returns True once the socket responds (or is already up)."""
    global _proc

    if bl.is_up():
        return True

    try:
        _proc = subprocess.Popen([BLENDER_EXE, "--python", BLENDER_SERVER_SCRIPT])
    except FileNotFoundError:
        return False

    # poll for the socket to come alive
    t0 = time.time()
    while time.time() - t0 < wait:
        if bl.is_up():
            return True
        time.sleep(1.0)
    return False


def status() -> dict:
    return {
        "up": bl.is_up(),
        "pid": _proc.pid if _proc else None,
    }
