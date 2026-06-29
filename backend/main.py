"""
BlenderMind backend.
  GET  /             -> served by the Next.js UI (this only exposes the API)
  GET  /health       -> blender + key status
  POST /launch       -> (re)launch the separate Blender instance
  POST /generate     -> {prompt} -> {session_id}; runs the pipeline in a thread
  GET  /stream/{id}  -> SSE event stream

Every API call (orchestrator, executor, blender exec, screenshot) emits a
structured `log` event with timing + a detail payload for the collapsible UI log.
"""

import asyncio
import json
import os
import queue
import threading
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse, JSONResponse, Response
from pydantic import BaseModel

import agents
import blender_client as bl
import blender_launcher
from config import MAX_ITERATIONS_PER_STEP, ORCHESTRATOR_MODEL, EXECUTOR_MODEL

app = FastAPI(title="BlenderMind")

_queues: dict[str, queue.Queue] = {}
_DONE = object()

# Force the live viewport into rendered shading so emission/materials show.
_FORCE_RENDERED = """
for _area in bpy.context.screen.areas:
    if _area.type == 'VIEW_3D':
        for _sp in _area.spaces:
            if _sp.type == 'VIEW_3D':
                _sp.shading.type = 'RENDERED'
"""


class GenerateBody(BaseModel):
    prompt: str
    api_key: str | None = None


def _cors_headers(request: Request) -> dict[str, str]:
    """Minimal CORS handling for browser preflight and SSE access."""
    origin = request.headers.get("origin") or "*"
    requested_headers = request.headers.get("access-control-request-headers", "Content-Type")
    return {
        "Access-Control-Allow-Origin": origin,
        "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
        "Access-Control-Allow-Headers": requested_headers,
        "Access-Control-Max-Age": "86400",
        "Vary": "Origin",
    }


@app.middleware("http")
async def _add_cors_headers(request: Request, call_next):
    if request.method == "OPTIONS":
        return Response(status_code=204, headers=_cors_headers(request))

    response = await call_next(request)
    if request.headers.get("origin"):
        for key, value in _cors_headers(request).items():
            response.headers[key] = value
    return response


def emit(sid: str, event: dict) -> None:
    q = _queues.get(sid)
    if q is not None:
        q.put(event)


def log(sid: str, category: str, message: str, level: str = "info",
        detail: str | None = None, duration_ms: float | None = None) -> None:
    """Structured activity-log event for the UI feed (collapsible if detail set)."""
    emit(sid, {
        "type": "log",
        "ts": time.time(),
        "category": category,       # orchestrator | executor | blender | system
        "level": level,             # info | success | error
        "message": message,
        "detail": detail,
        "duration_ms": round(duration_ms, 1) if duration_ms is not None else None,
    })


def _json_detail(payload: dict) -> str:
    return json.dumps(payload, indent=2, sort_keys=True)


# ---------------------------------------------------------------------------
# Pipeline (worker thread)
# ---------------------------------------------------------------------------

def run_pipeline(sid: str, prompt: str, api_key: str | None = None) -> None:
    t0 = time.time()
    try:
        if api_key:
            import cerebras_client as cc
            cc.set_request_api_key(api_key)

        # --- ensure Blender ---
        log(sid, "system", "Checking Blender instance…")
        if not bl.is_up():
            log(sid, "system", "Blender not reachable — launching a fresh instance…", "info")
            if not blender_launcher.ensure_running():
                log(sid, "system", "Could not launch Blender.", "error")
                emit(sid, {"type": "error", "message": "Blender could not be launched."})
                return
        log(sid, "blender", "Blender connected.", "success")

        bl.reset()
        bl.execute(_FORCE_RENDERED)
        log(sid, "blender", "Scene reset · viewport set to Rendered shading", "success")

        # --- orchestrator ---
        log(sid, "orchestrator", f"POST /chat/completions · {ORCHESTRATOR_MODEL} · planning scene", "info",
            detail=_json_detail({
                "prompt": prompt,
                "model": ORCHESTRATOR_MODEL,
                "api_key_source": "browser" if api_key else "env",
            }))
        tp = time.time()
        plan = agents.plan(prompt)
        dt = (time.time() - tp) * 1000
        steps = plan["steps"]
        log(sid, "orchestrator", f"Plan ready · {len(steps)} steps", "success",
            detail=_json_detail({
                "scene_summary": plan["scene_summary"],
                "step_count": len(steps),
                "raw": plan.get("raw", ""),
            }), duration_ms=dt)
        emit(sid, {"type": "plan", "scene_summary": plan["scene_summary"], "steps": steps})

        prior_code: list[str] = []

        for idx, step in enumerate(steps):
            emit(sid, {"type": "step_start", "step_id": step["id"], "title": step["title"],
                       "index": idx, "total": len(steps)})
            log(sid, "system", f"Step {idx + 1}/{len(steps)} — {step['title']}", "info",
                detail=_json_detail(step))

            traceback = None
            success = False
            for attempt in range(1, MAX_ITERATIONS_PER_STEP + 1):
                # ---- executor (streamed) ----
                label = f"POST /chat/completions · {EXECUTOR_MODEL} · {step['id']} attempt {attempt}"
                log(sid, "executor", label, "info",
                    detail=_json_detail({
                        "step_id": step["id"],
                        "attempt": attempt,
                        "prior_steps": len(prior_code),
                    }))
                tc = time.time()
                chunks: list[str] = []
                for delta in agents.stream_step_code(step, prior_code, traceback):
                    chunks.append(delta)
                    emit(sid, {"type": "code_chunk", "step_id": step["id"], "delta": delta})
                code = agents.clean_code("".join(chunks))
                dt = (time.time() - tc) * 1000
                approx_tok = int(len("".join(chunks)) / 4)
                log(sid, "executor",
                    f"Code generated · ~{approx_tok} tok · {approx_tok / max(dt/1000, 0.001):.0f} tok/s",
                    "success", detail=code, duration_ms=dt)
                emit(sid, {"type": "step_code", "step_id": step["id"], "attempt": attempt, "code": code})

                # ---- blender exec ----
                log(sid, "blender", f"exec → Blender · {step['id']} attempt {attempt}", "info")
                te = time.time()
                result = bl.execute(code)
                dt = (time.time() - te) * 1000
                if result.get("ok"):
                    prior_code.append(code)
                    success = True
                    log(sid, "blender", "Executed OK", "success", duration_ms=dt)
                    emit(sid, {"type": "exec_result", "step_id": step["id"], "ok": True})
                    break
                else:
                    traceback = result.get("traceback", "unknown error")
                    log(sid, "blender", f"Execution error (attempt {attempt})", "error",
                        detail=traceback, duration_ms=dt)
                    emit(sid, {"type": "exec_result", "step_id": step["id"], "ok": False,
                               "attempt": attempt, "traceback": traceback})

            # ---- screenshot ----
            log(sid, "blender", "screenshot → viewport", "info")
            ts = time.time()
            shot = bl.screenshot()
            dt = (time.time() - ts) * 1000
            if shot.get("ok"):
                kb = int(len(shot["image_b64"]) * 0.75 / 1024)
                log(sid, "blender", f"Viewport captured · {kb} KB", "success", duration_ms=dt)
                emit(sid, {"type": "render", "step_id": step["id"], "image_b64": shot["image_b64"]})
            else:
                log(sid, "blender", "Screenshot failed", "error", detail=shot.get("traceback"))

            emit(sid, {"type": "step_done", "step_id": step["id"], "success": success})

        elapsed = round(time.time() - t0, 1)
        log(sid, "system", f"Scene complete in {elapsed}s", "success",
            detail=_json_detail({"elapsed_seconds": elapsed, "steps": len(steps)}))
        emit(sid, {"type": "scene_complete", "elapsed": elapsed, "steps": len(steps)})

    except Exception as e:
        import traceback as tb
        log(sid, "system", f"{type(e).__name__}: {e}", "error", detail=tb.format_exc())
        emit(sid, {"type": "error", "message": f"{type(e).__name__}: {e}"})
    finally:
        import cerebras_client as cc
        cc.clear_request_api_key()
        q = _queues.get(sid)
        if q is not None:
            q.put(_DONE)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/health")
def health():
    return {
        "blender_up": bl.is_up(),
        "cerebras_key": bool(os.environ.get("CEREBRAS_API_KEY")),
        "orchestrator_model": ORCHESTRATOR_MODEL,
        "executor_model": EXECUTOR_MODEL,
    }


@app.options("/{path:path}")
def options_preflight(path: str, request: Request):
    return Response(status_code=204, headers=_cors_headers(request))


@app.post("/launch")
def launch():
    ok = blender_launcher.ensure_running()
    return {"launched": ok, **blender_launcher.status()}


@app.post("/generate")
def generate(body: GenerateBody):
    sid = uuid.uuid4().hex[:8]
    _queues[sid] = queue.Queue()
    log(sid, "frontend", "POST /generate received", "info", detail=_json_detail({
        "prompt": body.prompt,
        "api_key_provided": bool(body.api_key),
    }))
    threading.Thread(target=run_pipeline, args=(sid, body.prompt, body.api_key), daemon=True).start()
    return JSONResponse({"session_id": sid})


@app.get("/stream/{sid}")
async def stream(sid: str):
    q = _queues.get(sid)
    if q is None:
        return JSONResponse({"error": "unknown session"}, status_code=404)

    log(sid, "frontend", "SSE stream connected", "success", detail=_json_detail({"session_id": sid}))

    async def gen():
        loop = asyncio.get_event_loop()
        while True:
            item = await loop.run_in_executor(None, q.get)
            if item is _DONE:
                yield "event: done\ndata: {}\n\n"
                break
            yield f"data: {json.dumps(item)}\n\n"
        _queues.pop(sid, None)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.on_event("startup")
def _startup():
    # Launch the separate Blender instance in the background so the UI is ready.
    threading.Thread(target=blender_launcher.ensure_running, daemon=True).start()
