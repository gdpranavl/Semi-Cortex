"""
In-memory session store. Single-process only — fine for hackathon scope.
"""

import uuid
from asyncio import Queue

from app.schemas import Session, Archetype, SceneManifest, SessionStatus, Step


_sessions: dict[str, Session] = {}
_event_queues: dict[str, Queue] = {}


def create_session(prompt: str, archetype: Archetype, steps: list[Step]) -> Session:
    session_id = str(uuid.uuid4())[:8]
    session = Session(
        session_id=session_id,
        prompt=prompt,
        archetype=archetype,
        steps=steps,
        manifest=SceneManifest(),
    )
    _sessions[session_id] = session
    _event_queues[session_id] = Queue()
    return session


def get_session(session_id: str) -> Session | None:
    return _sessions.get(session_id)


def get_queue(session_id: str) -> Queue | None:
    return _event_queues.get(session_id)


def update_manifest(session_id: str, manifest: SceneManifest) -> None:
    session = _sessions[session_id]
    session.manifest = manifest


def set_status(session_id: str, status: SessionStatus) -> None:
    _sessions[session_id].status = status


async def push_event(session_id: str, event_type: str, payload: dict) -> None:
    q = _event_queues.get(session_id)
    if q:
        await q.put({"type": event_type, "data": payload})


async def push_done(session_id: str) -> None:
    q = _event_queues.get(session_id)
    if q:
        await q.put(None)  # sentinel
