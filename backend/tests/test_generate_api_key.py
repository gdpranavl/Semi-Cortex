from pathlib import Path
import sys

from fastapi.testclient import TestClient


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main  # noqa: E402


def test_generate_passes_browser_api_key_to_pipeline(monkeypatch):
    main.blender_launcher.ensure_running = lambda *args, **kwargs: True
    main.bl.is_up = lambda: True

    captured = {}

    class DummyThread:
        def __init__(self, target=None, args=(), daemon=None):
            captured["target"] = target
            captured["args"] = args
            captured["daemon"] = daemon

        def start(self):
            captured["started"] = True

    monkeypatch.setattr(main.threading, "Thread", DummyThread)

    with TestClient(main.app) as client:
        response = client.post(
            "/generate",
            json={"prompt": "glowing sphere", "api_key": "sk-browser-test"},
        )

    assert response.status_code == 200
    assert "session_id" in response.json()
    assert captured["started"] is True
    assert captured["args"][1] == "glowing sphere"
    assert captured["args"][2] == "sk-browser-test"
