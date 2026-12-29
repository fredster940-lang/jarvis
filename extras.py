"""Settings, chat history, files-read log, timers and start-with-Windows."""
import json, os, re, sys, threading, time
from pathlib import Path

HERE = Path(__file__).parent
SETTINGS = HERE / "settings.json"
FILES = HERE / "files.json"
STARTUP = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Startup/Jarvis.vbs"
TIMER = re.compile(r"\[\[timer:\s*(\d+)\s*(?:\|\s*(.*?))?\s*\]\]", re.I)
STOP = re.compile(r"^\W*((hey )?jarvis\W+)?(stop|stop talking|quiet|be quiet|shut up|cancel|never ?mind)\W*$", re.I)
_lock = threading.RLock()


def _read(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    temp.replace(path)  # never leaves a half-written file


def settings():
    with _lock:
        return _read(SETTINGS, {})


def save(**changes):
    """Merge into settings.json, so one feature never wipes another's values."""
    with _lock:
        data = {**settings(), **changes}
        _write(SETTINGS, data)
        return data


def split_timers(text):
    """Return (text without timer tags, [(seconds, label)])."""
    found = [(int(s), label or "Timer") for s, label in TIMER.findall(text)]
    return TIMER.sub("", text).strip(), found


def add_timer(seconds, label, now=None):
    with _lock:
        timers = settings().get("timers", [])
        due = (now or time.time()) + max(1, min(int(seconds), 30 * 86400))
        timers.append({"id": time.time_ns() // 1000, "due": due, "label": str(label)[:120] or "Timer"})
        save(timers=sorted(timers, key=lambda t: t["due"]))


def remove_timer(timer_id):
    with _lock:
        save(timers=[t for t in settings().get("timers", []) if t["id"] != timer_id])


def due_timers(now=None):
    """Remove and return the timers that are due, including ones missed while closed."""
    now = now or time.time()
    with _lock:
        timers = settings().get("timers", [])
        due = [t for t in timers if t["due"] <= now]
        if due:
            save(timers=[t for t in timers if t["due"] > now])
        return due


def reads_in(messages):
    """Every file or command a chat looked at, from the tool calls in its history."""
    out = []
    for message in messages:
        for index, tool in enumerate(message.get("tool_calls") or []):
            function = tool.get("function") or {}
            try:
                args = json.loads(function.get("arguments") or "{}")
            except ValueError:
                continue
            name = function.get("name")
            if name == "terminal":
                how, path = "command", args.get("command")
            elif name in ("read_file", "search_files", "vision_analyze", "skill_view"):
                how = {"read_file": "read", "search_files": "searched", "vision_analyze": "viewed",
                       "skill_view": "skill"}[name]
                path = args.get("path") or args.get("image_url") or args.get("file_path") or args.get("name")
            else:
                continue
            if path:
                out.append({"id": tool.get("id") or f"{message.get('id')}-{index}", "how": how,
                            "path": str(path), "time": message.get("timestamp") or time.time()})
    return out


def log_files(entries):
    """Add new entries to the log (newest last) and return the whole log."""
    with _lock:
        log = _read(FILES, [])
        seen = {e["id"] for e in log}
        new = [e for e in entries if e["id"] not in seen]
        if new:
            log = (log + new)[-2000:]
            _write(FILES, log)
        return log


def clear_files():
    """Empty the list. Ids are kept so old history does not fill it again."""
    with _lock:
        _write(FILES, [{"id": e["id"], "hidden": True} for e in _read(FILES, [])])


def autostart():
    return STARTUP.exists()


def set_autostart(on):
    if not on:
        STARTUP.unlink(missing_ok=True)
        return
    python = Path(sys.executable).with_name("pythonw.exe")
    command = f'"{python}" "{HERE / "jarvis.py"}" --minimised'.replace('"', '""')
    # quitting exits 0 and stays quit; a crash is restarted, 5 times at most so a broken install cannot loop
    STARTUP.write_text('Set sh = CreateObject("WScript.Shell")\n'
                       'For attempt = 1 To 6\n'
                       f'  If sh.Run("{command}", 1, True) = 0 Then Exit For\n'
                       '  WScript.Sleep 10000\n'
                       'Next\n', encoding="utf-16")
