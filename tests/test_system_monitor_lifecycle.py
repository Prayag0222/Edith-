from types import SimpleNamespace

from app import main


def test_system_monitor_stops_when_requested_and_records_resource_health(monkeypatch):
    class StopEvent:
        stopped = False

        def is_set(self):
            return self.stopped

        def wait(self, _seconds):
            self.stopped = True
            return True

    calls = []
    monkeypatch.setattr(main.psutil, "cpu_percent", lambda interval: 12.5)
    monkeypatch.setattr(main.psutil, "virtual_memory", lambda: SimpleNamespace(percent=37.0))
    monkeypatch.setattr(main.runtime_state, "update_resource_status",
                        lambda cpu, memory: calls.append((cpu, memory)))
    extensions = SimpleNamespace(registry={}, loaded_extensions={})
    lifecycle = SimpleNamespace(is_shutting_down=False)
    main.system_monitor(extensions, None, lifecycle, StopEvent())
    assert calls == [(12.5, 37.0)]
