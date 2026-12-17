import os
import subprocess
import tempfile
import uuid
from pathlib import Path


def get_active_window():
    if os.name != "nt":
        return {"ok": True, "title": None, "window": None}
    try:
        import importlib
        gw = importlib.import_module("pygetwindow")
        window = gw.getActiveWindow()
        if window:
            return {
                "ok": True,
                "title": getattr(window, "title", None),
                "bounds": {
                    "left": getattr(window, "left", None),
                    "top": getattr(window, "top", None),
                    "width": getattr(window, "width", None),
                    "height": getattr(window, "height", None),
                },
            }
        return {"ok": True, "title": None, "window": None}
    except Exception:
        try:
            import ctypes
            import ctypes.wintypes
            hwnd = ctypes.windll.user32.GetForegroundWindow()
            length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
            buffer = ctypes.create_unicode_buffer(length + 1)
            ctypes.windll.user32.GetWindowTextW(hwnd, buffer, length + 1)
            rect = ctypes.wintypes.RECT()
            ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect))
            return {"ok": True, "title": buffer.value,
                    "bounds": {"left": rect.left, "top": rect.top,
                               "width": rect.right - rect.left,
                               "height": rect.bottom - rect.top}}
        except Exception:
            return {"ok": True, "title": None, "window": None,
                    "note": "Active-window package unavailable"}


def _capture_screen_native(region=None):
    if os.name != "nt":
        return None
    import tempfile
    target = Path(tempfile.gettempdir()) / f"edith_screen_capture_{uuid.uuid4().hex}.png"
    bounds = ""
    if region:
        bounds = (
            f"$rect=New-Object System.Drawing.Rectangle("
            f"{int(region['left'])},{int(region['top'])},"
            f"{int(region['width'])},{int(region['height'])});"
        )
    else:
        bounds = "$bounds=[System.Windows.Forms.Screen]::PrimaryScreen.Bounds;$rect=New-Object System.Drawing.Rectangle($bounds.Left,$bounds.Top,$bounds.Width,$bounds.Height);"
    script = (
        "Add-Type -AssemblyName System.Windows.Forms;"
        "Add-Type -AssemblyName System.Drawing;"
        + bounds +
        "$bmp=New-Object System.Drawing.Bitmap($rect.Width,$rect.Height);"
        "$graphics=[System.Drawing.Graphics]::FromImage($bmp);"
        "$graphics.CopyFromScreen($rect.Location,[System.Drawing.Point]::Empty,$rect.Size);"
        f"$bmp.Save('{str(target).replace(chr(39), chr(39)*2)}','Png');"
        "$bmp.Dispose();"
    )
    try:
        import subprocess
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, timeout=10, check=False,
        )
        if result.returncode == 0 and target.is_file():
            return str(target)
    except Exception:
        pass
    return None


def capture_screen(region=None, save_path: str = ""):
    monitor = None
    if isinstance(region, dict):
        monitor = {
            "left": max(0, int(region.get("left", 0))),
            "top": max(0, int(region.get("top", 0))),
            "width": max(1, int(region.get("width", 1920))),
            "height": max(1, int(region.get("height", 1080))),
        }
    image = None
    capture_method = None
    try:
        import importlib
        mss = importlib.import_module("mss")
        with mss.mss() as grabber:
            target = monitor or grabber.monitors[1]
            captured = grabber.grab(target)
            try:
                from PIL import Image
                image = Image.frombytes("RGB", captured.size,
                                        captured.rgb)
            except Exception:
                image = captured
        capture_method = "mss"
    except Exception:
        try:
            import importlib
            pyautogui = importlib.import_module("pyautogui")
            image = pyautogui.screenshot(region=(
                monitor["left"], monitor["top"], monitor["width"], monitor["height"]
            ) if monitor else None)
            capture_method = "pyautogui"
        except Exception:
            pass
    if image is None:
        native = _capture_screen_native(monitor)
        if native:
            capture_method = "windows_gdi"
            if save_path:
                target_path = str(Path(save_path).expanduser().resolve())
                try:
                    import shutil
                    target = Path(save_path).expanduser().resolve()
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(native, str(target))
                    target_path = str(target)
                except Exception:
                    target_path = native
            else:
                target_path = None
                try:
                    Path(native).unlink(missing_ok=True)
                except OSError:
                    pass
            return {"ok": True, "captured": True, "capture_method": capture_method,
                    "path": target_path, "active_window": get_active_window()}
        return {"ok": False, "error": "Screen capture unavailable",
                "active_window": get_active_window()}
    target_path = None
    if save_path:
        target = Path(save_path).expanduser().resolve()
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            if capture_method == "mss":
                try:
                    image.save(str(target))
                except Exception:
                    import mss.tools
                    return {"ok": True, "captured": True, "capture_method": capture_method,
                            "active_window": get_active_window(),
                            "note": "Captured object could not be saved"}
            else:
                image.save(str(target))
            target_path = str(target)
        except Exception as exc:
            return {"ok": False, "error": str(exc),
                    "active_window": get_active_window()}
    return {"ok": True, "captured": True, "capture_method": capture_method,
            "path": target_path, "active_window": get_active_window()}


def read_screen(region=None, language: str = "eng", save_path: str = ""):
    temporary = ""
    requested_path = str(save_path or "").strip()
    if not requested_path:
        temporary = str(Path(tempfile.gettempdir()) / f"edith_ocr_{uuid.uuid4().hex}.png")
        save_path = temporary
    capture = capture_screen(region=region, save_path=save_path)
    if not capture.get("ok"):
        if temporary:
            Path(temporary).unlink(missing_ok=True)
        return capture
    path = capture.get("path")
    if not path:
        if temporary:
            Path(temporary).unlink(missing_ok=True)
        return {"ok": False, "captured": True,
                "error": "Screen image could not be made available to OCR",
                "active_window": capture.get("active_window")}
    try:
        try:
            import importlib
            pytesseract = importlib.import_module("pytesseract")
            pillow = importlib.import_module("PIL")
            Image = pillow.Image
            with Image.open(path) as image:
                text = pytesseract.image_to_string(image, lang=str(language or "eng")).strip()
            result = {"ok": True, "captured": True, "ocr": "available",
                      "text": text[:12000], "active_window": capture.get("active_window")}
            if requested_path:
                result["path"] = path
            return result
        except Exception:
            pass
        try:
            from rapidocr_onnxruntime import RapidOCR
            engine = RapidOCR()
            result, _ = engine(path)
            text = "\n".join(str(line[1]) for line in (result or []) if len(line) > 1).strip()
            output = {"ok": True, "captured": True, "ocr": "rapidocr",
                      "text": text[:12000], "active_window": capture.get("active_window")}
            if requested_path:
                output["path"] = path
            return output
        except Exception:
            output = {"ok": True, "captured": True, "ocr": "unavailable",
                      "text": "", "active_window": capture.get("active_window"),
                      "error": ("OCR unavailable; image was saved" if requested_path else
                                "OCR unavailable; temporary image was discarded")}
            if requested_path:
                output["path"] = path
            return output
    finally:
        if not requested_path:
            for candidate in (temporary, capture.get("path")):
                if candidate:
                    try:
                        Path(candidate).unlink(missing_ok=True)
                    except OSError:
                        pass


def open_folder(path: str = ""):
    value = str(path or "").strip()
    if not value:
        home = Path(os.path.expanduser("~"))
        value = str(home / "Desktop")
    target = Path(value).expanduser()
    if not target.is_absolute():
        target = Path(os.path.expanduser("~")) / target
    try:
        target = target.resolve()
    except Exception:
        return {"ok": False, "error": "Invalid folder path"}
    if not target.exists():
        return {"ok": False, "error": "Folder or item not found", "path": str(target)}
    lower_parts = {part.lower() for part in target.parts}
    blocked = {"windows", "program files", "program files (x86)", "programdata",
               "system volume information", "$recycle.bin"}
    if lower_parts & blocked:
        return {"ok": False, "error": "Blocked system path", "path": str(target)}
    try:
        if os.name == "nt":
            subprocess.Popen(["explorer.exe", str(target)], shell=False)
            return {"ok": True, "opened": True, "path": str(target)}
        return {"ok": False, "error": "Folder opening requires Windows"}
    except Exception as exc:
        return {"ok": False, "error": str(exc), "path": str(target)}


def open_item(path: str = ""):
    return open_folder(path)
