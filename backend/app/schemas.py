"""
Core Pydantic contracts for BlenderMind.
All inter-layer communication goes through these types.
"""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class Archetype(str, Enum):
    A = "A"  # Particle swarm formation
    B = "B"  # Procedural geometric kaleidoscope
    C = "C"  # Abstract data sculpture


class StepStatus(str, Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"


# ---------------------------------------------------------------------------
# Step schema (Orchestrator output)
# ---------------------------------------------------------------------------

class ProgrammaticCriterion(BaseModel):
    expression: str
    description: str = ""


class VisualCriterion(BaseModel):
    description: str


class SuccessCriteria(BaseModel):
    programmatic: list[ProgrammaticCriterion] = Field(default_factory=list)
    visual: VisualCriterion | None = None


class Step(BaseModel):
    id: str
    title: str
    intent: str
    dependencies: list[str] = Field(default_factory=list)
    success_criteria: SuccessCriteria
    max_iterations: int = 5
    bpy_context_hints: list[str] = Field(default_factory=list)


class StepList(BaseModel):
    steps: list[Step]
    archetype: Archetype
    scene_summary: str = ""


# ---------------------------------------------------------------------------
# Scene state manifest
# ---------------------------------------------------------------------------

class ObjectEntry(BaseModel):
    type: str
    primitive: str | None = None
    location: list[float] = Field(default_factory=lambda: [0.0, 0.0, 0.0])
    scale: list[float] = Field(default_factory=lambda: [1.0, 1.0, 1.0])
    rotation_euler: list[float] = Field(default_factory=lambda: [0.0, 0.0, 0.0])
    material: str | None = None
    particle_systems: list[str] = Field(default_factory=list)
    modifiers: list[str] = Field(default_factory=list)
    collections: list[str] = Field(default_factory=list)
    drivers: list[str] = Field(default_factory=list)
    keyframes: list[int] = Field(default_factory=list)


class MaterialEntry(BaseModel):
    type: str
    nodes: list[str] = Field(default_factory=list)
    emission_strength: float | None = None
    color: list[float] | None = None


class CameraEntry(BaseModel):
    location: list[float] = Field(default_factory=lambda: [0.0, -10.0, 3.0])
    rotation_euler: list[float] = Field(default_factory=lambda: [1.4, 0.0, 0.0])
    focal_length: float = 35.0
    animated: bool = False
    keyframes: list[int] = Field(default_factory=list)


class SceneManifest(BaseModel):
    blender_version: str = "4.2.0"
    frame_range: list[int] = Field(default_factory=lambda: [1, 120])
    fps: int = 24
    objects: dict[str, ObjectEntry] = Field(default_factory=dict)
    materials: dict[str, MaterialEntry] = Field(default_factory=dict)
    cameras: dict[str, CameraEntry] = Field(default_factory=dict)
    collections: list[str] = Field(default_factory=list)
    completed_steps: list[str] = Field(default_factory=list)
    last_render_path: str | None = None

    @property
    def object_count(self) -> int:
        return len(self.objects)

    @property
    def material_count(self) -> int:
        return len(self.materials)

    @property
    def particle_count(self) -> int:
        total = 0
        for obj in self.objects.values():
            total += len(obj.particle_systems)
        return total


# ---------------------------------------------------------------------------
# Harness result types
# ---------------------------------------------------------------------------

class ExecuteResult(BaseModel):
    success: bool
    traceback: str | None = None
    manifest: SceneManifest | None = None
    duration_ms: float = 0.0


class CheckItem(BaseModel):
    expression: str
    passed: bool
    actual_value: Any = None
    error: str | None = None


class CheckResult(BaseModel):
    all_passed: bool
    items: list[CheckItem]


class RenderResult(BaseModel):
    success: bool
    image_b64: str | None = None
    render_path: str | None = None
    duration_ms: float = 0.0
    timed_out: bool = False


# ---------------------------------------------------------------------------
# Executor iteration result
# ---------------------------------------------------------------------------

class IterationResult(BaseModel):
    step_id: str
    iteration: int
    code: str
    execute_result: ExecuteResult
    check_result: CheckResult | None = None
    render_result: RenderResult | None = None
    visual_passed: bool | None = None
    visual_reason: str | None = None


class StepResult(BaseModel):
    step_id: str
    status: StepStatus
    iterations: list[IterationResult] = Field(default_factory=list)
    final_manifest: SceneManifest | None = None
    failure_reason: str | None = None


# ---------------------------------------------------------------------------
# API request / response types
# ---------------------------------------------------------------------------

class GenerateRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=2000)


class GenerateResponse(BaseModel):
    session_id: str
    steps: list[Step]
    archetype: Archetype


# ---------------------------------------------------------------------------
# SSE event payloads
# ---------------------------------------------------------------------------

class SSEEventType(str, Enum):
    STEP_START = "step_start"
    CODE_CHUNK = "code_chunk"
    CHECK_RESULT = "check_result"
    RENDER_UPDATE = "render_update"
    STEP_COMPLETE = "step_complete"
    STEP_FAILED = "step_failed"
    SCENE_COMPLETE = "scene_complete"
    ERROR = "error"


class StepStartEvent(BaseModel):
    step_id: str
    title: str


class CodeChunkEvent(BaseModel):
    step_id: str
    iteration: int
    code: str  # may be partial token during streaming


class CheckResultEvent(BaseModel):
    step_id: str
    iteration: int
    programmatic: list[CheckItem]
    visual: dict[str, Any] | None = None


class RenderUpdateEvent(BaseModel):
    step_id: str
    iteration: int
    image_b64: str


class StepCompleteEvent(BaseModel):
    step_id: str
    manifest_snapshot: SceneManifest


class StepFailedEvent(BaseModel):
    step_id: str
    reason: str


class SceneCompleteEvent(BaseModel):
    session_id: str
    final_render_url: str
    total_time_seconds: float


class ErrorEvent(BaseModel):
    message: str


# ---------------------------------------------------------------------------
# Session
# ---------------------------------------------------------------------------

class SessionStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class Session(BaseModel):
    session_id: str
    prompt: str
    archetype: Archetype
    steps: list[Step] = Field(default_factory=list)
    step_results: dict[str, StepResult] = Field(default_factory=dict)
    manifest: SceneManifest = Field(default_factory=SceneManifest)
    status: SessionStatus = SessionStatus.PENDING
    final_render_path: str | None = None
    total_time_seconds: float | None = None
