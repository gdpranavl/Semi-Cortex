"""
Safety guards applied to all generated bpy code before execution.

bpy.ops calls that require a UI context (interactive viewport, active window)
will crash headless Blender. We block known offenders and whitelist safe ops.
"""

import re

# ops that require a UI context / active area — always block
_BLOCKED_OPS = {
    "bpy.ops.screen.",
    "bpy.ops.wm.window",
    "bpy.ops.wm.open_mainfile",
    "bpy.ops.wm.save_as_mainfile",
    "bpy.ops.wm.quit_blender",
    "bpy.ops.wm.url_open",
    "bpy.ops.anim.change_frame",
    "bpy.ops.view3d.",
    "bpy.ops.node.editor",
    "bpy.ops.render.render",   # use harness.render() instead
    "bpy.ops.render.view_show",
    "import subprocess",
    "import os",               # no shell escapes
    "__import__",
    "eval(",                   # no dynamic eval in generated code
    "exec(",
}

# ops that are safe in headless (explicitly allowed)
_SAFE_OPS_PREFIXES = {
    "bpy.ops.mesh.",
    "bpy.ops.object.",
    "bpy.ops.curve.",
    "bpy.ops.surface.",
    "bpy.ops.metaball.",
    "bpy.ops.armature.",
    "bpy.ops.particle.",
    "bpy.ops.material.",
    "bpy.ops.collection.",
    "bpy.ops.scene.",
    "bpy.ops.outliner.",
}


class CodeGuardError(ValueError):
    pass


def check_code(code: str) -> None:
    """Raise CodeGuardError if code contains blocked patterns."""
    for blocked in _BLOCKED_OPS:
        if blocked in code:
            raise CodeGuardError(
                f"Blocked pattern in generated code: '{blocked}'. "
                "This operation requires a UI context and cannot run headless."
            )

    # Check for bpy.ops calls not on the safe list
    ops_calls = re.findall(r"bpy\.ops\.(\w+)\.", code)
    for ns in ops_calls:
        full_prefix = f"bpy.ops.{ns}."
        if not any(full_prefix.startswith(safe) for safe in _SAFE_OPS_PREFIXES):
            raise CodeGuardError(
                f"bpy.ops.{ns}.* is not on the headless-safe allowlist. "
                "Use bpy.data / bpy.context accessors instead."
            )


def strip_markdown_fences(code: str) -> str:
    """Remove ```python / ``` wrapping that models sometimes emit."""
    code = re.sub(r"^```(?:python)?\s*\n", "", code, flags=re.MULTILINE)
    code = re.sub(r"\n?```\s*$", "", code, flags=re.MULTILINE)
    return code.strip()


def strip_import_bpy(code: str) -> str:
    """Remove 'import bpy' — harness context already has it."""
    return re.sub(r"^\s*import bpy\s*\n?", "", code, flags=re.MULTILINE)


def sanitize(code: str) -> str:
    """Full pipeline: strip fences → strip import bpy → guard check."""
    code = strip_markdown_fences(code)
    code = strip_import_bpy(code)
    check_code(code)
    return code
