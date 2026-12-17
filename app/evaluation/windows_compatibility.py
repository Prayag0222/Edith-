"""Bounded IA-10 host inventory and temporary-filesystem compatibility probes."""

from __future__ import annotations

import tempfile
import re
from pathlib import Path

from app.tools.app_discovery import application_registry
from app.tools.orchestrator import ToolOrchestrator
from app.tools.permissions import PermissionManager
from app.tools.registry import registry as tool_registry


_CATEGORY_HINTS = {
    "browser": ("chrome", "brave", "microsoft edge", "firefox"),
    "development": ("visual studio code", "visual studio", "pycharm", "intellij"),
    "file manager": ("windows explorer", "file explorer", "explorer"),
    "text editor": ("notepad", "sublime", "text editor"),
    "office": ("excel", "microsoft word", "word", "powerpoint", "onenote", "libreoffice"),
    "media": ("vlc media player", "audacity", "windows media player", "spotify"),
    "communication": ("teams", "discord", "slack", "zoom", "telegram"),
    "system utility": ("settings", "control panel", "task manager", "magnify", "calculator"),
    "productivity": ("treesize", "postman", "redis insight", "adobe acrobat"),
}


def _category_match(name, hint):
    name = name.casefold()
    if " " in hint:
        return hint in name
    return re.search(rf"\b{re.escape(hint)}\b", name) is not None


def application_compatibility_matrix(*, refresh=True):
    index = application_registry.index(refresh=refresh)
    result = {}
    for category, hints in _CATEGORY_HINTS.items():
        apps = [item for item in index.entries
                if (item.source != "path" or category == "file manager")
                and not any(marker in item.name.casefold()
                            for marker in ("webview", "native host", "helper", "update"))
                and any(_category_match(item.name, hint) for hint in hints)]
        result[category] = {
            "discovered_count": len(apps),
            "examples": [{"name": item.name, "source": item.source}
                         for item in apps[:8]],
            "launch_test": "not_run",
        }
    return {"total_discovered": len(index.entries), "sources": index.source_status,
            "categories": result}


def run_temporary_filesystem_probe():
    """Exercise existing file tools only inside an ephemeral approved directory."""
    records = []
    with tempfile.TemporaryDirectory(prefix="vesper_ia10_") as root:
        executor = ToolOrchestrator(
            tool_registry,
            permission_manager=PermissionManager.local_interactive(approved_roots=[root]),
        )
        first = Path(root) / "sample.txt"
        moved = Path(root) / "renamed.txt"

        def invoke(request, capability, name, arguments, verify):
            decision = "unknown"
            result = executor.execute(name, arguments, provider="ia10_compatibility",
                                      origin="local_interactive")
            decision = result.get("status", "unknown")
            if decision == "confirmation_required":
                result = executor.confirm(result["confirmation_id"], origin="local_interactive")
            verified = bool(verify(result))
            records.append({"request": request, "capability": capability,
                            "authorization_decision": decision,
                            "execution_status": result.get("status", "succeeded" if result.get("ok") else "failed"),
                            "execution_ok": bool(result.get("ok")), "verified": verified,
                            "failure_reason": result.get("error") if not result.get("ok") else None})
            return result

        invoke("create a temporary file", "create_file", "create_file",
               {"path": str(first), "text": "initial"}, lambda result: first.is_file() and result.get("ok"))
        invoke("read the temporary file", "read_file", "read_file",
               {"path": str(first)}, lambda result: result.get("text") == "initial")
        invoke("append to the temporary file", "write_file", "write_file",
               {"path": str(first), "text": "-edited", "append": True},
               lambda result: result.get("ok") and first.read_text(encoding="utf-8") == "initial-edited")
        invoke("overwrite the temporary file with explicit approval", "write_file", "write_file",
               {"path": str(first), "text": "verified", "append": False},
               lambda result: result.get("ok") and first.read_text(encoding="utf-8") == "verified")
        invoke("rename the temporary file with explicit approval", "move_file", "move_file",
               {"source": str(first), "destination": str(moved)},
               lambda result: result.get("ok") and moved.is_file())
        invoke("read after rename", "read_file", "read_file",
               {"path": str(moved)}, lambda result: result.get("text") == "verified")

        records.extend([
            {"request": "create a directory", "capability": "unavailable",
             "authorization_decision": "not_applicable", "execution_status": "unsupported",
             "execution_ok": False, "verified": False,
             "failure_reason": "No registered generic create-directory capability"},
            {"request": "copy a file", "capability": "unavailable",
             "authorization_decision": "not_applicable", "execution_status": "unsupported",
             "execution_ok": False, "verified": False,
             "failure_reason": "No registered generic copy-file capability"},
        ])
    return {"provenance": "live_local_filesystem", "records": records,
            "passed": sum(1 for row in records if row["verified"]),
            "unsupported": sum(1 for row in records if row["execution_status"] == "unsupported")}
