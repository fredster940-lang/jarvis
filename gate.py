"""Hermes pre_tool_call hook: stops Jarvis faking mouse and keyboard input from scripts."""
import json
import re
import sys

# scripted input lands blind and reports nothing back
BLIND = re.compile(r"pyautogui|pynput|win32api|mouse_event|keybd_event|SendInput|SetCursorPos|SendKeys|PostMessage|AutoHotkey", re.I)

call = json.load(sys.stdin)
tool = call.get("tool_name")
mine = str(call.get("session_id")).startswith("jarvis")
if mine and tool in ("terminal", "execute_code") and BLIND.search(json.dumps(call.get("tool_input"))):
    print(json.dumps({"action": "block", "message": "Not allowed: scripted clicks and typing are blind. Use computer_use. If it cannot do it, say the task was not done."}))
elif mine and tool == "computer_use" and (call.get("tool_input") or {}).get("action") in ("program", "run_steps"):
    # scripted input pressed Enter or Save twice, so only single actions
    print(json.dumps({"action": "block", "message": "Not available. Use single actions. To find a window: action=list_windows, then action=capture with its pid and window_id, then click, type, set_value, key or scroll."}))
else:
    print("{}")
