import ctypes
import datetime
import logging
import os
import shutil
import subprocess
import urllib.parse
import webbrowser
import importlib
import threading
from app.tools.app_discovery import resolve_application

logger = logging.getLogger(__name__)


def _safe_dict(ok: bool, **values):
    return {"ok": bool(ok), **values}


def get_system_status():
    battery_percent = charging = cpu_percent = ram_percent = None
    disks = {}
    top_cpu = []
    top_ram = []
    active_window = get_active_window_title()
    try:
        psutil = importlib.import_module("psutil")
        battery = psutil.sensors_battery()
        if battery:
            battery_percent = battery.percent
            charging = battery.power_plugged
        cpu_percent = psutil.cpu_percent(interval=0.2)
        ram_percent = psutil.virtual_memory().percent
        for letter in ("C", "D"):
            drive = f"{letter}:\\"
            if os.path.exists(drive):
                usage = psutil.disk_usage(drive)
                disks[letter] = {
                    "total_gb": round(usage.total / (1024 ** 3), 1),
                    "free_gb": round(usage.free / (1024 ** 3), 1),
                    "percent": usage.percent,
                }
        process_rows = []
        for proc in psutil.process_iter(["pid", "name", "cpu_percent", "memory_percent"]):
            try:
                info = proc.info
                process_rows.append(info)
            except Exception:
                continue
        top_cpu = sorted(process_rows, key=lambda item: item.get("cpu_percent") or 0, reverse=True)[:5]
        top_ram = sorted(process_rows, key=lambda item: item.get("memory_percent") or 0, reverse=True)[:5]
    except Exception:
        pass
    now = datetime.datetime.now()
    return _safe_dict(True, date=now.strftime("%Y-%m-%d"), time=now.strftime("%H:%M:%S"),
                      battery_percent=battery_percent, charging=charging,
                      cpu_percent=cpu_percent, ram_percent=ram_percent,
                      disks=disks, active_window=active_window,
                      top_cpu_processes=top_cpu, top_ram_processes=top_ram)


def get_active_window_title():
    if os.name != "nt":
        return ""
    try:
        hwnd = ctypes.windll.user32.GetForegroundWindow()
        length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
        buffer = ctypes.create_unicode_buffer(length + 1)
        ctypes.windll.user32.GetWindowTextW(hwnd, buffer, length + 1)
        return buffer.value
    except Exception:
        return ""


def open_application(app_name: str):
    raw_name = str(app_name).strip()
    name = raw_name.lower()
    logger.info(f"Attempting to open application: {name}")
    if not name:
        return _safe_dict(False, error="Application name is required")

    resolved_app = resolve_application(name)

    if resolved_app:
        try:
            logger.info(f"Launching {name} via {resolved_app.executable}")
            subprocess.Popen([resolved_app.executable], shell=False)
            return _safe_dict(True, app=name, executable=resolved_app.executable)
        except Exception as exc:
            logger.error(f"Error launching {name}: {exc}")
            return _safe_dict(False, app=name, error=str(exc))

    # Fallback to system path resolution if discovery failed
    fallback_path = shutil.which(name)
    if fallback_path:
        try:
            subprocess.Popen([fallback_path], shell=False)
            return _safe_dict(True, app=name, executable=fallback_path)
        except Exception as exc:
            return _safe_dict(False, app=name, error=str(exc))

    return _safe_dict(False, app=name, error=f"Application '{name}' was not found via dynamic discovery")


def control_volume(action: str, steps: int = 5):
    action = str(action).strip().lower()
    try:
        steps = max(1, min(int(steps), 20))
    except Exception:
        steps = 5
    if action in {"mute", "unmute"}:
        if os.name == "nt":
            try:
                pycaw = importlib.import_module("pycaw.pycaw")
                AudioUtilities = pycaw.AudioUtilities
                IAudioEndpointVolume = pycaw.IAudioEndpointVolume
                devices = AudioUtilities.GetSpeakers()
                volume = getattr(devices, "EndpointVolume", None)
                if volume is None:
                    comtypes = importlib.import_module("comtypes")
                    CLSCTX_ALL = comtypes.CLSCTX_ALL
                    interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
                    volume = interface.QueryInterface(IAudioEndpointVolume)
                volume.SetMute(action == "mute", None)
                return _safe_dict(True, action=action, muted=action == "mute",
                                  volume_percent=_volume_percent_from_endpoint(volume))
            except Exception:
                pass
        if os.name == "nt":
            try:
                import shutil as _shutil
                nircmd = _shutil.which("nircmd") or _shutil.which("nircmd.exe")
                if nircmd:
                    subprocess.run([nircmd, "mutesysvolume", "1" if action == "mute" else "0"],
                                   capture_output=True, timeout=5, check=False)
                    return _safe_dict(True, action=action, muted=action == "mute",
                                      volume_percent=get_volume().get("volume_percent"))
            except Exception:
                pass
        key = 0xAD
        try:
            ctypes.windll.user32.keybd_event(key, 0, 0, 0)
            ctypes.windll.user32.keybd_event(key, 0, 2, 0)
            return _safe_dict(True, action=action, fallback="media_key", exact=False)
        except Exception as exc:
            return _safe_dict(False, error=str(exc))
    key = {"up": 0xAF, "down": 0xAE}.get(action)
    if key is None:
        return _safe_dict(False, error="Action must be up, down, mute, or unmute")
    try:
        if os.name == "nt":
            count = 1 if action == "mute" else steps
            for _ in range(count):
                ctypes.windll.user32.keybd_event(key, 0, 0, 0)
                ctypes.windll.user32.keybd_event(key, 0, 2, 0)
            return _safe_dict(True, action=action, steps=count)
    except Exception as exc:
        return _safe_dict(False, error=str(exc))
    return _safe_dict(False, error="Volume control is unavailable")


def _volume_percent_from_endpoint(endpoint):
    try:
        return round(endpoint.GetMasterVolumeLevelScalar() * 100)
    except Exception:
        return None


def _comtypes_endpoint():
    try:
        comtypes = importlib.import_module("comtypes")
        pycaw = importlib.import_module("pycaw.pycaw")
        CLSCTX_ALL = comtypes.CLSCTX_ALL
        AudioUtilities = pycaw.AudioUtilities
        IAudioEndpointVolume = pycaw.IAudioEndpointVolume
        devices = AudioUtilities.GetSpeakers()
        endpoint_volume = getattr(devices, "EndpointVolume", None)
        if endpoint_volume is not None:
            return endpoint_volume
        interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        return interface.QueryInterface(IAudioEndpointVolume)
    except Exception:
        try:
            comtypes = importlib.import_module("comtypes")
            comtypes_client = importlib.import_module("comtypes.client")
            pycaw = importlib.import_module("pycaw.pycaw")
            CLSCTX_ALL = comtypes.CLSCTX_ALL
            CreateObject = comtypes_client.CreateObject
            IAudioEndpointVolume = pycaw.IAudioEndpointVolume
            devices = CreateObject("MMDeviceEnumerator")
            endpoint = devices.GetDefaultAudioEndpoint(0, 1)
            interface = endpoint.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            return interface.QueryInterface(IAudioEndpointVolume)
        except Exception:
            return None


def get_volume():
    holder = []
    def worker():
        try:
            comtypes = importlib.import_module("comtypes")
            comtypes.CoInitialize()
            volume = _comtypes_endpoint()
            if volume is not None:
                percent = _volume_percent_from_endpoint(volume)
                holder.append(_safe_dict(True, volume_percent=percent,
                                         muted=bool(volume.GetMute()),
                                         method="pycaw"))
                return
            holder.append(_safe_dict(False, error="Endpoint unavailable"))
        except Exception as exc:
            holder.append(_safe_dict(False, error=str(exc)))
        finally:
            try:
                comtypes = importlib.import_module("comtypes")
                comtypes.CoUninitialize()
            except Exception:
                pass
    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    thread.join(timeout=8)
    if holder and holder[0].get("ok"):
        return holder[0]
    if os.name == "nt":
        import shutil as _shutil
        nircmd = _shutil.which("nircmd") or _shutil.which("nircmd.exe")
        if nircmd:
            return _safe_dict(False, error="Exact status from NirCmd is unavailable",
                              fallback="nircmd")
        native_percent = _windows_audio_endpoint_script("get")
        if native_percent is not None:
            return _safe_dict(True, volume_percent=native_percent,
                              muted=None, method="windows_endpoint")
    return _safe_dict(False, error="Volume status unavailable")


def _windows_audio_endpoint_script(operation: str, percent: int | None = None):
    if os.name != "nt":
        return None
    if operation == "get":
        expression = (
            "$ep=$enumerator.GetDefaultAudioEndpoint(0,1);"
            "$vol=$ep.Activate([System.Guid]'5CDF2C82-841E-4546-9722-0CF74078229A',23,$null,[Type]$null);"
            "[Console]::Out.Write(($vol.GetMasterVolumeLevelScalar()*100).ToString('0'));"
        )
    else:
        if percent is None:
            return None
        expression = (
            "$ep=$enumerator.GetDefaultAudioEndpoint(0,1);"
            "$vol=$ep.Activate([System.Guid]'5CDF2C82-841E-4546-9722-0CF74078229A',23,$null,[Type]$null);"
            f"$vol.SetMasterVolumeLevelScalar({max(0, min(100, int(percent))) / 100.0},[System.Guid]::Empty);"
            "[Console]::Out.Write(($vol.GetMasterVolumeLevelScalar()*100).ToString('0'));"
        )
    script = (
        "Add-Type -AssemblyName System.Runtime;"
        "$type=[System.Runtime.InteropServices.Marshal];"
        "$enumerator=[Activator]::CreateInstance([type]::GetTypeFromCLSID([Guid]'BCDE0395-E52F-467C-8E3D-C4579291692E'));"
        + expression
    )
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, timeout=8, check=False,
        )
        if result.returncode == 0:
            value = result.stdout.strip()
            if value:
                return round(float(value))
    except Exception:
        pass
    return None


def set_volume(percent: int):
    try:
        percent = max(0, min(100, int(percent)))
    except Exception:
        return _safe_dict(False, error="Volume percent must be an integer")
    result_holder = []
    def worker():
        try:
            comtypes = importlib.import_module("comtypes")
            comtypes.CoInitialize()
            pycaw = importlib.import_module("pycaw.pycaw")
            AudioUtilities = pycaw.AudioUtilities
            IAudioEndpointVolume = pycaw.IAudioEndpointVolume
            devices = AudioUtilities.GetSpeakers()
            volume = getattr(devices, "EndpointVolume", None)
            if volume is None:
                CLSCTX_ALL = comtypes.CLSCTX_ALL
                interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
                volume = interface.QueryInterface(IAudioEndpointVolume)
            volume.SetMasterVolumeLevelScalar(percent / 100.0, None)
            actual = _volume_percent_from_endpoint(volume)
            result_holder.append(_safe_dict(True, volume=percent,
                                            volume_percent=actual,
                                            exact=actual is not None,
                                            method="pycaw"))
        except Exception as exc:
            result_holder.append(_safe_dict(False, error=str(exc)))
        finally:
            try:
                comtypes = importlib.import_module("comtypes")
                comtypes.CoUninitialize()
            except Exception:
                pass
    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    thread.join(timeout=8)
    if result_holder and result_holder[0].get("ok"):
        return result_holder[0]
    if os.name == "nt":
        try:
            import shutil as _shutil
            nircmd = _shutil.which("nircmd") or _shutil.which("nircmd.exe")
            if nircmd:
                result = subprocess.run(
                    [nircmd, "setsysvolume", str(round(percent * 65535 / 100))],
                    capture_output=True,
                    timeout=5,
                    check=False,
                )
                if result.returncode == 0:
                    return _safe_dict(True, volume=percent, volume_percent=percent,
                                      exact=True, method="nircmd")
        except Exception:
            pass
        native_percent = _windows_audio_endpoint_script("set", percent)
        if native_percent is not None:
            return _safe_dict(True, volume=percent,
                              volume_percent=native_percent,
                              exact=native_percent == percent,
                              method="windows_endpoint")
    return _safe_dict(False, error="Volume control unavailable")


def get_brightness():
    try:
        sbc = importlib.import_module("screen_brightness_control")
        value = sbc.get_brightness()
        if isinstance(value, (list, tuple)):
            value = value[0] if value else None
        return _safe_dict(True, brightness=value)
    except Exception:
        pass
    if os.name != "nt":
        return _safe_dict(False, error="Brightness control unavailable")
    try:
        script = "(Get-Ciminstance -Namespace root/WMI -ClassName WmiMonitorBrightness | Select-Object -First 1).CurrentBrightness"
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if result.returncode == 0:
            value = int(result.stdout.strip())
            return _safe_dict(True, brightness=value)
    except Exception:
        pass
    return _safe_dict(False, error="Brightness control unavailable")


def set_brightness(percent: int):
    try:
        percent = max(0, min(100, int(percent)))
    except Exception:
        return _safe_dict(False, error="Brightness percent must be an integer")
    try:
        sbc = importlib.import_module("screen_brightness_control")
        sbc.set_brightness(percent)
        return _safe_dict(True, brightness=percent)
    except Exception:
        pass
    if os.name != "nt":
        return _safe_dict(False, error="Brightness control unavailable")
    try:
        script = (
            "(Get-Ciminstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods "
            "| Select-Object -First 1).WmiSetBrightness(1,"
            f"{percent})"
        )
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if result.returncode == 0:
            return _safe_dict(True, brightness=percent)
    except Exception:
        pass
    return _safe_dict(False, error="Brightness control unavailable")


def lock():
    try:
        if os.name == "nt":
            ctypes.windll.user32.LockWorkStation()
            return _safe_dict(True, action="lock")
    except Exception as exc:
        return _safe_dict(False, error=str(exc))
    return _safe_dict(False, error="Lock is unavailable")


def sleep():
    try:
        if os.name == "nt":
            subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"], shell=False)
            return _safe_dict(True, action="sleep")
        return _safe_dict(False, error="Sleep is unavailable outside Windows")
    except Exception as exc:
        return _safe_dict(False, error=str(exc))


def restart():
    try:
        if os.name == "nt":
            subprocess.Popen(["shutdown", "/r", "/t", "5"], shell=False)
            return _safe_dict(True, action="restart")
        return _safe_dict(False, error="Restart is unavailable outside Windows")
    except Exception as exc:
        return _safe_dict(False, error=str(exc))


def shutdown():
    try:
        if os.name == "nt":
            subprocess.Popen(["shutdown", "/s", "/t", "5"], shell=False)
            return _safe_dict(True, action="shutdown")
        return _safe_dict(False, error="Shutdown is unavailable outside Windows")
    except Exception as exc:
        return _safe_dict(False, error=str(exc))


def list_processes(limit: int = 25):
    try:
        limit = max(1, min(200, int(limit)))
    except Exception:
        limit = 25
    try:
        import psutil
    except Exception:
        return _safe_dict(False, error="Process listing unavailable")


def get_environment_snapshot(section: str = "summary", refresh: bool = False):
    """Return bounded read-only host context through the IA-05 inventory."""
    from app.environment.discovery import EnvironmentInventory
    # Share one process-local inventory cache; section names are allowlisted.
    global _environment_inventory
    try:
        inventory = _environment_inventory
    except NameError:
        _environment_inventory = EnvironmentInventory()
        inventory = _environment_inventory
    snapshot = inventory.snapshot(refresh=bool(refresh)).as_dict()
    sections = snapshot["sections"]
    selected = {
        "summary": {key: sections[key] for key in ("system", "runtimes") if key in sections},
        "applications": {key: sections[key] for key in ("applications", "windows") if key in sections},
        "processes": {key: sections[key] for key in ("processes", "system") if key in sections},
        "development": {key: sections[key] for key in ("workspace", "runtimes", "system") if key in sections},
    }
    if section not in selected:
        return _safe_dict(False, error="Unknown environment section")
    return _safe_dict(True, collected_at=snapshot["collected_at"],
                      sections=selected[section], source_status=snapshot["source_status"])
    try:
        processes = []
        for proc in psutil.process_iter(["pid", "name"]):
            try:
                processes.append(proc.info)
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue
            if len(processes) >= limit:
                break
        return _safe_dict(True, processes=processes)
    except Exception:
        return _safe_dict(False, error="Process listing unavailable")


def close_process(pid: int = 0, name: str = ""):
    protected_names = {
        "system", "registry", "smss.exe", "csrss.exe", "wininit.exe",
        "lsass.exe", "services.exe", "svchost.exe", "dwm.exe",
    }
    try:
        if pid:
            import psutil
            pid = int(pid)
            if pid <= 4 or pid == os.getpid():
                return _safe_dict(False, error="This process is protected")
            proc = psutil.Process(pid)
            proc.terminate()
            return _safe_dict(True, pid=pid)
        if name:
            import psutil
            closed = []
            needle = str(name).strip().lower()
            if needle in protected_names:
                return _safe_dict(False, error="This process is protected")
            for proc in psutil.process_iter(["name"]):
                try:
                    process_name = str(proc.info.get("name") or "").lower()
                    if needle in process_name:
                        if proc.pid <= 4 or proc.pid == os.getpid() or process_name in protected_names:
                            continue
                        proc.terminate()
                        closed.append(proc.pid)
                except Exception:
                    continue
            return _safe_dict(True, name=name, closed=closed)
    except Exception as exc:
        return _safe_dict(False, error=str(exc))
    return _safe_dict(False, error="Provide pid or process name")


def open_website(query_or_url: str):
    value = str(query_or_url).strip()
    if not value:
        return _safe_dict(False, error="URL or search query is required")
    if "://" not in value:
        value = "https://www.google.com/search?q=" + urllib.parse.quote(value)
    try:
        opened = webbrowser.open(value)
        return _safe_dict(bool(opened), url=value)
    except Exception as exc:
        return _safe_dict(False, error=str(exc))
