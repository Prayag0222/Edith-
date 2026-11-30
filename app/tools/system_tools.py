import ctypes
import datetime
import os
import subprocess
import urllib.parse
import webbrowser


ALLOWED_APPLICATIONS = {
    "vscode": r"C:\Users\ASUS\AppData\Local\Programs\Microsoft VS Code\Code.exe",
    "chrome": r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    "edge": r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "explorer": "explorer.exe",
    "terminal": "wt.exe",
    "spotify": "spotify.exe",
}


def get_system_status():
    try:
        import psutil
        battery = psutil.sensors_battery()
        battery_percent = battery.percent if battery else None
        charging = battery.power_plugged if battery else None
        cpu_percent = psutil.cpu_percent(interval=0.5)
        ram_percent = psutil.virtual_memory().percent
    except Exception:
        battery_percent = None
        charging = None
        cpu_percent = None
        ram_percent = None

    now = datetime.datetime.now()
    return {
        "date": now.strftime("%Y-%m-%d"),
        "time": now.strftime("%H:%M:%S"),
        "battery_percent": battery_percent,
        "charging": charging,
        "cpu_percent": cpu_percent,
        "ram_percent": ram_percent,
    }


def open_application(app_name: str):
    name = str(app_name).strip().lower()
    if name not in ALLOWED_APPLICATIONS:
        return {"ok": False, "error": "Application is not in the safe allowlist"}
    try:
        subprocess.Popen([ALLOWED_APPLICATIONS[name]], shell=False)
        return {"ok": True, "app": name}
    except Exception as exc:
        try:
            os.startfile(ALLOWED_APPLICATIONS[name])
            return {"ok": True, "app": name}
        except Exception:
            return {"ok": False, "app": name, "error": str(exc)}


def control_volume(action: str, steps: int = 5):
    action = str(action).strip().lower()
    steps = max(1, min(int(steps), 20))
    key = {"up": 0xAF, "down": 0xAE, "mute": 0xAD}.get(action)
    if key is None:
        return {"ok": False, "error": "Action must be up, down, or mute"}
    try:
        count = 1 if action == "mute" else steps
        for _ in range(count):
            ctypes.windll.user32.keybd_event(key, 0, 0, 0)
            ctypes.windll.user32.keybd_event(key, 0, 2, 0)
        return {"ok": True, "action": action, "steps": count}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def open_website(query_or_url: str):
    value = str(query_or_url).strip()
    if not value:
        return {"ok": False, "error": "URL or search query is required"}
    if "://" not in value:
        value = "https://www.google.com/search?q=" + urllib.parse.quote(value)
    try:
        opened = webbrowser.open(value)
        return {"ok": bool(opened), "url": value}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
