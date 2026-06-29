"""
Blender harness — wraps headless bpy execution.

In the real implementation this runs inside a persistent Blender Python process
started with: blender --background --python harness_server.py

For local dev without Blender installed, set BLENDER_MOCK=1 to get a mock
harness that returns plausible-looking results without actually running bpy.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import subprocess
import sys
import time
import textwrap
from pathlib import Path

from app.schemas import CheckItem, CheckResult, ExecuteResult, RenderResult, SceneManifest


BLENDER_MOCK = os.getenv("BLENDER_MOCK", "0") == "1"
BLENDER_EXECUTABLE = os.getenv("BLENDER_EXECUTABLE", "blender")
EXECUTE_TIMEOUT_S = 10
RENDER_TIMEOUT_S = 30
RENDER_OUTPUT_DIR = Path(os.getenv("RENDER_OUTPUT_DIR", "/tmp/blender_renders"))


# ---------------------------------------------------------------------------
# Mock harness (dev / CI without Blender)
# ---------------------------------------------------------------------------

class MockHarness:
    """Returns plausible success responses without running Blender."""

    def __init__(self):
        self._manifest = SceneManifest()

    async def execute(self, code: str) -> ExecuteResult:
        await asyncio.sleep(0.1)  # simulate execution time
        return ExecuteResult(
            success=True,
            manifest=self._manifest,
            duration_ms=100.0,
        )

    async def check(self, expressions: list[str]) -> CheckResult:
        items = [
            CheckItem(expression=expr, passed=True, actual_value="<mock>")
            for expr in expressions
        ]
        return CheckResult(all_passed=True, items=items)

    async def render(
        self,
        camera: str = "MainCam",
        crop: tuple | None = None,
        res: tuple = (512, 288),
    ) -> RenderResult:
        await asyncio.sleep(0.2)
        # Return a 1x1 transparent PNG as placeholder
        tiny_png_b64 = (
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk"
            "YPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
        )
        return RenderResult(
            success=True,
            image_b64=tiny_png_b64,
            duration_ms=200.0,
        )

    async def close(self):
        pass


# ---------------------------------------------------------------------------
# Real harness (requires Blender installed)
# ---------------------------------------------------------------------------

# The harness works by launching a persistent Blender subprocess that runs
# harness_server.py (an asyncio socket server inside bpy context).
# The main process communicates over a local Unix/TCP socket.

HARNESS_SERVER_SCRIPT = Path(__file__).parent.parent / "harness_server.py"


class BlenderHarness:
    """
    Manages a persistent headless Blender subprocess.
    Communicates via JSON over stdout/stdin pipes (simple, no socket needed for MVP).
    """

    def __init__(self):
        self._proc: subprocess.Popen | None = None
        self._manifest = SceneManifest()

    async def start(self):
        RENDER_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

        self._proc = await asyncio.create_subprocess_exec(
            BLENDER_EXECUTABLE,
            "--background",
            "--python", str(HARNESS_SERVER_SCRIPT),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        # Wait for ready signal
        line = await asyncio.wait_for(self._proc.stdout.readline(), timeout=30.0)
        if b"READY" not in line:
            raise RuntimeError(f"Blender harness failed to start. Got: {line!r}")

    async def _send(self, payload: dict) -> dict:
        data = json.dumps(payload).encode() + b"\n"
        self._proc.stdin.write(data)
        await self._proc.stdin.drain()

        response_line = await asyncio.wait_for(
            self._proc.stdout.readline(), timeout=60.0
        )
        return json.loads(response_line.decode())

    async def execute(self, code: str) -> ExecuteResult:
        t0 = time.monotonic()
        try:
            result = await asyncio.wait_for(
                self._send({"cmd": "execute", "code": code}),
                timeout=EXECUTE_TIMEOUT_S,
            )
        except asyncio.TimeoutError:
            return ExecuteResult(
                success=False,
                traceback=f"Execution timed out after {EXECUTE_TIMEOUT_S}s",
                duration_ms=(time.monotonic() - t0) * 1000,
            )

        manifest = None
        if result.get("manifest"):
            try:
                manifest = SceneManifest.model_validate(result["manifest"])
                self._manifest = manifest
            except Exception:
                pass

        return ExecuteResult(
            success=result.get("success", False),
            traceback=result.get("traceback"),
            manifest=manifest,
            duration_ms=(time.monotonic() - t0) * 1000,
        )

    async def check(self, expressions: list[str]) -> CheckResult:
        result = await self._send({"cmd": "check", "expressions": expressions})
        items = [CheckItem(**item) for item in result["items"]]
        return CheckResult(
            all_passed=all(i.passed for i in items),
            items=items,
        )

    async def render(
        self,
        camera: str = "MainCam",
        crop: tuple | None = None,
        res: tuple = (512, 288),
    ) -> RenderResult:
        t0 = time.monotonic()
        try:
            result = await asyncio.wait_for(
                self._send({
                    "cmd": "render",
                    "camera": camera,
                    "crop": list(crop) if crop else None,
                    "res": list(res),
                }),
                timeout=RENDER_TIMEOUT_S,
            )
        except asyncio.TimeoutError:
            return RenderResult(
                success=False,
                timed_out=True,
                duration_ms=(time.monotonic() - t0) * 1000,
            )

        return RenderResult(
            success=result.get("success", False),
            image_b64=result.get("image_b64"),
            render_path=result.get("render_path"),
            duration_ms=(time.monotonic() - t0) * 1000,
        )

    async def close(self):
        if self._proc:
            self._proc.stdin.write(b'{"cmd": "quit"}\n')
            await self._proc.stdin.drain()
            await self._proc.wait()


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

def create_harness() -> MockHarness | BlenderHarness:
    if BLENDER_MOCK:
        return MockHarness()
    return BlenderHarness()
