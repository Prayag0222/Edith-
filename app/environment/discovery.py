"""Bounded, read-only inventory of the current host environment."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from app.tools.app_discovery import application_registry
from app.tools.system_tools import get_active_window_title


@dataclass
class EnvironmentSnapshot:
    collected_at: str
    sections: dict = field(default_factory=dict)
    source_status: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"collected_at": self.collected_at,
                "sections": self.sections, "source_status": self.source_status}


def _system() -> dict:
    data = {"os": platform.system(), "release": platform.release(),
            "version": platform.version(), "architecture": platform.machine(),
            "python": platform.python_version(), "cpu_count": os.cpu_count(),
            "cpu_model": platform.processor() or None, "gpus": []}
    try:
        import psutil
        vm = psutil.virtual_memory()
        data.update({"ram_total_gb": round(vm.total / 1024**3, 2),
                     "ram_available_gb": round(vm.available / 1024**3, 2),
                     "ram_percent": vm.percent,
                     "cpu_percent": psutil.cpu_percent(interval=0.05)})
        data["disks"] = [{"mount": item.mount,
                          "total_gb": round(psutil.disk_usage(item.mount).total / 1024**3, 1),
                          "free_gb": round(psutil.disk_usage(item.mount).free / 1024**3, 1)}
                         for item in psutil.disk_partitions(all=False)[:8]]
    except Exception:
        pass
    nvidia_smi = shutil.which("nvidia-smi")
    if nvidia_smi:
        try:
            result = subprocess.run(
                [nvidia_smi, "--query-gpu=name,memory.total", "--format=csv,noheader"],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=3, check=False,
            )
            if result.returncode == 0:
                data["gpus"] = [
                    {"name": row.split(",", 1)[0].strip(),
                     "memory": row.split(",", 1)[1].strip() if "," in row else None}
                    for row in result.stdout.splitlines()[:4] if row.strip()
                ]
        except Exception:
            pass
    return data


def _processes(limit: int = 40) -> list[dict]:
    try:
        import psutil
        result = []
        for proc in psutil.process_iter([
            "pid", "name", "ppid", "exe", "cpu_percent", "memory_percent",
        ]):
            try:
                result.append(dict(proc.info))
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue
        result.sort(key=lambda row: row.get("memory_percent") or 0, reverse=True)
        return result[:limit]
    except Exception:
        return []


def _windows() -> list[dict]:
    if os.name != "nt":
        return []
    try:
        import ctypes
        user32 = ctypes.windll.user32
        rows = []
        callback_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def visit(hwnd, _):
            if user32.IsWindowVisible(hwnd):
                length = user32.GetWindowTextLengthW(hwnd)
                if length:
                    title = ctypes.create_unicode_buffer(min(length + 1, 1024))
                    user32.GetWindowTextW(hwnd, title, len(title))
                    if title.value:
                        rows.append({"title": title.value[:500], "foreground": title.value == get_active_window_title()})
            return len(rows) < 60
        user32.EnumWindows(callback_type(visit), 0)
        return rows
    except Exception:
        return []


def _runtimes() -> dict:
    names = ("python", "python3", "node", "npm", "java", "dotnet", "git", "ollama", "code")
    return {name: shutil.which(name) for name in names if shutil.which(name)}


def _development_workspace() -> dict:
    root = Path.cwd()
    excluded = {".git", ".venv", "venv", "node_modules", "__pycache__", ".idea"}
    try:
        names = sorted(item.name for item in root.iterdir() if item.name not in excluded)[:80]
    except OSError:
        names = []
    return {"path": str(root), "entries": names}


def _applications() -> dict:
    index = application_registry.index()
    packages, package_status = [], "unavailable"
    if os.name == "nt":
        try:
            command = (
                "Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress"
            )
            completed = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=8, check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if completed.returncode == 0:
                decoded = __import__("json").loads(completed.stdout or "[]")
                if isinstance(decoded, dict):
                    decoded = [decoded]
                packages = [
                    {"name": row["Name"], "app_id": row["AppID"]}
                    for row in decoded if isinstance(row, dict)
                    and isinstance(row.get("Name"), str)
                    and isinstance(row.get("AppID"), str)
                ][:300]
                package_status = "available"
            else:
                package_status = "failed:PowerShellError"
        except Exception as exc:
            package_status = "failed:" + type(exc).__name__
    return {"applications": [
        {"name": item.name, "executable": item.executable, "source": item.source}
        for item in index.entries[:300]
    ], "packaged_applications": packages,
        "sources": {**index.source_status, "start_apps": package_status}}


class EnvironmentInventory:
    """TTL-cached inventory; collectors are injectable for deterministic tests."""

    def __init__(self, ttl_seconds: float = 30.0, collectors: dict | None = None):
        self.ttl_seconds = max(0.0, float(ttl_seconds))
        self.collectors = collectors or {
            "system": _system, "processes": _processes,
            "windows": _windows, "runtimes": _runtimes,
            "workspace": _development_workspace, "applications": _applications,
        }
        self._snapshot = None
        self._refreshed = 0.0
        self._lock = threading.RLock()
        self._last_changes = {}

    def refresh(self) -> EnvironmentSnapshot:
        with self._lock:
            sections, status = {}, {}
            for name, collect in self.collectors.items():
                try:
                    sections[name] = collect()
                    status[name] = "available"
                except Exception as exc:
                    status[name] = "failed:" + type(exc).__name__
            current = EnvironmentSnapshot(datetime.now(timezone.utc).isoformat(), sections, status)
            previous = self._snapshot.sections if self._snapshot else {}
            self._last_changes = {name: sections.get(name) != previous.get(name)
                                  for name in set(sections) | set(previous)}
            self._snapshot = current
            self._refreshed = time.monotonic()
            return current

    def snapshot(self, refresh: bool = False) -> EnvironmentSnapshot:
        with self._lock:
            stale = self._snapshot is None or time.monotonic() - self._refreshed >= self.ttl_seconds
            return self.refresh() if refresh or stale else self._snapshot

    @property
    def last_changes(self) -> dict:
        return dict(self._last_changes)
