import sys
import types

from app.tools import screen_tools
from app.tools.registry import registry


class _Image:
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


def test_read_screen_uses_and_deletes_temporary_capture_by_default(monkeypatch, tmp_path):
    captured = {}

    def capture_screen(region=None, save_path=""):
        captured["path"] = save_path
        with open(save_path, "wb") as file:
            file.write(b"temporary image")
        return {"ok": True, "path": save_path, "active_window": {"title": "Editor"}}

    monkeypatch.setattr(screen_tools, "capture_screen", capture_screen)
    monkeypatch.setitem(sys.modules, "pytesseract", types.SimpleNamespace(
        image_to_string=lambda _image, lang: "visible text",
    ))
    monkeypatch.setitem(sys.modules, "PIL", types.SimpleNamespace(
        Image=types.SimpleNamespace(open=lambda _path: _Image()),
    ))
    result = screen_tools.read_screen()
    assert result["text"] == "visible text"
    assert "path" not in result
    assert not __import__("os").path.exists(captured["path"])


def test_registered_persistent_capture_requires_confirmation_and_observation_scope():
    spec = registry.get("capture_screen")
    assert spec.risk == "normal"
    assert spec.permissions == ("desktop.observe",)
