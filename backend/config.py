"""Central config — model IDs, ports, paths."""

import os
from pathlib import Path


def _load_dotenv() -> None:
    """Minimal .env loader (no dependency). Looks in project root and backend/."""
    for env_path in (Path(__file__).parent.parent / ".env", Path(__file__).parent / ".env"):
        if env_path.exists():
            for line in env_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, val = line.partition("=")
                os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


_load_dotenv()

ORCHESTRATOR_MODEL = os.environ.get("ORCHESTRATOR_MODEL", "zai-glm-4.7")
EXECUTOR_MODEL = os.environ.get("EXECUTOR_MODEL", "gemma-4-31b")

BLENDER_HOST = "127.0.0.1"
BLENDER_PORT = int(os.environ.get("BLENDER_SERVER_PORT", "8765"))

# Path to the Blender executable the backend auto-launches.
BLENDER_EXE = os.environ.get("BLENDER_EXE", r"A:\Blender\Blender 5.1.0\blender.exe")
# The in-Blender socket server script (sits at project root).
BLENDER_SERVER_SCRIPT = str(Path(__file__).parent.parent / "blender_server.py")

MAX_ITERATIONS_PER_STEP = 3  # keep tight for the live demo
