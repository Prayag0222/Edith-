def generate_draft(topic: str = "", style: str = "natural", length: str = "medium"):
    topic = str(topic or "").strip()
    if not topic:
        return {"ok": False, "error": "Topic or text is required"}
    style = str(style or "natural").lower()
    length = str(length or "medium").lower()
    sentences = {
        "short": 2,
        "medium": 4,
        "long": 7,
    }.get(length, 4)
    opening = f"{topic}"
    if style == "professional":
        draft = [f"{opening.capitalize()} is worth approaching with a clear purpose and realistic expectations.",
                 "Start by identifying the main point, the audience, and the outcome you want."]
    else:
        draft = [f"Here's a clear way to think about {opening.lower()}.",
                 "The key is to keep the message simple, useful, and grounded in what matters."]
    while len(draft) < sentences:
        draft.append("A practical approach, clear examples, and a direct tone will usually make the result easier to understand.")
    text = " ".join(draft)
    text = text.replace("  ", " ").strip()
    return {"ok": True, "draft": text, "text": text}


def insert_text(text: str = "", paste: bool = True):
    value = str(text or "")
    if not value:
        return {"ok": False, "error": "Text is required"}
    try:
        if paste:
            import importlib
            pyperclip = importlib.import_module("pyperclip")
            pyperclip.copy(value)
            pyautogui = importlib.import_module("pyautogui")
            pyautogui.hotkey("ctrl", "v")
        else:
            import importlib
            pyautogui = importlib.import_module("pyautogui")
            pyautogui.write(value, interval=0.015)
        return {"ok": True, "inserted": True, "characters": len(value)}
    except Exception:
        return {"ok": False, "error": "Text insertion unavailable"}


def paste_text(text: str = ""):
    return insert_text(text=text, paste=True)


def type_text(text: str = ""):
    return insert_text(text=text, paste=False)
