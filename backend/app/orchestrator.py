"""
Orchestrator layer — GLM-4.7 on Cerebras.
Decomposes a user prompt into an ordered StepList.
Also handles replanning when a step fails.
"""

import json
import re

from pydantic import ValidationError

from app.cerebras_client import complete, ORCHESTRATOR_MODEL
from app.schemas import Archetype, SceneManifest, Step, StepList


# ---------------------------------------------------------------------------
# Archetype routing
# ---------------------------------------------------------------------------

_ARCHETYPE_KEYWORDS: dict[Archetype, list[str]] = {
    Archetype.A: [
        "particle", "swarm", "burst", "emit", "formation", "converge",
        "disperse", "explosion", "smoke", "dust", "flock",
    ],
    Archetype.B: [
        "kaleidoscope", "geometric", "abstract", "loop", "motion graphic",
        "pattern", "symmetric", "array", "tile", "mosaic", "fractal",
    ],
    Archetype.C: [
        "sculpture", "data", "grow", "morph", "structure", "tower",
        "landscape", "terrain", "organic", "creature", "form",
    ],
}


def route_archetype(prompt: str) -> Archetype:
    prompt_lower = prompt.lower()
    scores = {arch: 0 for arch in Archetype}
    for arch, keywords in _ARCHETYPE_KEYWORDS.items():
        for kw in keywords:
            if kw in prompt_lower:
                scores[arch] += 1
    best = max(scores, key=lambda a: scores[a])
    # Default to B if no strong signal — it's the safest archetype
    return best if scores[best] > 0 else Archetype.B


# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = """You are the Orchestrator for BlenderMind, a system that autonomously builds animated 3D scenes in Blender using Python (bpy).

Your job: receive a user's scene description and output a JSON StepList that the Executor will follow to build the scene step by step.

## Rules
- Output ONLY valid JSON. No explanation, no markdown fences.
- Each step must have a unique id like "step_001", "step_002", etc.
- Steps must be ordered — dependencies must be completed before the dependent step.
- Keep steps focused: one concern per step (scene setup, add object, add material, add modifier, animate, camera, render settings).
- programmatic success_criteria must be valid Python expressions evaluable in a bpy context.
- Total steps: 6–12 for a complete scene. Never fewer than 5, never more than 15.
- No external asset imports. All geometry is procedural bpy primitives only.
- No bpy.ops calls that require UI context (e.g. no bpy.ops.render.render, no bpy.ops.screen.*).
- EEVEE_NEXT engine only inside the generation loop.
- Frame range: 1–120, 24fps.

## Step JSON schema
{
  "id": "step_001",
  "title": "Short human-readable title",
  "intent": "Detailed intent for the code generator. Be specific about object names, values, and expected state.",
  "dependencies": [],
  "success_criteria": {
    "programmatic": [
      {"expression": "len(bpy.data.objects) > 0", "description": "Objects exist"}
    ],
    "visual": {"description": "..."} or null
  },
  "max_iterations": 5,
  "bpy_context_hints": ["hint 1", "hint 2"]
}

## Output schema
{
  "steps": [...],
  "archetype": "A" | "B" | "C",
  "scene_summary": "One sentence describing the final scene"
}
"""

_REPLAN_SYSTEM_PROMPT = """You are the Orchestrator for BlenderMind. A step has failed during scene generation.

Your job: given the failed step, the current scene manifest, and the failure reason, output a revised StepList for the REMAINING steps only (do not re-emit already completed steps).

Same JSON rules as before. Output ONLY valid JSON. Adjust or replace the failed step and any downstream steps that depend on it.
"""


# ---------------------------------------------------------------------------
# Main functions
# ---------------------------------------------------------------------------

def _extract_json(text: str) -> str:
    """Strip any accidental markdown fences from model output."""
    text = re.sub(r"^```(?:json)?\s*\n?", "", text, flags=re.MULTILINE)
    text = re.sub(r"\n?```\s*$", "", text, flags=re.MULTILINE)
    return text.strip()


async def plan(prompt: str, archetype: Archetype) -> StepList:
    """Call GLM-4.7 to decompose the prompt into a StepList."""
    user_message = (
        f"Scene prompt: {prompt}\n"
        f"Archetype: {archetype.value} ({'Particle swarm formation' if archetype == Archetype.A else 'Procedural geometric kaleidoscope' if archetype == Archetype.B else 'Abstract data sculpture'})\n\n"
        "Generate the StepList JSON."
    )

    raw = await complete(
        model=ORCHESTRATOR_MODEL,
        messages=[
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": user_message},
        ],
        temperature=0.1,
        max_tokens=6000,
    )

    raw = _extract_json(raw)

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        # Retry once with error feedback
        retry_msg = (
            f"Your previous output was not valid JSON. Error: {e}\n"
            f"Raw output was:\n{raw}\n\n"
            "Please output only valid JSON with no markdown fencing."
        )
        raw2 = await complete(
            model=ORCHESTRATOR_MODEL,
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": user_message},
                {"role": "assistant", "content": raw},
                {"role": "user", "content": retry_msg},
            ],
            temperature=0.1,
            max_tokens=6000,
        )
        data = json.loads(_extract_json(raw2))

    # Force archetype to match our routing decision
    data["archetype"] = archetype.value

    try:
        return StepList.model_validate(data)
    except ValidationError as e:
        raise ValueError(f"Orchestrator output failed schema validation: {e}") from e


async def replan(
    completed_step_ids: list[str],
    failed_step: Step,
    failure_reason: str,
    manifest: SceneManifest,
) -> list[Step]:
    """Call GLM-4.7 to replan remaining steps after a failure."""
    user_message = (
        f"Completed steps: {completed_step_ids}\n"
        f"Failed step: {failed_step.model_dump_json(indent=2)}\n"
        f"Failure reason: {failure_reason}\n"
        f"Current scene manifest:\n{manifest.model_dump_json(indent=2)}\n\n"
        "Output revised remaining steps as a JSON array of step objects."
    )

    raw = await complete(
        model=ORCHESTRATOR_MODEL,
        messages=[
            {"role": "system", "content": _REPLAN_SYSTEM_PROMPT},
            {"role": "user", "content": user_message},
        ],
        temperature=0.1,
        max_tokens=4000,
    )

    raw = _extract_json(raw)

    # Model may return {"steps": [...]} or just [...]
    data = json.loads(raw)
    if isinstance(data, dict):
        steps_data = data.get("steps", data)
    else:
        steps_data = data

    return [Step.model_validate(s) for s in steps_data]
