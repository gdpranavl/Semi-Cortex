# PRD: BlenderMind — Multi-Agent Procedural Scene Generator

**Version:** 0.1 (Hackathon Scope)  
**Stack:** Cerebras Inference (GLM-4.7 + Gemma 4 31B), Blender 4.x (headless), Python, FastAPI, React  
**Constraint:** No external assets — zero image imports, no HDRIs, no .fbx/.obj, no external textures. 100% procedural.

---

## 1. Problem

Creating a complex, animated 3D scene in Blender requires deep domain expertise spread across five or more disciplines simultaneously: geometry, shading, particles, rigging, animation, and rendering. Even a competent Blender user takes hours to produce a polished motion graphics sequence. There is no tool that lets a non-technical user describe a scene in natural language and watch it materialize — autonomously, correctly, and fast.

## 2. Thesis

Cerebras inference speed (~1,000–1,500 tok/s) fundamentally changes what is possible in an agentic code-execution loop. The bottleneck in LLM-driven code generation agents is not intelligence — it is latency per iteration. When iteration latency drops to near-zero, you can run visual feedback loops that self-correct in real time. BlenderMind is the proof case: a hierarchical multi-agent system that takes a natural language prompt and autonomously generates, executes, verifies, and iterates Blender Python scripts until a complete, animated procedural scene is produced — with no human in the loop after the initial prompt.

## 3. Target User (Hackathon Frame)

**Primary demo audience:** Hackathon judges, technical founders, AI/ML builders.  
**Secondary (post-hack):** Motion designers and creative technologists who want to prototype Blender scenes from prompts without scripting expertise.

The demo user types one sentence. The system builds a scene. That is the entire UX contract.

---

## 4. System Architecture

### 4.1 Layer Overview

```
User Prompt
    │
    ▼
┌─────────────────────────────────────────────────────┐
│  LAYER 1 — Orchestrator                             │
│  Model: GLM-4.7 on Cerebras (~1,000 tok/s)         │
│  Role: Scene decomposition + step sequencing        │
│  Context window: Full scene manifest + full history │
└────────────────────┬────────────────────────────────┘
                     │ Ordered Step List
                     ▼
┌─────────────────────────────────────────────────────┐
│  LAYER 2 — Executor                                 │
│  Model: Gemma 4 31B on Cerebras (~1,500 tok/s)     │
│  Role: Per-step code generation + visual validation │
│  Context window: Current step + last N renders      │
└────────────────────┬────────────────────────────────┘
                     │ bpy code chunks
                     ▼
┌─────────────────────────────────────────────────────┐
│  BLENDER HARNESS                                    │
│  Headless bpy runner + EEVEE renderer               │
│  Programmatic checkers + manifest serializer        │
│  Error capture + traceback passback                 │
└─────────────────────────────────────────────────────┘
```

Two model layers. Not three. The "granular planner" middle layer from the original concept is collapsed into the Orchestrator's step schema — GLM-4.7 produces steps with enough granularity for Gemma to act on directly. Every extra layer is a handoff point where scene state gets lost.

---

### 4.2 The Step Schema

The Orchestrator outputs an ordered list of steps. Each step is a structured object:

```json
{
  "id": "step_003",
  "title": "Add particle system to emitter sphere",
  "intent": "Emit 5000 particles in a spherical burst pattern from object 'ParticleEmitter'. Particles should be small icospheres, scale 0.02.",
  "dependencies": ["step_001", "step_002"],
  "success_criteria": {
    "programmatic": [
      "bpy.data.objects['ParticleEmitter'].particle_systems is not None",
      "len(bpy.data.objects['ParticleEmitter'].particle_systems) >= 1",
      "bpy.data.objects['ParticleEmitter'].particle_systems[0].settings.count == 5000"
    ],
    "visual": "Viewport render shows dense particle burst emanating from center sphere. Particles visible as small dots. No clipping into ground plane."
  },
  "max_iterations": 5,
  "bpy_context_hints": ["OBJECT mode required before adding particle system", "Use bpy.ops.object.particle_system_add()"]
}
```

`programmatic` checks are Python expressions evaluated directly against the running bpy state — cheap, deterministic, fast. `visual` is a natural language description passed to Gemma 4 (multimodal) only when programmatic checks pass but something looks wrong, or when the step is inherently aesthetic. The system defaults to programmatic. Visual is the exception.

---

### 4.3 Scene State Manifest

A single JSON object that represents the full scene state. Written after every successful step. Read by both Orchestrator and Executor at the start of each call.

```json
{
  "blender_version": "4.2.0",
  "frame_range": [1, 120],
  "fps": 24,
  "objects": {
    "ParticleEmitter": {
      "type": "MESH",
      "primitive": "UV_SPHERE",
      "location": [0, 0, 0],
      "scale": [1, 1, 1],
      "material": "MatParticleBase",
      "particle_systems": ["PSys_Burst"],
      "collections": ["FX_Layer"]
    }
  },
  "materials": {
    "MatParticleBase": {
      "type": "emission",
      "nodes": ["Emission", "Material Output"],
      "emission_strength": 5.0,
      "color": [0.2, 0.8, 1.0, 1.0]
    }
  },
  "cameras": {
    "MainCam": {
      "location": [0, -10, 3],
      "rotation_euler": [1.4, 0, 0],
      "focal_length": 35,
      "animated": true,
      "keyframes": [1, 60, 120]
    }
  },
  "completed_steps": ["step_001", "step_002", "step_003"],
  "last_render_path": "/tmp/blender_renders/step_003_final.png"
}
```

The Executor writes this after every successful step. The Orchestrator reads it before generating the next step or deciding to replan. This is the ground truth of the scene — no agent should infer scene state from conversation history, only from this manifest.

---

### 4.4 Blender Harness

The harness is a Python service wrapping Blender's headless mode. It exposes three primitives:

**`execute(code: str) → ExecuteResult`**
- Runs `code` in the bpy context
- Catches all exceptions, returns full traceback
- After execution, re-serializes and returns updated manifest
- Hard timeout: 10 seconds per chunk

**`check(expressions: list[str]) → CheckResult`**
- Evaluates each programmatic success criterion
- Returns per-expression pass/fail + the actual value for each
- Runs in the bpy eval context so it has access to full scene state

**`render(camera: str, crop: tuple | None, res: tuple) → RenderResult`**
- Fires EEVEE single-frame render from named camera
- Optional crop region `(x, y, w, h)` in pixel coordinates
- Returns image as base64 PNG
- Target: < 2 seconds at 512×288 (loop render), < 10 seconds at 1920×1080 (beauty pass)
- EEVEE only inside the loop. Cycles only for final output after scene lock.

**Error recovery contract:** If `execute()` returns a traceback, Gemma receives: (original intent, original code, full traceback, current manifest). It regenerates. Max 5 iterations per step before the step is flagged as failed and escalated to the Orchestrator for replanning.

---

### 4.5 Orchestrator (GLM-4.7) — Prompt Design

System prompt gives GLM:
- The Blender 4.x bpy API surface it's allowed to use (curated subset — not the whole API)
- The step schema spec
- The manifest schema
- The three supported archetypes and their known-good patterns
- Hard rules: no external asset imports, no `bpy.ops` calls that require UI context, EEVEE-safe nodes only in the loop

On first call: receives user prompt → outputs ordered step list as JSON.  
On replan call: receives failed step + updated manifest + error summary → outputs revised remaining steps.

GLM-4.7 never generates bpy code directly. It only generates step schemas. Code generation is exclusively Gemma's domain.

---

### 4.6 Executor (Gemma 4 31B) — Prompt Design

Gemma receives per-step context window:
- The step schema (intent, success criteria, dependencies, hints)
- Current manifest
- Last render image (multimodal input) if a prior iteration ran
- Prior iteration's traceback if one exists
- Curated bpy pattern library for the relevant object types (injected from a lookup)

Gemma outputs: a single self-contained bpy code chunk. No markdown fencing in the output — force raw Python via system prompt. No `import bpy` — harness already has context. No blocking ops. No `bpy.ops` that require UI (whitelist enforced by a regex guard before execution).

Iteration loop per step:
```
generate code
  → execute
    → if traceback: regenerate with traceback (max 5x)
    → if no traceback: run programmatic checks
      → if all pass: render → visual check (if step has visual criterion)
        → if visual pass or no visual criterion: write manifest, advance
        → if visual fail and iterations < max: regenerate with render + visual criterion
      → if programmatic fail: regenerate with failed check values
```

---

## 5. Supported Scene Archetypes (Hackathon Scope)

Three archetypes only. The system is general; these three are the demo-safe, battle-tested paths.

### Archetype A — Particle Swarm Formation
Particles emit from a central object, disperse, then converge into a geometric shape (cube, sphere, DNA helix, text). Relies on particle systems + force fields + animated strength values. Visual: abstract, energetic, sci-fi. Best for "particles forming the YouLeft logo."

### Archetype B — Procedural Geometric Kaleidoscope
Array of geometric primitives (icospheres, tori, cylinders) arranged via drivers + array modifiers. Animated rotation and scale via keyframes driven by sine curves. Voronoi/Noise textures for material variation. No physics. Deterministic, fast to build. Best for "looping abstract motion graphics."

### Archetype C — Abstract Data Sculpture
Geometric objects whose scale/position is data-driven (driven by curves or noise fields). Camera animates around the sculpture. Emission materials, bloom in EEVEE compositor. Best for "a structure that grows and morphs."

These three cover the full range of Blender subsystems: particles, modifiers, drivers, physics-free animation, shaders, compositing. Any prompt is routed to the nearest archetype before step generation. The Orchestrator is told which archetype the prompt maps to.

---

## 6. Demo UI

The UI is half the product. It is the thing judges photograph. It must show the work.

### Layout (three-panel, dark background)

```
┌──────────────────┬──────────────────┬──────────────────┐
│                  │                  │                  │
│   AGENT LOG      │   LIVE RENDER    │   SCENE STATE    │
│                  │                  │                  │
│  Step 1 ✓        │  [render frame]  │  Objects: 4      │
│  Step 2 ✓        │                  │  Materials: 2    │
│  Step 3 ▶ iter 2 │                  │  Particles: 5000 │
│  Step 4 ○        │                  │  Frames: 1-120   │
│  Step 5 ○        │  Iteration 2/5   │                  │
│                  │  ✓ Prog checks   │  [manifest JSON  │
│  [code stream]   │  ○ Visual check  │   live view]     │
│                  │                  │                  │
└──────────────────┴──────────────────┴──────────────────┘
│  [prompt input]                      [Generate Scene]  │
└────────────────────────────────────────────────────────┘
```

- **Left panel:** Scrolling log of steps, their status, and streaming bpy code from Gemma (syntax-highlighted, live).
- **Center panel:** The latest EEVEE render, updating after each successful step. Shows current iteration count and which checks passed.
- **Right panel:** Live manifest view — key metrics (object count, material count, particle count, frame range) at the top, collapsible raw JSON below.
- **Bottom bar:** Prompt input + Generate button. Single field. After generation starts, the button becomes a stop.

On completion: center panel expands to full width and plays the final beauty render as a looping video.

### Visual design direction
Dark terminal aesthetic. Monospace for code stream and manifest. Proportional for step labels. Accent color is Cerebras blue or a cold cyan — pick one, use it only for active/success states. No gradients in the chrome. The render image is the color in the room.

---

## 7. bpy Pattern Library

A curated lookup of known-good bpy patterns injected into Gemma's context based on what the current step involves. Prevents hallucinated API calls. Organized by subsystem:

- **Mesh primitives:** `bpy.ops.mesh.primitive_*_add()` with known parameter signatures
- **Materials (nodes):** Principled BSDF setup, Emission node setup, Voronoi → Displacement chain, Noise → Color Ramp → Base Color chain
- **Particles:** System add, settings access, force field add, effector weights
- **Animation:** `obj.keyframe_insert()`, driver expressions, `fcurve.extrapolation`
- **Modifiers:** Array, Subdivision Surface, Displace, Geometry Nodes (minimal)
- **Cameras:** Add, set active, keyframe location/rotation
- **EEVEE compositor:** Bloom, Glare node setup via `bpy.context.scene.node_tree`
- **Collections:** Create, link object, set visibility
- **Render settings:** EEVEE engine, resolution, frame range, output path

Every pattern is validated against Blender 4.2. Version pinned. No `bpy.ops` that require UI context included.

---

## 8. Failure Modes and Mitigations

| Failure | Mitigation |
|---|---|
| Gemma loops on a step, never converges | Hard cap at 5 iterations per step. On cap hit, step is marked FAILED, Orchestrator is called to replan around it. |
| GLM generates non-JSON or malformed step schema | Pydantic validation layer on Orchestrator output. On parse failure, retry once with error description appended. |
| `bpy.ops` requiring UI context | Regex guard on all generated code before execution. Blocked ops raise a structured error, not a Python exception. |
| EEVEE render exceeds time budget | 8-second hard timeout on render call. On timeout, skip visual check and advance on programmatic checks only. |
| Manifest desync (Gemma references object that doesn't exist) | All object/material references in generated code are validated against current manifest before execution. Unknown references are flagged and Gemma is told to use only manifest-listed names. |
| Demo environment Blender not available | Docker image with Blender 4.2 + bpy as module, headless, pre-baked. Test this setup before the hackathon day. |
| Live demo hangs on stage | Pre-recorded fallback video of a clean run on all three archetypes. Play it as if it's live if needed. Never demo cold. |

---

## 9. Data Flow — Single Request Lifecycle

```
1. User types prompt → POST /generate
2. API server → Orchestrator (GLM-4.7)
   Input: prompt + archetype routing + bpy API surface + manifest schema
   Output: ordered step list (JSON)

3. For each step in step list:
   a. API server → Executor (Gemma 4 31B)
      Input: step schema + current manifest + bpy patterns for this step type
      Output: bpy code chunk

   b. Harness.execute(code)
      → On traceback: back to 3a with traceback (max 5x)
      → On success: Harness.check(programmatic_criteria)
        → On fail: back to 3a with failed check values (max 5x)
        → On pass: Harness.render(camera, crop, res)
          → If step has visual criterion: Gemma 4 multimodal evaluation
            → On fail: back to 3a with render image + visual criterion
            → On pass: write manifest, emit step_complete event
          → If no visual criterion: write manifest, emit step_complete event

   c. UI receives step_complete SSE → updates render panel, manifest panel, step log

4. All steps complete → Harness.render(camera=None, res=(1920,1080), engine=CYCLES)
   Final beauty render. Streamed to UI as video playback.

5. Session archived: manifest, all renders, all generated code, step log.
```

---

## 10. API Surface

### `POST /generate`
```json
{ "prompt": "A particle swarm that forms into a rotating cube, cold blue palette, 5 seconds" }
```
Returns: `{ "session_id": "...", "steps": [...], "archetype": "A" }`  
Then: SSE stream on `GET /session/{id}/stream`

### `GET /session/{id}/stream` (SSE)
Events:
- `step_start` — `{ step_id, title }`
- `code_chunk` — `{ step_id, iteration, code }` (streamed token by token from Gemma)
- `check_result` — `{ step_id, iteration, programmatic: [{expr, pass, value}], visual: {pass, reason} | null }`
- `render_update` — `{ step_id, iteration, image_b64 }`
- `step_complete` — `{ step_id, manifest_snapshot }`
- `step_failed` — `{ step_id, reason }` (triggers Orchestrator replan)
- `scene_complete` — `{ session_id, final_render_url, total_time_seconds }`
- `error` — `{ message }`

### `GET /session/{id}/export`
Returns: `.blend` file of the completed scene.

---

## 11. Tech Stack

| Component | Choice | Reason |
|---|---|---|
| Orchestrator model | GLM-4.7 / Cerebras | ~1,000 tok/s, strong tool use and multi-turn |
| Executor model | Gemma 4 31B / Cerebras | ~1,500 tok/s, multimodal for visual checks |
| Blender runtime | 4.2 headless, bpy as module | Stable API, EEVEE fast enough for loop renders |
| Harness language | Python | Native bpy, no subprocess overhead |
| Backend | FastAPI + asyncio | SSE support, async harness calls |
| Frontend | React + Tailwind | Fast to build, SSE native |
| Schema validation | Pydantic | Orchestrator output validation |
| Containerization | Docker | Reproducible Blender environment |
| Inference API | Cerebras Inference Cloud | OpenAI-compatible endpoint, free tier for hackathons |

---

## 12. Out of Scope (Hackathon)

- External asset import of any kind
- Multi-scene or scene-switching
- Audio sync
- User-editable steps mid-generation
- Cycles rendering inside the loop
- Persistent session storage (in-memory only)
- Authentication
- More than 3 archetypes
- Natural language scene editing after generation ("make it warmer")
- Blender Geometry Nodes (too unpredictable for LLM code gen in this timeframe)

---

## 13. Build Order

This is the order that minimizes blocked time and maximizes testable surface at each checkpoint.

**Phase 0 — Contracts (before any feature code)**
Lock step schema, manifest schema, harness API signatures. Write Pydantic models. Pick Blender version and install. Takes 1–2 hours. Everything else depends on this.

**Phase 1 — Harness**
Implement `execute`, `check`, `render` with hardcoded bpy scripts for Archetype B (simplest, no particles). Validate the full loop with no LLM. Target: push a canned snippet through, get a render back, pass a programmatic check. The LLM is mocked.

**Phase 2 — Executor Loop**
Wire Gemma 4 into the harness. Single step, Archetype B, with real Gemma code gen and the check/render/visual loop. Target: Gemma can build one step of a kaleidoscope autonomously and converge.

**Phase 3 — Orchestrator**
Wire GLM-4.7 to generate a full step list for an Archetype B prompt. Run all steps sequentially through Phase 2's executor. Target: full end-to-end Archetype B from prompt.

**Phase 4 — Archetypes A and C**
Extend the bpy pattern library and Orchestrator system prompt for particles (A) and data sculptures (C). Run end-to-end for one representative prompt from each.

**Phase 5 — UI**
Build the three-panel UI. Wire SSE stream. Make it look like it belongs on stage. Add the final beauty render playback.

**Phase 6 — Hardening**
Run 10+ prompts. Fix the failure modes that show up. Tune the bpy pattern library. Curate the 3 demo prompts that are guaranteed to work. Record backup videos of all three.

---

## 14. Success Criteria

**Technical:** System takes a natural language prompt → generates a complete animated Blender scene → produces a playable render, fully autonomously, with no human intervention after the prompt, in under 5 minutes wall clock time for a 120-frame scene.

**Demo:** A non-technical judge types a sentence and watches a 3D scene build itself on screen in real time. They can see the code being written, the renders updating, and the checks passing. The final render plays back as a loop. They say "wait, it made that from scratch?" That is the bar.

**Distribution (post-hack):** The timelapse of the scene assembling is the artifact. Ship that as the hero post — no caption, just the video, then explain in the thread. Tag Cerebras on the Gemma 4 multimodal angle specifically. They're actively looking for showcase apps on their newest model.