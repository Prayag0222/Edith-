from types import SimpleNamespace

from app.tools import system_tools


def test_process_listing_returns_bounded_process_rows(monkeypatch):
    class FakePsutil:
        class NoSuchProcess(Exception):
            pass

        AccessDenied = NoSuchProcess
        ZombieProcess = NoSuchProcess

        @staticmethod
        def process_iter(_fields):
            return [SimpleNamespace(info={"pid": index, "name": f"proc-{index}"})
                    for index in range(5)]

    monkeypatch.setattr(system_tools.importlib, "import_module", lambda _name: FakePsutil())
    result = system_tools.list_processes(2)
    assert result["ok"] is True
    assert len(result["processes"]) == 2
