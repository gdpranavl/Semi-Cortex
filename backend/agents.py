"""
The two agents:
  - Orchestrator (zai-glm-4.7): prompt -> ordered list of steps (JSON)
  - Executor (gemma-4-31b): step -> raw bpy code (streamed)
"""

import json
import re

import cerebras_client as cc
from config import ORCHESTRATOR_MODEL, EXECUTOR_MODEL


# ---------------------------------------------------------------------------
# Shared Blender 5.1 ground rules (injected into the executor)
# ---------------------------------------------------------------------------

BLENDER_51_RULES = """
You write Blender 5.1 Python (bpy). Hard rules:
- Output RAW Python only. No markdown fences, no ``` , no prose, no comments-as-explanation.
- Do NOT write `import bpy` — it is already available.
- Render engine id is 'BLENDER_EEVEE' (NOT 'BLENDER_EEVEE_NEXT').
- There is NO scene.eevee bloom in 5.1. Do not set scene.eevee.use_bloom.
- Actions are "slotted" in 5.1: NEVER access action.fcurves directly. Use obj.keyframe_insert(...) only; do not iterate fcurves.
- Use only headless-safe data API. Allowed bpy.ops: mesh.*, object.*, curve.*. Avoid wm.*, screen.*, view3d.*, render.render.
- Reference objects by the exact names already created in earlier steps.
- For glow, increase Emission Strength (3-6); bloom is added later in the compositor.
- Smooth shading: set polygon.use_smooth = True or use bpy.ops.object.shade_smooth().
- For seamless loops: make frame 1 state equal to the final frame state (e.g. rotate exactly 2*pi).
- Keep code short and self-contained for ONE step. End cleanly.
""".strip()

VIEWPORT_RENDERED_SNIPPET = """
for _area in bpy.context.screen.areas:
    if _area.type == 'VIEW_3D':
        _area.spaces[0].shading.type = 'RENDERED'
""".strip()


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------

_ORCH_SYSTEM = """You are the planner for BlenderMind, which autonomously builds abstract looping motion-graphics scenes in Blender 5.1 (Ducky 3D style: procedural, vibrant gradients, emission glow, smooth seamless loops).

Given a scene prompt, output a JSON object:
{
  "scene_summary": "one sentence",
  "steps": [
    {"id": "step_1", "title": "short title", "intent": "detailed instruction for the code generator: exact object names, values, what to create"}
  ]
}

Rules:
- 6 to 9 steps. Logical order: scene/render setup -> create geometry -> material/color -> modifiers/displacement -> animation (seamless loop over 120 frames) -> camera -> light.
- Always make step_1 set engine 'BLENDER_EEVEE', frame_start=1, frame_end=120, fps=30, set the 3D viewport shading to 'RENDERED', and delete default objects.
- Use only procedural geometry (primitives + modifiers). No external assets. No geometry nodes.
- Be specific in 'intent' — name objects, give numeric values, describe the look.
- Output ONLY the JSON. No markdown, no prose."""


def _extract_json(text: str) -> str:
    text = re.sub(r"^```(?:json)?\s*", "", text.strip())
    text = re.sub(r"```\s*$", "", text.strip())
    # grab the outermost {...}
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1:
        return text[start:end + 1]
    return text


def plan(prompt: str) -> dict:
    """Call the orchestrator -> dict with scene_summary + steps."""
    raw = cc.complete(
        model=ORCHESTRATOR_MODEL,
        messages=[
            {"role": "system", "content": _ORCH_SYSTEM},
            {"role": "user", "content": f"Scene prompt: {prompt}\n\nOutput the JSON plan."},
        ],
        temperature=0.6,
        max_tokens=4000,
    )
    data = json.loads(_extract_json(raw))
    # normalise
    steps = data.get("steps", [])
    for i, s in enumerate(steps, 1):
        s.setdefault("id", f"step_{i}")
        s.setdefault("title", f"Step {i}")
        s.setdefault("intent", "")
    return {"scene_summary": data.get("scene_summary", ""), "steps": steps, "raw": raw}


# ---------------------------------------------------------------------------
# Executor
# ---------------------------------------------------------------------------

_EXEC_SYSTEM = BLENDER_51_RULES


def _exec_user_message(step: dict, prior_code: list[str], traceback: str | None) -> str:
    parts = [f"Step: {step['title']}\nInstruction: {step['intent']}"]
    if prior_code:
        joined = "\n\n".join(prior_code[-3:])
        parts.append(f"\nCode already executed in earlier steps (objects/materials exist):\n{joined}")
    if traceback:
        parts.append(f"\nYour previous attempt for THIS step failed:\n{traceback}\nFix it. Output corrected raw Python only.")
    parts.append("\nWrite the raw bpy Python for this step now.")
    return "\n".join(parts)


def stream_step_code(step: dict, prior_code: list[str], traceback: str | None = None):
    """Yields code deltas from the executor for one step."""
    yield from cc.stream(
        model=EXECUTOR_MODEL,
        messages=[
            {"role": "system", "content": _EXEC_SYSTEM},
            {"role": "user", "content": _exec_user_message(step, prior_code, traceback)},
        ],
        temperature=0.2,
        max_tokens=2500,
    )


def clean_code(raw: str) -> str:
    """Strip markdown fences and stray 'import bpy'."""
    raw = re.sub(r"^```(?:python)?\s*\n?", "", raw.strip(), flags=re.MULTILINE)
    raw = re.sub(r"\n?```\s*$", "", raw.strip(), flags=re.MULTILINE)
    raw = re.sub(r"^\s*import bpy\s*$", "", raw, flags=re.MULTILINE)
    return raw.strip()
