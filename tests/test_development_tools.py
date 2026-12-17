from app.tools import development_tools


def test_dev_command_needs_host_allowlist_and_workspace(monkeypatch, tmp_path):
    monkeypatch.setenv("VESPER_DEVELOPMENT_ROOT", str(tmp_path))
    monkeypatch.setenv("VESPER_ALLOWED_DEV_COMMANDS", "git,python")
    calls = []
    monkeypatch.setattr(development_tools.subprocess, "Popen", lambda *a, **k: calls.append((a, k)))
    outside = development_tools.run_command("git", [], "../")
    assert outside["ok"] is False
    denied = development_tools.run_command("powershell", [], ".")
    assert denied["ok"] is False
    monkeypatch.setenv("VESPER_ALLOWED_DEV_COMMANDS", "git,powershell")
    assert development_tools.run_command("powershell", [], ".")["ok"] is False
    assert calls == []


def test_dev_command_uses_no_shell_and_bounds_output(monkeypatch, tmp_path):
    class FakeProcess:
        returncode = 0

        def __init__(self, *args, **kwargs):
            self.stdout = __import__("io").BytesIO(b"ok\n")
            self.stderr = __import__("io").BytesIO(b"")

        def poll(self):
            return 0

    monkeypatch.setenv("VESPER_DEVELOPMENT_ROOT", str(tmp_path))
    monkeypatch.setenv("VESPER_ALLOWED_DEV_COMMANDS", "git")
    monkeypatch.setenv("PATH", "host-path")
    monkeypatch.setenv("VESPER_TEST_SECRET", "must-not-leak")
    monkeypatch.setattr(development_tools.shutil, "which", lambda _name: "C:/tools/git.exe")
    invocations = []

    def fake_popen(args, **kwargs):
        invocations.append((args, kwargs))
        return FakeProcess()

    monkeypatch.setattr(development_tools.subprocess, "Popen", fake_popen)
    result = development_tools.run_command("git", ["status"], ".")
    assert result["ok"] is True
    assert result["stdout"] == "ok\n"
    assert invocations[0][1]["shell"] is False
    assert invocations[0][1]["env"]["PATH"] == "host-path"
    assert "VESPER_TEST_SECRET" not in invocations[0][1]["env"]
    assert set(invocations[0][1]["env"]) <= {
        "PATH", "SystemRoot", "WINDIR", "TEMP", "TMP", "PATHEXT"
    }
