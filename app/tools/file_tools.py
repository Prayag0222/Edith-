import os
import shutil
from pathlib import Path
import ctypes


SKIPPED_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", "windows", "program files", "program files (x86)", "programdata"}
SYSTEM_DIR_NAMES = {"windows", "program files", "program files (x86)", "programdata", "$recycle.bin", "system volume information"}
CREDENTIAL_MARKERS = {".ssh", ".aws", ".azure", ".gnupg", "credentials", "secrets"}


def _safe_user_roots():
    home = Path(os.path.expanduser("~")).resolve()
    roots = [home]
    desktop = get_desktop_path()
    for folder in (desktop, _get_shell_folder("Personal"), _get_shell_folder("Downloads")):
        if isinstance(folder, Path) and folder.exists():
            roots.append(folder)
    roots = list(dict.fromkeys(root.resolve() for root in roots))
    drive_d = Path("D:/")
    if drive_d.exists():
        roots.append(drive_d)
    return roots


def _get_shell_folder(folder_name: str):
    known_folder_ids = {
        "Desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}",
        "Personal": "{FDD39AD0-238F-46AF-AADB-BD62775D1DFD}",
        "Downloads": "{374DE290-5F5B-4D7A-8FAD-BB8D4E3F1B4E}",
    }
    if os.name != "nt":
        return None
    buffer = ctypes.create_unicode_buffer(1024)
    try:
        if hasattr(ctypes, "windll"):
            result = ctypes.windll.shell32.SHGetFolderPathW(
                None, 0, None, 0, buffer
            )
            if result == 0:
                path = Path(buffer.value)
                if path.exists():
                    return path
    except Exception:
        pass
    fallback = Path(os.path.expanduser("~")) / folder_name
    return fallback if fallback.exists() else None


def get_desktop_path():
    if os.name == "nt":
        try:
            import importlib
            winshell = importlib.import_module("winshell")
            value = winshell.desktop()
            if value:
                path = Path(value)
                if path.exists():
                    return path.resolve()
        except Exception:
            pass
        buffer = ctypes.create_unicode_buffer(1024)
        try:
            if hasattr(ctypes, "windll"):
                result = ctypes.windll.shell32.SHGetFolderPathW(
                    None, 0, None, 0, buffer
                )
                if result == 0:
                    path = Path(buffer.value)
                    if path.exists():
                        return path.resolve()
        except Exception:
            pass
    return (Path(os.path.expanduser("~")) / "Desktop").resolve()


def normalize_drive_path(path: str = ""):
    value = str(path or "").strip()
    aliases = {"d drive": "D:\\", "day drive": "D:\\", "dee drive": "D:\\",
               "c drive": "C:\\", "see drive": "C:\\"}
    lowered = value.lower()
    if lowered in aliases:
        return aliases[lowered]
    if lowered.startswith(("d:", "d drive", "day drive", "dee drive")):
        value = "D:\\" + value.split(None, 1)[1] if len(value.split(None, 1)) > 1 else "D:\\"
    elif lowered.startswith(("c:", "c drive", "see drive")):
        value = "C:\\" + value.split(None, 1)[1] if len(value.split(None, 1)) > 1 else "C:\\"
    return value


def read_clipboard():
    try:
        import importlib
        pyperclip = importlib.import_module("pyperclip")
        text = pyperclip.paste()
        return {"ok": True, "text": str(text or ""), "characters": len(str(text or ""))}
    except Exception:
        return {"ok": False, "error": "Clipboard unavailable"}


def list_folder(path: str = "", limit: int = 200):
    if not path:
        roots = _safe_user_roots()
        entries = []
        for root in roots:
            entries.append({"name": root.name or str(root), "path": str(root), "type": "folder"})
        drive_d = Path("D:/")
        if drive_d.exists():
            entries.append({"name": "D:", "path": "D:/", "type": "folder"})
        return {"ok": True, "entries": entries, "count": len(entries)}
    target = Path(path).expanduser().resolve()
    if _is_blocked(target):
        return {"ok": False, "error": "Blocked path"}
    if not target.is_dir():
        return {"ok": False, "error": "Folder not found"}
    try:
        limit = max(1, min(1000, int(limit)))
    except Exception:
        limit = 200
    entries = []
    try:
        for child in sorted(target.iterdir(), key=lambda item: item.name.lower()):
            if child.name.lower() in SKIPPED_DIRS or child.name.lower() in CREDENTIAL_MARKERS:
                continue
            entries.append({
                "name": child.name,
                "path": str(child),
                "type": "folder" if child.is_dir() else "file",
                "size": child.stat().st_size if child.is_file() else None,
            })
            if len(entries) >= limit:
                break
        return {"ok": True, "path": str(target), "entries": entries, "count": len(entries)}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _is_blocked(path: Path):
    resolved = Path(os.path.abspath(str(path))).resolve()
    parts = {str(part).lower() for part in resolved.parts}
    if parts & SYSTEM_DIR_NAMES or parts & CREDENTIAL_MARKERS:
        return True
    for root in (Path("C:/Windows"), Path("C:/Program Files"), Path("C:/Program Files (x86)"), Path("C:/ProgramData")):
        try:
            resolved.relative_to(root.resolve())
            return True
        except Exception:
            pass
    return False


def search_files(query: str = "", root: str = "", limit: int = 100):
    query = str(query or "").strip().lower()
    limit = max(1, min(500, int(limit)))
    roots = [Path(root).expanduser()] if root else _safe_user_roots()
    matches = []
    for base in roots:
        try:
            base = base.resolve()
        except Exception:
            continue
        if not base.exists() or _is_blocked(base):
            continue
        try:
            for current, dirs, files in os.walk(str(base), topdown=True):
                dirs[:] = [d for d in dirs if d.lower() not in SKIPPED_DIRS and d.lower() not in CREDENTIAL_MARKERS]
                for name in files:
                    if query and query not in name.lower():
                        continue
                    path = Path(current) / name
                    if _is_blocked(path):
                        continue
                    matches.append(str(path))
                    if len(matches) >= limit:
                        return {"ok": True, "matches": matches, "count": len(matches)}
        except Exception:
            continue
    return {"ok": True, "matches": matches, "count": len(matches)}


def read_file(path: str = "", max_chars: int = 20000):
    if not path:
        return {"ok": False, "error": "File path is required"}
    target = Path(path).expanduser().resolve()
    if _is_blocked(target):
        return {"ok": False, "error": "Blocked path"}
    if not target.is_file():
        return {"ok": False, "error": "File not found"}
    try:
        if target.suffix.lower() in {".pdf", ".doc", ".docx", ".exe", ".dll", ".png", ".jpg", ".jpeg", ".zip"}:
            return inspect_file(str(target))
        max_chars = max(1, min(100000, int(max_chars)))
        text = target.read_text(encoding="utf-8", errors="replace")[:max_chars]
        return {"ok": True, "path": str(target), "text": text, "truncated": target.stat().st_size > max_chars}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def write_file(path: str = "", text: str = "", append: bool = False, confirmed: bool = False):
    if not path:
        return {"ok": False, "error": "File path is required"}
    target = Path(path).expanduser().resolve()
    if _is_blocked(target):
        return {"ok": False, "error": "Blocked path"}
    if not target.exists():
        pass
    elif target.is_dir():
        return {"ok": False, "error": "Path is a folder"}
    elif target.stat().st_size > 0 and not append and not confirmed:
        return {"ok": False, "status": "confirmation_required",
                "tool": "write_file", "path": str(target),
                "message": "Overwriting an existing non-empty file requires confirmation"}
    if isinstance(append, str):
        append = append.strip().lower() in {"1", "true", "yes", "y"}
    else:
        append = bool(append)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        mode = "a" if append else "w"
        with target.open(mode, encoding="utf-8", newline="") as handle:
            handle.write(str(text or ""))
        if handle.closed:
            pass
        return {"ok": True, "written": True, "path": str(target), "append": bool(append),
                "size": target.stat().st_size}
    except PermissionError as exc:
        return {"ok": False, "status": "confirmation_required",
                "tool": "write_file", "path": str(target),
                "reason": "permission_error", "error": str(exc),
                "message": "Writing was denied. Confirm before retrying."}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def create_file(path: str = "", text: str = "", confirmed: bool = False):
    return write_file(path=path, text=text, append=False, confirmed=confirmed)


def inspect_file(path: str = ""):
    if not path:
        return {"ok": False, "error": "File path is required"}
    target = Path(path).expanduser().resolve()
    if _is_blocked(target):
        return {"ok": False, "error": "Blocked path"}
    if not target.is_file():
        return {"ok": False, "error": "File not found"}
    try:
        stat = target.stat()
        if target.suffix.lower() == ".pdf":
            result = extract_pdf_text(str(target), max_pages=5)
            result.update(path=str(target), size=stat.st_size)
            return result
        return {"ok": True, "path": str(target), "name": target.name,
                "suffix": target.suffix, "size": stat.st_size,
                "binary": target.suffix.lower() not in {".txt", ".md", ".py", ".json", ".csv", ".xml", ".html", ".css", ".js", ".ts", ".log"}}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def move_file(source: str = "", destination: str = "", confirmed: bool = False):
    if not confirmed:
        return {"ok": False, "status": "confirmation_required", "tool": "move_file"}
    src = Path(source).expanduser().resolve()
    dst = Path(destination).expanduser().resolve()
    if _is_blocked(src) or _is_blocked(dst):
        return {"ok": False, "error": "Blocked path"}
    if not src.exists():
        return {"ok": False, "error": "Source not found"}
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        return {"ok": True, "source": str(src), "destination": str(dst)}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def delete_file(path: str = "", confirmed: bool = False):
    if not confirmed:
        return {"ok": False, "blocked": True, "error": "File deletion is hard blocked"}
    target = Path(path).expanduser().resolve()
    if _is_blocked(target):
        return {"ok": False, "error": "Blocked path"}
    if not target.exists():
        return {"ok": False, "error": "File not found"}
    try:
        if target.is_dir():
            if target.name.lower() in {"", ".", ".."}:
                return {"ok": False, "error": "Drive and root deletion is blocked"}
            shutil.rmtree(str(target))
        else:
            target.unlink()
        return {"ok": True, "deleted": str(target)}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def extract_pdf_text(path: str = "", max_pages: int = 20, chunk_chars: int = 4000):
    if not path:
        return {"ok": False, "error": "PDF path is required"}
    target = Path(path).expanduser().resolve()
    if _is_blocked(target):
        return {"ok": False, "error": "Blocked path"}
    if not target.is_file():
        return {"ok": False, "error": "PDF not found"}
    text = ""
    try:
        reader = None
        try:
            pypdf = __import__("importlib").import_module("pypdf")
            reader = pypdf.PdfReader(str(target))
        except Exception:
            try:
                py_pdf = __import__("importlib").import_module("PyPDF2")
                reader = py_pdf.PdfReader(str(target))
            except Exception:
                reader = None
        if reader is None:
            raise ImportError("PDF library unavailable")
        for page in reader.pages[:max_pages]:
            try:
                text += (page.extract_text() or "") + "\n"
            except Exception:
                continue
    except Exception:
        try:
            fitz = __import__("importlib").import_module("fitz")
            with fitz.open(str(target)) as document:
                for page in document[:max_pages]:
                    text += page.get_text() + "\n"
        except Exception as exc:
            return {"ok": False, "error": "PDF extraction unavailable"}
    chunk_chars = max(500, min(10000, int(chunk_chars)))
    chunks = [text[index:index + chunk_chars] for index in range(0, len(text), chunk_chars)]
    return {"ok": True, "path": str(target), "text": text[:chunk_chars],
            "chunks": chunks, "chunk_count": len(chunks), "characters": len(text)}
