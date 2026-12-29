"""Open an installed app by name: openapp.py "spotify". Never goes to the Microsoft Store."""
import ctypes
import difflib
import json
import os
import re
import subprocess
import sys
import time

ALIASES = {"vscode": "visual studio code", "vs code": "visual studio code", "explorer": "file explorer",
           "files": "file explorer", "word doc": "word", "browser": "google chrome"}


def apps():
    """{name: AppID} of everything in the Start menu, so only installed apps."""
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json"],
                         capture_output=True, encoding="utf-8", timeout=30,
                         creationflags=subprocess.CREATE_NO_WINDOW, check=True).stdout
    found = json.loads(out)
    return {a["Name"]: a["AppID"] for a in (found if isinstance(found, list) else [found])
            if not re.search(r"uninstall|readme|documentation|website|\bhelp\b", a["Name"], re.I)}


def words(text):
    return re.findall(r"[a-z0-9]+", text.lower())


def find(query, names):
    """(best name or None, close names). Unsure means None: a wrong app is worse than asking."""
    query = ALIASES.get(query.lower().strip(), query)
    want = words(query)
    if not want:
        return None, []
    joined = "".join(want)
    tests = (lambda w: "".join(w) == joined,
             lambda w: "".join(w).startswith(joined),
             lambda w: all(x in w for x in want),
             lambda w: "".join(x[0] for x in w) == joined,
             lambda w: len(joined) > 3 and joined in "".join(w))
    for test in tests:
        hits = [n for n in names if test(words(n))]
        if hits:
            return min(hits, key=len), hits
    flat = {"".join(words(n)): n for n in names}
    close = [flat[c] for c in difflib.get_close_matches(joined, flat, 3, 0.6)]
    if close and difflib.SequenceMatcher(None, joined, "".join(words(close[0]))).ratio() >= 0.8:  # typo or mishearing
        return close[0], close
    return None, close


def windows():
    user, titles = ctypes.windll.user32, {}

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def each(handle, _):
        if user.IsWindowVisible(handle) and user.GetWindowTextLengthW(handle):
            text = ctypes.create_unicode_buffer(256)
            user.GetWindowTextW(handle, text, 256)
            titles[handle] = text.value
        return True

    user.EnumWindows(each, 0)
    return titles


def open_app(query):
    """(code, what really happened): 0 open, 1 no such app, 2 launched but unseen."""
    installed = apps()
    name, close = find(query, installed)
    if not name:
        near = f" The closest are {', '.join(close)}." if close else ""
        return 1, f"I could not open {query}, sir: no installed app has that name.{near}"
    before = windows()
    os.startfile("shell:AppsFolder\\" + installed[name])
    titled = lambda t: set(words(name)) <= set(words(t))  # whole words: "ea" is not in "Search"
    for _ in range(16):
        time.sleep(0.5)
        now = windows()
        if any(h not in before or titled(t) for h, t in now.items()):
            return 0, f"{name} is open, sir."
    return 2, f"I launched {name}, sir, but I cannot see its window."


def main(query):
    code, message = open_app(query)
    print(message)
    return code


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(" ".join(sys.argv[1:])))
