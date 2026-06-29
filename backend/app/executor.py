"""
Executor layer — Gemma 4 31B on Cerebras.
Per-step code generation + the check/render/visual correction loop.
"""

from __future__ import annotations

import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../../patterns'))

from app.cerebras_client import stream_complete, EXECUTOR_MODEL
from app.guards import sanitize, CodeGuardError
from app.schemas import (
    CheckItem,
    CheckResult,
    ExecuteResult,
    IterationResult,
    RenderResult,
    SceneManifest,
    Step,
    StepResult,
    StepStatus,
)

try:
    from archetype_b import get_patterns_for_step
except ImportError:
    def get_patterns_for_step(intent: str, hints: list[str]) -> str:
        return "# Pattern library not loaded"


# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = """You are the Executor for BlenderMind. You write Blender Python (bpy) code to build 3D scenes.

## Critical rules
- Output ONLY raw Python code. No markdown fences. No ``` wrapping. No explanation.
- Do NOT write `import bpy` — it is already in the execution context.
- Do NOT call bpy.ops.render.render() — rendering is handled externally.
- Do NOT call any bpy.ops that require a UI context (no bpy.ops.screen.*, bpy.ops.view3d.*, bpy.ops.wm.*).
- Use object names exactly as they appear in the Scene Manifest. Never reference objects not in the manifest.
- Write self-contained code: set up any context you need (select object, set mode) before using it.
- Always return to OBJECT mode at the end of any edit mode operations.
- Use bpy.data and bpy.context accessors in preference to bpy.ops where possible.
- EEVEE_NEXT engine only.

## Output format
Raw Python. Nothing else. First character must be valid Python syntax.
"""


def _build_user_message(
    step: Step,
    manifest: SceneManifest,
    patterns: str,
    prior_traceback: str | None = None,
    prior_code: str | None = None,
    failed_checks: list[CheckItem] | None = None,
    render_b64: str | None = None,
) -> list[dict]:
    """Construct the message list for one Executor call."""
    messages = [{"role": "system", "content": _SYSTEM_PROMPT}]

    # Build the user turn
    parts = []

    parts.append(f"## Step to implement\n**{step.title}**\n\n{step.intent}")

    parts.append(f"\n## Scene manifest (current state)\n```json\n{manifest.model_dump_json(indent=2)}\n```")

    parts.append(f"\n## Context hints\n" + "\n".join(f"- {h}" for h in step.bpy_context_hints))

    parts.append(f"\n## Success criteria\n")
    for c in step.success_criteria.programmatic:
        parts.append(f"- `{c.expression}`  # {c.description}")
    if step.success_criteria.visual:
        parts.append(f"\nVisual: {step.success_criteria.visual.description}")

    parts.append(f"\n{patterns}")

    if prior_traceback:
        parts.append(f"\n## Previous attempt FAILED with traceback\n```\n{prior_traceback}\n```\nFix all errors above.")

    if failed_checks:
        parts.append("\n## Programmatic checks that FAILED")
        for c in failed_checks:
            parts.append(f"- `{c.expression}` → got `{c.actual_value}` (expected to be truthy)")
        parts.append("Revise your code so all these checks pass.")

    if render_b64 and step.success_criteria.visual:
        parts.append(f"\n## Visual criterion to satisfy\n{step.success_criteria.visual.description}\n[Render image attached above — does it satisfy this? Revise code if not.]")

    messages.append({"role": "user", "content": "\n".join(parts)})
    return messages


# ---------------------------------------------------------------------------
# Visual check via Gemma (multimodal)
# ---------------------------------------------------------------------------

async def _visual_check(
    step: Step,
    render_b64: str,
    manifest: SceneManifest,
) -> tuple[bool, str]:
    """Ask Gemma to evaluate a render image against the visual criterion."""
    if not step.success_criteria.visual:
        return True, "no visual criterion"

    criterion = step.success_criteria.visual.description
    messages = [
        {
            "role": "system",
            "content": (
                "You are a visual QA agent for a 3D scene generator. "
                "Answer only: PASS or FAIL, then one sentence reason."
            ),
        },
        {
            "role": "user",
            "content": [
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/png;base64,{render_b64}"},
                },
                {
                    "type": "text",
                    "text": (
                        f"Visual criterion: {criterion}\n\n"
                        "Does this render satisfy the criterion? Reply: PASS or FAIL, one sentence reason."
                    ),
                },
            ],
        },
    ]

    from app.cerebras_client import complete
    raw = await complete(
        model=EXECUTOR_MODEL,
        messages=messages,
        temperature=0.0,
        max_tokens=100,
    )

    passed = raw.strip().upper().startswith("PASS")
    return passed, raw.strip()


# ---------------------------------------------------------------------------
# Main executor loop
# ---------------------------------------------------------------------------

async def run_step(
    step: Step,
    manifest: SceneManifest,
    harness,  # BlenderHarness — injected to avoid circular import
    on_code_chunk=None,  # async callback(step_id, iter, code_chunk)
    on_check_result=None,
    on_render_update=None,
) -> StepResult:
    """
    Full per-step loop:
      generate → execute → check → render → visual check → repeat if needed
    """
    patterns = get_patterns_for_step(step.intent, step.bpy_context_hints)
    iterations: list[IterationResult] = []

    prior_traceback: str | None = None
    prior_code: str | None = None
    failed_checks: list[CheckItem] | None = None
    render_b64: str | None = None

    for iteration in range(1, step.max_iterations + 1):
        # 1. Generate code (streaming)
        messages = _build_user_message(
            step, manifest, patterns,
            prior_traceback=prior_traceback,
            prior_code=prior_code,
            failed_checks=failed_checks,
            render_b64=render_b64 if failed_checks is None and prior_traceback is None else None,
        )

        code_chunks = []
        async for chunk in stream_complete(
            model=EXECUTOR_MODEL,
            messages=messages,
            temperature=0.2,
            max_tokens=3000,
        ):
            code_chunks.append(chunk)
            if on_code_chunk:
                await on_code_chunk(step.id, iteration, chunk)

        raw_code = "".join(code_chunks)

        # 2. Guard check
        try:
            code = sanitize(raw_code)
        except CodeGuardError as e:
            prior_traceback = f"CodeGuardError: {e}"
            prior_code = raw_code
            continue

        # 3. Execute
        exec_result: ExecuteResult = await harness.execute(code)

        if not exec_result.success:
            prior_traceback = exec_result.traceback
            prior_code = code
            failed_checks = None
            render_b64 = None

            iter_result = IterationResult(
                step_id=step.id,
                iteration=iteration,
                code=code,
                execute_result=exec_result,
            )
            iterations.append(iter_result)
            continue

        # Update manifest from harness
        if exec_result.manifest:
            manifest = exec_result.manifest

        # 4. Programmatic checks
        expressions = [c.expression for c in step.success_criteria.programmatic]
        if expressions:
            check_result: CheckResult = await harness.check(expressions)
        else:
            check_result = CheckResult(all_passed=True, items=[])

        if on_check_result:
            await on_check_result(step.id, iteration, check_result)

        if not check_result.all_passed:
            failed_checks = [c for c in check_result.items if not c.passed]
            prior_traceback = None
            prior_code = code

            iter_result = IterationResult(
                step_id=step.id,
                iteration=iteration,
                code=code,
                execute_result=exec_result,
                check_result=check_result,
            )
            iterations.append(iter_result)
            continue

        # 5. Render (always do a quick render to show progress)
        render_result: RenderResult = await harness.render(
            camera="MainCam",
            res=(512, 288),
        )

        if on_render_update and render_result.image_b64:
            await on_render_update(step.id, iteration, render_result.image_b64)

        # 6. Visual check (only if step has a visual criterion and render succeeded)
        visual_passed = True
        visual_reason = "no visual criterion"

        if step.success_criteria.visual and render_result.success and render_result.image_b64:
            visual_passed, visual_reason = await _visual_check(step, render_result.image_b64, manifest)

            if not visual_passed and iteration < step.max_iterations:
                render_b64 = render_result.image_b64
                failed_checks = None
                prior_traceback = None
                prior_code = code

                iter_result = IterationResult(
                    step_id=step.id,
                    iteration=iteration,
                    code=code,
                    execute_result=exec_result,
                    check_result=check_result,
                    render_result=render_result,
                    visual_passed=False,
                    visual_reason=visual_reason,
                )
                iterations.append(iter_result)
                continue

        # Success
        iter_result = IterationResult(
            step_id=step.id,
            iteration=iteration,
            code=code,
            execute_result=exec_result,
            check_result=check_result,
            render_result=render_result,
            visual_passed=visual_passed,
            visual_reason=visual_reason,
        )
        iterations.append(iter_result)

        return StepResult(
            step_id=step.id,
            status=StepStatus.COMPLETED,
            iterations=iterations,
            final_manifest=manifest,
        )

    # Exceeded max iterations
    return StepResult(
        step_id=step.id,
        status=StepStatus.FAILED,
        iterations=iterations,
        failure_reason=f"Exceeded {step.max_iterations} iterations without converging",
    )
