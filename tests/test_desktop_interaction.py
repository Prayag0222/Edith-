import time
import io
import os
import subprocess
import sys
import types
import pytest

from app.tools import desktop_interaction, windows_uia
from app.tools.base import ToolRegistry, ToolSpec
from app.tools.orchestrator import ToolOrchestrator
from app.tools.permissions import PermissionManager
from app.tools.registry import registry as app_registry


def test_desktop_tool_scopes_are_separate_and_use_central_authorization():
    registry = ToolRegistry()
    calls = []
    registry.register(ToolSpec(
        "observe", "Observe", {"type": "object"},
        lambda: calls.append("observe") or {"ok": True}, domain="desktop",
        risk="read_only", permissions=("desktop.observe",),
    ))
    registry.register(ToolSpec(
        "interact", "Interact", {"type": "object"},
        lambda: calls.append("interact") or {"ok": True}, domain="desktop",
        risk="normal", permissions=("desktop.interact",),
    ))
    observe_only = ToolOrchestrator(
        registry, permission_manager=PermissionManager(granted_permissions={"desktop.observe"})
    )
    assert [item["function"]["name"] for item in observe_only.authorized_schemas()] == ["observe"]
    assert observe_only.execute("interact")["error_code"] == "permission_missing"
    assert calls == []
    both = ToolOrchestrator(
        registry, permission_manager=PermissionManager(
            granted_permissions={"desktop.observe", "desktop.interact"}
        )
    )
    assert both.execute("interact")["status"] == "confirmation_required"
    assert calls == []


def test_uia_adapter_requires_exact_bounded_locator_and_never_returns_value(monkeypatch):
    captured = {}

    def fake_invoke(request, cancellation_event=None):
        captured.update(request)
        return {"action": request["action"], "target": {"name": "Input"}, "verified": True}

    monkeypatch.setattr(windows_uia, "_invoke", fake_invoke)
    invalid = windows_uia.act_on_control("Editor", {"control_type": "Edit"}, "set_value", "secret")
    assert invalid["ok"] is False
    result = windows_uia.act_on_control(
        "Editor", {"automation_id": "field-1"}, "set_value", "secret"
    )
    assert captured["locator"]["automation_id"] == "field-1"
    assert captured["owner_process_id"] == os.getpid()
    assert "value" not in result["target"]
    assert result["verified"] is True


def test_window_actions_allow_only_bounded_operations(monkeypatch):
    captured = {}
    monkeypatch.setattr(windows_uia, "_invoke", lambda request, cancellation_event=None:
                       captured.update(request) or {"submitted": True, "verified": False})
    assert windows_uia.act_on_window("Editor", "close")["ok"] is True
    assert captured["operation"] == "window_action"
    assert windows_uia.act_on_window("Editor", "launch")["ok"] is False


def test_uia_control_actions_support_toggle_and_target_process(monkeypatch):
    captured = {}

    def fake_invoke(request, cancellation_event=None):
        captured.update(request)
        return {"action": "toggle", "target": {"name": "Enabled"},
                "verified": True}

    monkeypatch.setattr(windows_uia, "_invoke", fake_invoke)
    result = windows_uia.act_on_control(
        "Settings", {"automation_id": "enabled", "control_type": "CheckBox"},
        "toggle", target_process_id=4242,
    )
    assert result["ok"] is True
    assert captured["target_process_id"] == 4242
    assert captured["action"] == "toggle"


def test_uia_read_control_value_is_bounded_and_observed(monkeypatch):
    captured = {}

    def fake_invoke(request, cancellation_event=None):
        captured.update(request)
        return {"control": {"name": "Address", "value": "vesper.local"},
                "verified": True}

    monkeypatch.setattr(windows_uia, "_invoke", fake_invoke)
    result = windows_uia.read_control_value(
        "Browser", {"automation_id": "address", "control_type": "Edit"},
        target_process_id=5150,
    )
    assert result["ok"] is True
    assert result["control"]["value"] == "vesper.local"
    assert captured["operation"] == "read_value"
    assert captured["target_process_id"] == 5150


def test_uia_subprocess_receives_json_separately_and_parses_bounded_output(monkeypatch):
    class Input:
        def __init__(self):
            self.data = ""

        def write(self, value):
            self.data += value

        def close(self):
            pass

    class Process:
        returncode = 0

        def __init__(self):
            self.stdin = Input()
            self.stdout = io.BytesIO(b'{"ok":true}')
            self.stderr = io.BytesIO(b"")

        def poll(self):
            return 0

        def wait(self, timeout=None):
            return 0

        def kill(self):
            pass

    process = Process()
    commands = []
    monkeypatch.setattr(windows_uia, "_is_windows", lambda: True)
    monkeypatch.setattr(windows_uia.subprocess, "Popen",
                        lambda args, **kwargs: commands.append((args, kwargs)) or process)
    request = {"operation": "inspect", "window_title": "Editor"}
    assert windows_uia._invoke(request) == {"ok": True}
    assert "Editor" not in " ".join(commands[0][0])
    assert '"window_title": "Editor"' in process.stdin.data


def test_uia_text_mode_pipe_output_is_encoded_before_bounded_drain(monkeypatch):
    class Input:
        def write(self, _value):
            pass

        def close(self):
            pass

    class Process:
        returncode = 0
        stdin = Input()
        stdout = io.StringIO('{"ok":true}')
        stderr = io.StringIO("")

        def poll(self):
            return 0

        def wait(self, timeout=None):
            return 0

        def kill(self):
            pass

    monkeypatch.setattr(windows_uia, "_is_windows", lambda: True)
    monkeypatch.setattr(windows_uia.subprocess, "Popen", lambda *_args, **_kwargs: Process())
    assert windows_uia._invoke({"operation": "windows"}) == {"ok": True}


@pytest.mark.skipif(os.name != "nt", reason="PowerShell parser is Windows-specific")
def test_windows_uia_powershell_script_parses_without_touching_desktop():
    parser = (
        "$source=[Console]::In.ReadToEnd(); $tokens=$null; $errors=$null; "
        "[System.Management.Automation.Language.Parser]::ParseInput($source,[ref]$tokens,[ref]$errors) | Out-Null; "
        "if ($errors.Count) { $errors | ForEach-Object { [Console]::Error.WriteLine($_.Message) }; exit 1 }"
    )
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", parser],
        input=windows_uia._SCRIPT, text=True, capture_output=True, timeout=10, check=False,
    )
    assert result.returncode == 0, result.stderr


def test_visual_pointer_revalidates_exact_target_and_rejects_ambiguity(monkeypatch):
    target_id = "target"
    desktop_interaction._TARGETS[target_id] = {
        "created": time.monotonic(), "text": "Save", "bounds": {
            "left": 10, "top": 20, "width": 30, "height": 12,
        },
    }
    fresh = [{"text": "Save", "confidence": 95, "bounds": {
        "left": 11, "top": 21, "width": 31, "height": 13,
    }}]
    moves, clicks = [], []
    monkeypatch.setattr(desktop_interaction, "_capture_targets", lambda: fresh)
    monkeypatch.setattr(desktop_interaction, "_move", lambda x, y: moves.append((x, y)))
    monkeypatch.setattr(desktop_interaction, "_mouse", lambda flag: clicks.append(flag))
    monkeypatch.setattr(desktop_interaction, "_is_windows", lambda: True)

    # Avoid platform-bound OS calls after fresh target validation.
    result = desktop_interaction.pointer_action("click", target_id)
    assert result["ok"] is True
    assert moves == [(26, 27)]
    assert clicks == [0x0002, 0x0004]

    monkeypatch.setattr(desktop_interaction, "_capture_targets", lambda: fresh * 2)
    ambiguous = desktop_interaction.pointer_action("click", target_id)
    assert ambiguous["ok"] is False
    assert "ambiguous" in ambiguous["error"]


def test_visual_target_output_is_bounded_and_uses_opaque_ids(monkeypatch):
    monkeypatch.setattr(desktop_interaction, "_capture_targets", lambda: [
        {"text": "Continue", "confidence": 88.0,
         "bounds": {"left": 2, "top": 4, "width": 40, "height": 10}},
        {"text": "Cancel", "confidence": 92.0,
         "bounds": {"left": 60, "top": 4, "width": 30, "height": 10}},
    ])
    result = desktop_interaction.find_visual_text("Continue")
    assert result["count"] == 1
    assert result["matches"][0]["target_id"]
    assert result["matches"][0]["text"] == "Continue"


def test_tesseract_ocr_groups_words_into_bounded_visual_lines(monkeypatch, tmp_path):
    from PIL import Image

    image_path = tmp_path / "screen.png"
    Image.new("RGB", (120, 40), "white").save(image_path)
    data = {
        "text": ["Sign", "in"], "conf": ["90", "80"],
        "left": [5, 35], "top": [8, 8], "width": [25, 12], "height": [10, 10],
        "block_num": [1, 1], "par_num": [1, 1], "line_num": [1, 1],
    }
    fake = types.SimpleNamespace(
        Output=types.SimpleNamespace(DICT="dict"),
        image_to_data=lambda _image, output_type: data,
    )
    monkeypatch.setitem(sys.modules, "pytesseract", fake)
    rows = desktop_interaction._read_ocr(str(image_path))
    assert rows == [{"text": "Sign in", "confidence": 85.0,
                     "bounds": {"left": 5, "top": 8, "width": 42, "height": 10}}]


def test_registered_desktop_tools_have_distinct_scopes_and_central_dispatch():
    observation = app_registry.get("desktop_list_windows")
    action = app_registry.get("desktop_control_action")
    read_value = app_registry.get("desktop_read_control_value")
    screenshot = app_registry.get("capture_screen")
    typing = app_registry.get("type_text")
    assert observation.permissions == ("desktop.observe",)
    assert action.permissions == ("desktop.interact",)
    assert read_value.permissions == ("desktop.observe",)
    assert screenshot.risk == "normal"
    assert screenshot.permissions == ("desktop.observe",)
    assert typing.permissions == ("desktop.interact",)
    assert app_registry.get("browser_list_tabs").permissions == ("desktop.observe",)
    assert app_registry.get("browser_interact").permissions == ("desktop.interact",)
    assert app_registry.get("browser_navigate").permissions == ("desktop.interact",)
    assert app_registry.get("run_development_command").permissions == ("development.execute",)

    locked = ToolOrchestrator(app_registry, permission_manager=PermissionManager())
    denied = locked.execute("desktop_list_windows")
    assert denied["error_code"] == "permission_missing"
