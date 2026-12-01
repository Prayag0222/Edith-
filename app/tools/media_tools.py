import ctypes
import os


def _key(code):
    try:
        if os.name != "nt":
            return {"ok": False, "error": "Media keys require Windows"}
        ctypes.windll.user32.keybd_event(code, 0, 0, 0)
        ctypes.windll.user32.keybd_event(code, 0, 2, 0)
        return {"ok": True}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _toggle(action):
    code = {"play_pause": 0xB3, "next": 0xB0, "previous": 0xB1,
            "stop": 0xB2, "mute": 0xAD,
            "volume_up": 0xAF, "volume_down": 0xAE}.get(action)
    if code is None:
        return {"ok": False, "error": "Unknown media action"}
    return _key(code)


def toggle_playback():
    result = _toggle("play_pause")
    result.update(action="toggle_playback")
    return result


def play():
    result = _toggle("play_pause")
    result.update(action="play")
    return result


def pause():
    result = _toggle("play_pause")
    result.update(action="pause")
    return result


def next_track():
    result = _toggle("next")
    result.update(action="next")
    return result


def previous_track():
    result = _toggle("previous")
    result.update(action="previous")
    return result


def stop():
    result = _toggle("stop")
    result.update(action="stop")
    return result


def mute():
    result = _toggle("mute")
    result.update(action="mute")
    return result


def unmute():
    result = _toggle("mute")
    result.update(action="unmute")
    return result
