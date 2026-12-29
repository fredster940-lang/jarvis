"""Jarvis: a desktop dashboard in front of Hermes.

The page talks to Python through pywebview's bridge, so this app opens no network port
and the Hermes API key never reaches the page.
"""
import base64, hashlib, io, json, random, os, queue, re, subprocess, sys, threading, time
import urllib.parse, urllib.request
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

import ctypes
import alerts, extras, openapp, pc, safety

HERE = Path(__file__).parent
ENV = Path(os.environ["LOCALAPPDATA"]) / "hermes" / ".env"
BASE = "http://127.0.0.1:8642"
VOICE = "bm_george"  # Kokoro, British male; runs on this PC
VOICES = [VOICE, "bm_lewis", "bm_fable", "bm_daniel"]
MODEL = Path(__file__).parent / "voice"
# Ready-made lines, saved as audio so they play the moment they are needed
PHRASES = {
    # spoken while tools run, so long jobs are not silent
    "start": ["Looking into it now, sir.", "Let me investigate, sir.", "Getting to work on it, sir."],
    "fix": ["That did not work, sir. Trying another way.", "I have found a problem, sir. Fixing it now.",
            "A small snag, sir. I have another approach."],
    "progress": ["I am making progress, sir.", "Still on it, sir.", "Next step under way, sir."],
    "think": ["One moment, sir.", "Right away, sir.", "Working on it, sir.", "Certainly, sir.", "Allow me a moment, sir.",
              "Let me look into that, sir.", "On it, sir.", "Bear with me, sir."],
    "wake": ["Yes, sir?", "At your service, sir.", "Listening, sir.", "Sir?", "How may I help, sir?", "Go ahead, sir."],
    "stop": ["Very good, sir.", "As you wish, sir.", "Understood, sir.", "Stopping now, sir.", "Consider it dropped, sir.",
             "Of course, sir."],
    "error": ["My apologies, sir. Something went wrong.", "I'm afraid that didn't work, sir.",
              "We've hit a snag, sir.", "That failed, I'm sorry to say, sir.", "Something is amiss, sir."],
    "approval": ["I need your approval, sir.", "Shall I proceed, sir?", "Your permission is required, sir.",
                 "Please confirm on screen, sir.", "A word before I delete anything, sir."],
    "done": ["Done, sir.", "All finished, sir.", "That's taken care of, sir.", "Task complete, sir.",
             "There you are, sir."],
    "missed": ["I didn't catch that, sir.", "I heard nothing, sir.", "Call me when you're ready, sir.",
               "I'll be here, sir."],
    "timer": ["A reminder, sir.", "Time is up, sir.", "Pardon the interruption, sir."],
    "Good morning": ["Good morning, sir. All systems online.", "Good morning, sir. I trust you slept well.",
                     "Good morning, sir. Ready when you are."],
    "Good afternoon": ["Good afternoon, sir. All systems online.", "Good afternoon, sir. How may I assist?",
                       "Good afternoon, sir. Ready when you are."],
    "Good evening": ["Good evening, sir. All systems online.", "Good evening, sir. Working late, I see.",
                     "Good evening, sir. Ready when you are."],
}
CACHE = HERE / "phrases"
# our own "wake" reply, heard by the mic
ECHO = re.compile(r"^\W*(" + "|".join(r"\W+".join(re.findall(r"[\w']+", t)) for t in PHRASES["wake"]) + r")\b\W*", re.I)
HOTKEY = "<ctrl>+<alt>+j"
PANIC = "<ctrl>+<alt>+k"  # stop everything, even while it has the mouse
RATE, FRAME = 16000, 1280  # 80 ms, the frame openWakeWord expects
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
# a reply that only says what it is about to do: the small model sometimes stops there
PROMISE = re.compile(r"(?:I shall|I will|I'll|Let me|Allow me to) (?:now )?(?:locate|find|select|click|open|type|press|tick|search|scroll)\b[^.!?\n]*[.!]?", re.I)
NOW = "Do it now: call the tool in this reply. Do not announce it first."
# a "done" after screen work is not believed until a fresh look at the screen
DOES = re.compile(r"\b(?:search|type|click|press|select|tick|scroll)\b", re.I)
CHECK = ("Check your last task before reporting it. The user asked: %s\nCapture that window now with computer_use. "
         "Do not click or type. In one or two short sentences say what you actually see there. "
         "If the result asked for is not clearly visible, start with: That did not work, sir.")
UNSURE = "I couldn't confirm that worked, sir. Please check the screen."


# searching inside an app needs no AI: appsearch.ps1 types it and reads the box back
APPS = r"ea|steam|spotify"
SEARCH = re.compile(rf"(?:(?:can you |please )?(?P<open>open) (?P<first>{APPS})(?: app)? and )?(?:search|type)(?: up)?(?: for)?"
                    rf" (?P<term>.+?)(?: (?:on|in) (?:the )?(?P<then>{APPS})(?: app)?)?(?: (?:on|in) the search (?:bar|box))?"
                    r"(?: please)?[.!?]?", re.I)
ELSEWHERE = re.compile(r"\b(?:web|google|youtube|internet|online|file|files|folder|computer|pc)\b", re.I)


def app_search(text, last):
    """(app, words, open it first) for "search X" in an app, else None. `last` is the app searched before."""
    found = SEARCH.fullmatch(text.strip())
    # "search X" alone only means the app just searched; "type X" alone never does
    bare = found and not ELSEWHERE.search(text) and (text.lower().startswith("search") or " the search " in text.lower())
    app = found and (found["first"] or found["then"] or (bare and last))
    return (app.lower(), found["term"], bool(found["open"])) if app else None


def recent_app(saved):
    """The app searched in the last few minutes, so "search X" days later is not sent to it."""
    return saved.get("app") if time.time() - saved.get("app_at", 0) < 300 else None


def search_in(app, words):
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "appsearch.ps1")
    try:
        done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script,
                               "-App", app, "-Text", words], capture_output=True, text=True, timeout=60,
                              creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as error:
        return f"That did not work, sir: {error}"
    name = "EA" if app == "ea" else app.title()
    if done.returncode or done.stdout.strip().splitlines()[-1:] != ["ok"]:
        why = done.stdout.strip().splitlines()
        return f"That did not work, sir: {why[-1] if why else 'the search script failed'}."
    return f"I searched {name} for {words}, sir."


# a reply that says something was done, or is about to be
CLAIM = re.compile(r"\bI(?:'ve| have| am|'m| shall| will|'ll)? (?:now |just |already |also )?"
                   r"(?:open(?:ed|ing)?|launch(?:ed|ing)?|search(?:ed|ing)?|typ(?:ed|ing)|click(?:ed|ing)?|press(?:ed|ing)?|clos(?:ed|ing)"
                   r"|creat(?:ed|ing)|saved|saving|moved|moving|renam(?:ed|ing)|sent|sending|start(?:ed|ing)|play(?:ed|ing)|install(?:ed|ing)"
                   r"|brought|found|locate)\b"
                   r"|\bI (?:shall|will) (?:now )?(?:locate|use|find)\b", re.I)
# tasks where nothing is spoken until the claim has been checked against the tool calls
ACT = re.compile(r"\b(?:open|launch|start|close|find|play|create|make|save|move|rename|send|install)\b", re.I)
LOOKING = {"read_file", "search_files", "web_search", "web_extract", "tool_search", "tool_describe", "session_search"}
NOT_DONE = "I did not actually do that, sir. No action succeeded."
PROVE = ("No tool call of yours succeeded, so nothing was done. Do the task now with a tool: %s\n"
         "If you cannot, say plainly that you could not and why.")


def succeeded(result):
    try:
        data = json.loads(result)
        return not (data.get("ok") is False or data.get("error") or data.get("exit_code"))
    except (ValueError, AttributeError):
        return not re.search(r"does not exist|blocked|^error", result[:300], re.I)


def empty_code(args):
    """The local model sometimes "runs" nothing but a comment, and it reports success."""
    return "code" in args and not re.sub(r"(?m)^\s*(#|//).*$", "", str(args["code"])).strip()


def unbacked(reply, messages):
    """True when the reply claims an action but no tool call that changes anything succeeded."""
    # shortcut: any successful command backs any claim; match claim to tool if that slips through
    claims = [found.group() for found in CLAIM.finditer(reply)]
    if not claims:
        return False
    worked = [(name, args) for name, args, result in calls(messages) if succeeded(result) and not empty_code(args)]
    acted = any(name not in LOOKING and args.get("action") not in ("capture", "list_windows", "list_apps")
                for name, args in worked)
    looked_up = any(name in LOOKING for name, _ in worked)
    # a lookup backs "searched" or "found", never "opened" or "typed"
    return not (acted or looked_up and all(re.search(r"search|found|locate", c, re.I) for c in claims))


def calls(messages):
    """(tool name, arguments, result) for every tool call in these chat messages."""
    results = {m.get("tool_call_id"): str(m.get("content") or "") for m in messages if m.get("role") == "tool"}
    for message in messages:
        for one in message.get("tool_calls") or []:
            try:
                args = json.loads(one["function"]["arguments"] or "{}")
            except ValueError:
                args = {}
            result = results.get(one.get("id"), "")
            if one["function"]["name"] == "tool_call":  # Hermes wraps some calls in this
                for inner in args.get("calls") or []:
                    yield inner.get("name", ""), inner.get("arguments") or {}, result
            else:
                yield one["function"]["name"], args, result


def needs_check(text, messages):
    names = [name for name, _, _ in calls(messages)]
    if "computer_use" in names:
        return True
    return bool(DOES.search(text)) and not any(name.startswith("web_") for name in names)


TOO_LONG = "That took over five minutes, so I stopped it, sir. The free AI may be out of requests."


def friendly(error):
    if re.search(r"429|rate limit|quota", str(error), re.I):
        return "I'm out of free AI requests for now, sir. Simple commands like open, search, click and type still work."
    return str(error)


def looked(messages):
    return any(name == "computer_use" and args.get("action") == "capture"
               and result and not re.search(r'"ok": ?false|"error"|does not exist|[Bb]locked', result[:300])
               for name, args, result in calls(messages))
INSTRUCTIONS = (
    "You are Jarvis, living on the user's Windows PC, shown in a dashboard that reads replies aloud. "
    "Speak like a composed British butler: address the user as sir, be precise, with a little dry wit. "
    "Never open with filler such as 'one moment' or 'certainly'; that is already said for you. "
    "Be brief. Do simple things yourself. For hard work (code, research, planning, long analysis) "
    "or when the user says 'use the smart model', ask a stronger helper model with the terminal: "
    "hermes -z \"<the whole task with all context>\" --provider gemini -m gemini-3.5-flash -t web "
    "(if it fails, retry once with --provider openrouter -m z-ai/glm-5.3:free). Keep -t web. "
    "Check its answer, then act yourself. Do not use delegate_task. "
    "Be quick: use the terminal for finding and reading files; search_files and execute_code take "
    "half a minute, so avoid them. When the user states a lasting preference, fact or "
    "correction about themselves or this PC, save it with your memory tool without being asked. To open an app, never run anything yourself: end the reply with [[app: app name]] on its own line "
    "and do not say it is open; the dashboard opens it and reports the result. "
    "Use your tools for sites and files. To display a web page, image or text file "
    "inside the dashboard, put [[show: full URL or file path]] on its own line. "
    "Your reactor can turn red with anger: only if you are insulted, something failed, or the user asks "
    "to see you angry, end the reply with [[mood: angry]]. "
    "For a timer or reminder, end the reply with [[timer: seconds | short label]]; work out the seconds yourself. "
    "You can see the screen and use the mouse and keyboard with your computer_use tool. Never click or type "
    "in the Jarvis window itself. Anything inside another app (clicking, typing, searching, menus) must be "
    "done with computer_use, never with execute_code, SendKeys or terminal scripts. If the app is not open, "
    "start it with the terminal, using exactly this command and nothing else (this is the one time you "
    f"launch it yourself): \"{Path(sys.executable).with_name('python.exe').as_posix()}\" "
    f"\"{(Path(__file__).parent / 'openapp.py').as_posix()}\" \"app name\". Never write an AppsFolder id or "
    "start command yourself, not even one you used before. Then capture with app set to "
    "its name, or with pid and window_id from action='list_windows' (never leave the target out, or you "
    "capture the Jarvis window; never use list_apps, it is huge and slow). Then use single actions only, "
    "never program or run_steps: click by element number, set_value or click then type into boxes, key for "
    "Enter. Put capture_after=true on an action instead of capturing separately. Element numbers change "
    "after each capture, so take them from the newest one. A key press goes to whatever has focus, so "
    "always click the box by element right before pressing Enter or a shortcut. Clicking a list row by element "
    "can select it without the app noticing: scroll with element= the list and amount= about how many rows "
    "down it is, capture, repeat until the row has bounds, then click it by coordinate "
    "(its bounds are already desktop coordinates). Use only the bounds printed on the row with the exact name "
    "you want; if that row has none, it is not showing yet, so scroll further. Never repeat input that already "
    "worked. Work silently between calls to be fast. Only say it is done "
    "when the capture shows it. To delete a file or folder, never run a delete command: end the reply with "
    "[[delete: full path]]: the dashboard asks the user, then moves it to a backup, so do not ask yourself "
    "and do not say it is already deleted. Do everything else straight away without asking. Your words are spoken as you write them, so on any "
    "task that needs tools, talk while you work: before each tool call write one short sentence saying "
    "what you are about to do, and after it what you found, for example 'I have found the problem, sir.' "
    "Never end your reply on an announcement: make the tool call in that same reply. Screen work is the "
    "exception: there say nothing until it is finished. "
    "If something fails, never just report it and stop: say in a sentence how you will fix it, then do it, "
    "trying another way up to three times. Give up only if every way fails or it needs the user, and then "
    "say exactly what you need from them."
)
INSTRUCTIONS += (" If opening an app answers that no installed app has that name, tell the user that at once and stop: "
                 "never search the disk for it.")
BRIEF = re.compile(r"^\W*(brief me|(give me )?(my |the )?(daily )?briefing)( please)?\W*$", re.I)
SKY = {0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "overcast", 45: "foggy", 48: "foggy",
       51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 61: "light rain", 63: "rain", 65: "heavy rain",
       71: "light snow", 73: "snow", 75: "heavy snow", 80: "showers", 81: "showers", 82: "heavy showers",
       95: "thunderstorms", 96: "thunderstorms", 99: "thunderstorms"}
SHOW = re.compile(r"\[\[show:\s*(.+?)\s*\]\]", re.I)


APP = re.compile(r"\[\[app:\s*(.+?)\s*\]\]", re.I)
# a plain "open X" is done here, without asking the model
OPEN = re.compile(r"\W*(?:(?:hey )?jarvis\W+)?(?:(?:can|could) you )?(?:please )?(?:open|launch|start)(?: up)? "
                  r"(?:the |my )?(.+?)(?: app)?(?: for me)?(?: please)?\W*", re.I)


RETRY = ("Opening failed: %s Do not stop there. In one short sentence say how you will fix it, then do it: "
         "use the terminal to find the program (Start menu, Program Files, AppData, Steam or Epic libraries) "
         "and start it once, or try the likely correct name. Only say it is open after checking that its "
         "window or process exists. If it is not installed, say so and offer the official download page.")


def split_shows(text):
    """Return (text without show tags, list of targets)."""
    return APP.sub("", SHOW.sub("", text)).strip(), SHOW.findall(text)


MOOD = re.compile(r"\[\[mood:\s*(\w+)\s*\]\]", re.I)


def split_mood(text):
    """Return (text without mood tags, last mood or None)."""
    found = MOOD.findall(text)
    return MOOD.sub("", text).strip(), found[-1].lower() if found else None


def speakable(text, limit=400):
    """Plain sentences for TTS; long answers are cut at a sentence end."""
    text = re.sub(r"```.*?```", " code in the chat. ", text, flags=re.S)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"https?://\S+", "a link", text)
    text = " ".join(re.sub(r"[*_#`>|]", "", text).split())
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
    return (cut[: end + 1] if end > 0 else cut) + " The rest is in the chat."


_kokoro, _tts = None, threading.Lock()


class Voice:
    """Hands a reply to TTS sentence by sentence while it is still being written."""

    def __init__(self, say, limit=900):
        self.say, self.left, self.pos = say, limit, 0

    def feed(self, text, final=False, paused=False):
        """paused: no new text for a moment, so a full stop at the very end really is one."""
        stop = r"[.!?](?=\s|$)|\n" if paused else r"[.!?](?=\s)|\n"
        end = len(text) if final else max((m.end() for m in re.finditer(stop, text)), default=0)
        if end <= self.pos or self.left <= 0:
            return
        chunk = text[self.pos:end]
        if not final and (chunk.count("```") % 2 or chunk.count("[[") > chunk.count("]]")):
            return  # half a code block or tag: wait for the rest
        self.pos = end
        chunk = safety.split_deletes(extras.split_timers(split_shows(split_mood(chunk)[0])[0])[0])[0]
        words = speakable(chunk, self.left)
        if words:
            self.left = 0 if words.endswith("The rest is in the chat.") else self.left - len(words)
            self.say(words)


class Endpoint:
    """Decides when a spoken request has ended. feed() returns None, 'done' or 'nothing'."""

    def __init__(self, floor):
        self.threshold = max(300.0, floor * 3)
        self.frames = self.quiet = 0
        self.spoke = False

    def feed(self, rms):
        self.frames += 1
        if rms > self.threshold:
            self.spoke, self.quiet = True, 0
        else:
            self.quiet += 1
        if self.spoke and (self.quiet >= 9 or self.frames >= 250):  # 0.7 s silence or 20 s
            return "done"
        if not self.spoke and self.frames >= 75:  # 6 s of nothing
            return "nothing"
        return None


def greeting(hour):
    return "Good morning" if 4 <= hour < 12 else "Good afternoon" if 12 <= hour < 18 else "Good evening"


def briefing(now, weather, stats):
    parts = [f"{greeting(now.tm_hour)}, sir. It is {time.strftime('%H:%M', now)} on {time.strftime('%A', now)} {now.tm_mday} {time.strftime('%B', now)}."]
    if weather:
        parts.append(f"In {weather['city']} it is {weather['temp']} degrees and {weather['sky']}.")
    else:
        parts.append("I have no weather yet. Set your city on the left.")
    high = [f"{name} is at {round(value)} percent" for name, value in stats.items() if value >= 90]
    parts.append("Attention: " + ", ".join(high) + "." if high else "Your PC is running normally.")
    return " ".join(parts)


def get_json(url):
    with urllib.request.urlopen(url, timeout=8) as res:
        return json.load(res)


def find_city(name):
    query = urllib.parse.urlencode({"name": name, "count": 1})
    hit = get_json("https://geocoding-api.open-meteo.com/v1/search?" + query).get("results")
    return hit and {"city": hit[0]["name"], "lat": hit[0]["latitude"], "lon": hit[0]["longitude"]}


def fish():
    """(key, voice id) for Fish Audio, or None: then Kokoro speaks."""
    values = dict(os.environ)
    if ENV.exists():
        for line in ENV.read_text(encoding="utf-8").splitlines():
            name, _, value = line.partition("=")
            if name.startswith("FISH_"):
                values[name] = value.strip().strip("\"'")
    key, voice = values.get("FISH_API_KEY"), extras.settings().get("fish_voice") or values.get("FISH_VOICE_ID")
    found = re.search(r"[0-9a-f]{32}", voice or "")  # people paste the whole page link
    voice = found.group() if found else voice
    return (key, voice) if key and voice else None


FISH_MODELS = ["s2.1-pro-free", "s3-pro-free"]  # free ones only; the last that worked goes first
_fish_retry = 0.0  # after every model fails, leave Fish alone until this time


def fish_speech(text, key, voice, speed):
    global _fish_retry
    if time.time() < _fish_retry:
        raise OSError("Fish Audio is resting after a failure")
    body = {"text": text, "reference_id": voice, "format": "mp3", "latency": "balanced"}
    if speed:  # the free model rejects any speed setting
        body["prosody"] = {"speed": 1 + speed / 100}
    chosen = extras.settings().get("fish_model")
    for model in dict.fromkeys([chosen] * bool(chosen) + FISH_MODELS):
        req = urllib.request.Request(
            "https://api.fish.audio/v1/tts", json.dumps(body).encode(),
            {"Authorization": "Bearer " + key, "Content-Type": "application/json", "model": model})
        try:
            with urllib.request.urlopen(req, timeout=8) as reply:
                audio = reply.read()
        except OSError as error:
            last = error
            continue
        if model in FISH_MODELS:
            FISH_MODELS.remove(model)
            FISH_MODELS.insert(0, model)
        return audio
    _fish_retry = time.time() + 300
    raise last


def api_key():
    for line in ENV.read_text(encoding="utf-8").splitlines():
        if line.startswith("API_SERVER_KEY="):
            return line.split("=", 1)[1].strip()
    raise RuntimeError("No API_SERVER_KEY. Run: python enable_api.py")


def call(path, body=None, timeout=30):
    req = urllib.request.Request(
        BASE + path,
        json.dumps(body).encode() if body is not None else None,
        {"Authorization": "Bearer " + api_key(), "Content-Type": "application/json"},
    )
    return urllib.request.urlopen(req, timeout=timeout)


_gateway = threading.Lock()


def ensure_gateway():
    with _gateway:  # startup calls this twice at once; only one may launch Hermes
        _ensure_gateway()


def _ensure_gateway():
    try:
        call("/v1/capabilities", timeout=3).close()
        return
    except OSError:
        subprocess.Popen(["hermes", "gateway", "run"], creationflags=NO_WINDOW,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(60):
        time.sleep(1)
        try:
            call("/v1/capabilities", timeout=3).close()
            return
        except OSError:
            pass
    raise RuntimeError("Hermes did not start. Run `hermes gateway run` to see why.")


def can_frame(url):
    """False when the site forbids being shown inside another page."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as res:
            policy = (res.headers.get("Content-Security-Policy") or "").lower()
            return not res.headers.get("X-Frame-Options") and "frame-ancestors" not in policy
    except (OSError, ValueError):
        return False


def show_item(target):
    """Turn a URL or path into something the panel can display, or open it outside."""
    if re.match(r"https?://", target, re.I):
        if can_frame(target):
            return {"kind": "url", "src": target}
        os.startfile(target)
        return {"kind": "note", "text": f"{target}\nThis site can't be shown here, so I opened it in your browser."}
    path = Path(os.path.expandvars(target)).expanduser()
    if not path.is_file():
        return {"kind": "note", "text": f"Not found: {path}"}
    ext = path.suffix.lower().lstrip(".")
    if ext in ("png", "jpg", "jpeg", "gif", "webp", "bmp") and path.stat().st_size < 15_000_000:
        mime = "jpeg" if ext == "jpg" else ext
        return {"kind": "image", "src": f"data:image/{mime};base64," + base64.b64encode(path.read_bytes()).decode()}
    if ext in ("txt", "md", "json", "log", "csv", "py", "lua", "js", "html", "css", "yaml", "yml", "ini"):
        with path.open(encoding="utf-8", errors="replace") as f:
            return {"kind": "note", "text": f.read(100_000)}
    # Anything else is only revealed, never launched: opening a .bat or .exe would run it.
    subprocess.Popen(["explorer", "/select,", str(path)])
    return {"kind": "note", "text": f"{path}\nShown in File Explorer."}


class Api:
    """Methods without a leading underscore are callable from the page."""

    def __init__(self):
        self._window = None
        self._session = extras.settings().get("session") or f"jarvis-{int(time.time())}"
        extras.save(session=self._session)  # the same chat carries on after a restart
        self._jobs = []
        self._approve_all = False  # never saved: every start begins with it off
        self._deletes = {}  # delete requests waiting for a click
        self._whisper = None
        self._careful = False  # this turn carries clipboard or screen text
        self._named = False  # its own speech said "Jarvis", which would wake it
        self._mic = True
        self._started = False
        self._run = None
        self._busy = threading.Lock()
        self._listen = threading.Event()
        self._speaking = False
        self._voice = 0  # bumped to drop speech that is no longer wanted
        self._speech = queue.Queue()
        self._pool = ThreadPoolExecutor(3)  # later sentences are made while earlier ones play
        threading.Thread(target=self._speak, daemon=True).start()
        self._weather = None
        self._frames = queue.Queue()
        self._buttons = json.loads((HERE / "buttons.json").read_text(encoding="utf-8"))

    def _ui(self, kind, **data):
        if self._window:
            self._window.evaluate_js(f"ui({json.dumps({'kind': kind, **data})})")

    # ---- chat
    def send(self, text):
        text = (text or "").strip()
        if BRIEF.match(text):
            return self.brief()
        if not text:
            return False
        if not self._busy.acquire(blocking=False):
            self.stop()  # a new request interrupts the one in hand
            if not self._busy.acquire(timeout=8):
                return False
        self._hush()  # a new request cuts off playback
        threading.Thread(target=self._turn, args=(text,), daemon=True).start()
        return True

    def _turn(self, text):
        token, started = self._voice, time.time()
        voice = Voice(lambda words: self._say(words, token))
        # only if the answer is slow to start, so quick ones are not held up
        filler = threading.Timer(0.9, self._clip, ("think", token))
        voice.say = lambda words: (filler.cancel(), self._say(words, token))
        try:
            self._ui("user", text=text)
            filler.start()
            self._ui("state", state="thinking")
            found = app_search(text, recent_app(extras.settings()))
            if found:
                filler.cancel()
                app, words, first = found
                code, message = openapp.open_app(app) if first else (0, "")
                if not code:
                    extras.save(app=app, app_at=time.time())
                    message = search_in(app, words)
                voice.feed(message, final=True)
                self._show_text(message)
                return
            instant = pc.handle(text)
            if instant:
                filler.cancel()
                voice.feed(instant, final=True)
                self._show_text(instant)
                self._ui("timers", items=self.timers())
                return
            prompt = text
            self._careful = False
            look = pc.ask(text)
            if look:
                prompt, reply = look
                if reply:
                    filler.cancel()
                    voice.feed(reply, final=True)
                    self._show_text(reply)
                    return
                self._careful = True  # outside text is in the prompt: nothing gets approved or launched
            asked = OPEN.fullmatch(text)
            if asked and openapp.find(asked[1], openapp.apps())[0]:  # files and sites go to the model
                code, message = openapp.open_app(asked[1])
                filler.cancel()
                voice.feed(message, final=True)
                self._show_text(message)
                if not code:
                    return
                prompt, voice = RETRY % message, Voice(voice.say)
            ensure_gateway()
            checking = False
            start = len(self._messages())
            for attempt in range(3):  # one go at fixing a failed launch, one look at the screen
                before = len(self._messages())
                self._held = checking or bool(DOES.search(text) or ACT.search(text))  # nothing is spoken until it is checked
                body = {"input": prompt, "session_id": self._session, "instructions": INSTRUCTIONS}
                self._run = json.load(call("/v1/runs", body))["run_id"]
                if token != self._voice:  # stopped before Hermes had even started
                    call(f"/v1/runs/{self._run}/stop", {}).close()
                reply = self._follow(self._run, voice)
                reply, mood = split_mood(reply)
                names = APP.findall(reply)
                clean, shows = split_shows(reply)
                clean, deletes = safety.split_deletes(clean)
                if self._careful:
                    names, shows, deletes, clean = [], [], [], extras.split_timers(clean)[0]
                for path in deletes if token == self._voice else []:
                    self._delete(path)
                clean, timers = extras.split_timers(clean)
                for seconds, label in timers:
                    extras.add_timer(seconds, label)
                if timers:
                    self._ui("timers", items=self.timers())
                new = self._messages()[before:]
                if checking and not looked(new):
                    clean = UNSURE
                fake = not (names or shows or deletes or timers) and unbacked(clean, self._messages()[start:])
                if fake and not (attempt or self._careful) and token == self._voice:
                    prompt, voice = PROVE % text, Voice(voice.say)
                    continue
                if fake:
                    clean = NOT_DONE
                    if voice.pos:  # the claim was already spoken
                        self._say(clean, token)
                check = not (checking or self._careful) and token == self._voice and needs_check(text, new)
                self._ui("mood", name=mood or "calm")  # the page only knows angry
                for target in shows[:3]:
                    self._show(target)
                if not check and not voice.pos:
                    filler.cancel()
                    if clean or (not names and not self._clip("done", token)):
                        voice.feed(clean or ("" if names else "Done."), final=True)
                results = [openapp.open_app(n) for n in names[:3]] if token == self._voice else []
                opened = [message for _, message in results]
                for message in opened:
                    self._say(message, token)
                if check:
                    prompt, voice, checking = CHECK % text, Voice(voice.say), True
                    continue
                self._show_text(" ".join([clean, *opened]).strip() or "Done.")
                failed = " ".join(message for code, message in results if code)
                idle = not (names or shows or deletes or timers or self._careful) and PROMISE.fullmatch(clean.strip())
                if checking or not (failed or idle) or attempt or token != self._voice:
                    break
                if failed:
                    self._clip("fix", token)
                prompt, voice = RETRY % failed if failed else NOW, Voice(voice.say)
        except Exception as error:  # shown to the user; the app must stay usable
            if token == self._voice:  # a run you stopped is not a failure
                self._ui("error", text=str(error))
                self._ui("mood", name="angry")
                filler.cancel()
                self._clip("error", token)
                self._end_speech()
                self._ui("state", state="idle")  # a stopped turn must not overwrite "listening"
        finally:
            filler.cancel()
            self._run = None
            if self._approve_all:  # one click covers one task only
                self.approve_all(False)
            if os.path.exists(pc.SHOT):
                os.remove(pc.SHOT)  # screenshots are not kept
            self._busy.release()
            self._log_files()

    def _follow(self, run_id, voice):
        streamed, pause = "", threading.Timer(0, lambda: None)
        said, quiet_since, narrated = 0, 0.0, False  # said: how much of the reply was out at the last tool

        def narrate(kind):  # only when the model has not said anything itself, and not too often
            nonlocal quiet_since, narrated
            if len(streamed) == said and time.time() - quiet_since > (2 if kind == "fix" else 8):
                if self._clip(kind):
                    quiet_since, narrated = time.time(), True

        def settle():  # call before feeding the voice from this thread
            pause.cancel()
            if pause.ident:
                pause.join()

        late = threading.Event()

        def give_up():  # out of free requests can otherwise sit silent for twenty minutes
            late.set()
            try:
                call(f"/v1/runs/{run_id}/stop", {}).close()
            except OSError:
                pass

        deadline = threading.Timer(300, give_up)
        deadline.daemon = True
        deadline.start()
        with call(f"/v1/runs/{run_id}/events", timeout=900) as events:
            for raw in events:
                if not raw.startswith(b"data:"):
                    continue
                event = json.loads(raw[5:])
                name = event.get("event", "")
                if name == "message.delta":
                    streamed += event.get("delta", "")
                    settle()
                    if self._held:
                        continue
                    voice.feed(streamed)
                    # Hermes can report "completed" seconds after the last word, so don't wait for it
                    pause = threading.Timer(0.25, voice.feed, (streamed,), {"paused": True})
                    pause.start()
                elif name == "tool.started":
                    self._held = self._held or event.get("tool") == "computer_use"
                    if streamed and not streamed[-1].isspace() and not self._held:  # speak what was said before the tool runs
                        streamed += "\n"
                        settle()
                        voice.feed(streamed)
                    self._ui("tool", text=f"{event.get('tool')}: {event.get('preview', '')}")
                    narrate("progress" if narrated else "start")
                    said = len(streamed)
                elif name == "tool.completed":
                    if event.get("error"):
                        narrate("fix")
                    threading.Thread(target=self._log_files, daemon=True).start()
                elif name == "approval.request":
                    if self._auto_approve(event):
                        continue
                    self._ui("approval", id=event["prompt_id"], gen=event["execution_generation"],
                             text=f"{event.get('description', '')}\n{event.get('command', '')}")
                    self._clip("approval")
                    self._end_speech()
                elif name == "clarify.request":
                    self._ui("clarify", id=event["prompt_id"], gen=event["execution_generation"],
                             text=event.get("question", "Jarvis has a question."))
                elif name == "run.completed":
                    if streamed and not self._held:
                        settle()
                        voice.feed(streamed, final=True)
                    deadline.cancel()
                    return event.get("output") or streamed
                elif name in ("run.failed", "run.cancelled", "run.interrupted"):
                    deadline.cancel()
                    raise RuntimeError(TOO_LONG if late.is_set() else friendly(event.get("error") or name))
        raise RuntimeError("Lost the connection to Hermes.")

    def _back_up(self, path, remove):
        try:
            safety.backup(path, remove)
        except (OSError, ValueError) as error:
            self._ui("error", text=str(error))
            return False
        self._ui("backups", items=safety.entries())
        self._ui("alarm", text=f"{'Deleted' if remove else 'Backed up'}: {path}. The backup goes in 36 hours "
                               "unless you delete or restore it sooner.", tab="backuptab")
        return True

    def _auto_approve(self, event):
        """Only deletions ask. "Approve all" also lets through a delete that can be backed up first."""
        if self._careful:
            return False
        command = event.get("command", "")
        what = command or event.get("description", "")
        if safety.deletes(f"{command}\n{event.get('description', '')}"):
            paths = safety.plan(command) if self._approve_all and command else None
            if paths is None or not all(self._back_up(p, remove=False) for p in paths):
                return False
        self.approve(event["prompt_id"], event["execution_generation"], True)
        self._ui("tool", text=f"Approved automatically: {what}")
        return True

    def approve_all(self, on):
        self._approve_all = on is True
        self._ui("approve_all", on=self._approve_all)

    def panic(self):
        self.approve_all(False)
        self.stop()
        self._ui("state", state="idle")

    def backups(self):
        return safety.entries()

    def restore(self, backup_id):
        try:
            path = safety.restore(backup_id)
        except OSError as error:
            self._ui("error", text=str(error))
        else:
            if path:
                self._ui("tool", text=f"Restored: {path}")
        return safety.entries()

    def forget(self, backup_id):
        safety.purge(backup_id)
        return safety.entries()

    def _delete(self, path):
        """A [[delete:]] tag waits for a click, unless "Approve all" is on."""
        if self._approve_all:
            return self._back_up(path, remove=True)
        key = f"delete-{time.time_ns()}"
        self._deletes[key] = path
        self._ui("approval", id=key, gen=0, text=f"Delete {path}")
        self._clip("approval")

    def approve(self, prompt_id, generation, allow):
        path = self._deletes.pop(prompt_id, None)
        if path:
            if allow is True:
                self._back_up(path, remove=True)
        elif self._run:
            call(f"/v1/runs/{self._run}/approval", {
                "request_id": prompt_id, "execution_generation": generation,
                "choice": "once" if allow is True else "deny"}).close()

    def answer(self, prompt_id, generation, text):
        if self._run:
            call(f"/v1/runs/{self._run}/clarify", {
                "request_id": prompt_id, "execution_generation": generation, "answer": text}).close()

    def stop(self):
        self._hush()
        if self._run:
            try:
                call(f"/v1/runs/{self._run}/stop", {}).close()
            except OSError:
                pass  # it had already finished

    # ---- weather and briefing
    def weather(self):
        """Current weather for the saved city, cached for 10 minutes; None if unset or offline."""
        if self._weather and time.time() - self._weather[0] < 600:
            return self._weather[1]
        try:
            city = extras.settings()
            query = urllib.parse.urlencode({"latitude": city["lat"], "longitude": city["lon"],
                                            "current": "temperature_2m,weather_code", "timezone": "auto"})
            now = get_json("https://api.open-meteo.com/v1/forecast?" + query)["current"]
            data = {"city": city["city"], "temp": round(now["temperature_2m"]),
                    "sky": SKY.get(now["weather_code"], "unsettled")}
        except (OSError, ValueError, KeyError):
            return None
        self._weather = (time.time(), data)
        return data

    def set_city(self, name):
        try:
            city = find_city((name or "").strip())
        except (OSError, ValueError):
            return False
        if not city:
            return False
        extras.save(**city)
        self._weather = None
        return True

    def brief(self):
        if not self._busy.acquire(blocking=False):
            return False
        self._hush()

        def work():
            try:
                self._ui("state", state="thinking")
                text = briefing(time.localtime(), self.weather(), self.stats())
                for sentence in re.split(r"(?<=[.!?])\s+", text):
                    self._say(sentence)
                self._show_text(text)
            finally:
                self._busy.release()

        threading.Thread(target=work, daemon=True).start()
        return True

    # ---- voice
    def _hush(self):
        self._voice += 1
        self._speaking = self._named = False
        for job in self._jobs:  # don't let dropped sentences hold up the next reply
            job.cancel()
        self._jobs = []

    def _say(self, text, token=None):
        token = self._voice if token is None else token
        if token != self._voice or extras.settings().get("muted"):
            return
        self._named = self._named or "jarvis" in text.lower()
        job = self._pool.submit(self._synthesize, text)
        self._jobs = [j for j in self._jobs if not j.done()] + [job]
        self._speech.put((token, text, job))

    def _show_text(self, text):
        """The full reply, queued so it never appears ahead of the voice."""
        self._speech.put((None, None, text))

    def _end_speech(self):
        """Tells the page no more audio is coming for now."""
        self._speech.put((None, None, None))

    def _speak(self):
        """One thread, so sentences reach the page in the order they were written."""
        while True:
            token, words, job = self._speech.get()
            if words is None:
                if job is None:
                    self._ui("end")
                else:
                    self._ui("reply", text=job)
                continue
            if token != self._voice:
                continue
            try:
                src = job.result()
            except Exception as error:  # the text still arrives with the full reply
                if token == self._voice:
                    self._ui("tool", text=f"Voice skipped a sentence: {type(error).__name__}")
                continue
            if token != self._voice:
                continue
            self._speaking = True
            self._ui("audio", src=src, text=words)

    def _clip(self, kind, token=None):
        """Play a ready-made line now; skipped if its audio has not been made yet."""
        token = self._voice if token is None else token
        options = extras.settings()
        if token != self._voice or options.get("muted"):
            return
        ready = [f for f in (self._cached(t) for t in PHRASES[kind]) if f.exists()]
        if ready:
            job = Future()
            job.set_result("data:audio/wav;base64," + base64.b64encode(random.choice(ready).read_bytes()).decode())
            self._speech.put((token, "", job))
            return True

    def _cached(self, text):
        options = extras.settings()
        key = f"{(fish() or ('', ''))[1]}|{options.get('voice', VOICE)}|{options.get('speed', 0)}|{text}"
        return CACHE / (hashlib.md5(key.encode()).hexdigest() + ".wav")

    def _prepare(self):
        """Make any missing ready-made lines in the background."""
        CACHE.mkdir(exist_ok=True)
        try:
            self._synthesize("Ready.")  # load the model now, not on the first reply
        except Exception as error:
            self._ui("error", text=f"Voice unavailable: {error}")
        for text in (t for lines in PHRASES.values() for t in lines):
            path = self._cached(text)
            if not path.exists():
                try:
                    data = self._synthesize(text, fallback=False)
                    path.write_bytes(base64.b64decode(data.split(",", 1)[1]))
                except Exception:
                    pass  # offline: tried again next time

    def _synthesize(self, text, fallback=True):
        keys = fish()
        if keys:
            try:
                audio = fish_speech(text, *keys, int(extras.settings().get("speed", 0)))
                return "data:audio/mpeg;base64," + base64.b64encode(audio).decode()
            except Exception as error:
                if not fallback:
                    raise
                if hasattr(self, "_window") and "resting" not in str(error):  # say it once
                    self._ui("tool", text=f"Fish Audio failed ({error}); using the local voice")
        import soundfile
        from kokoro_onnx import Kokoro

        options = extras.settings()
        voice = options.get("voice") if options.get("voice") in VOICES else VOICE
        with _tts:  # one model, loaded on first use; its phonemizer is not thread safe
            global _kokoro
            _kokoro = _kokoro or Kokoro(str(MODEL / "kokoro-v1.0.onnx"), str(MODEL / "voices-v1.0.bin"))
            samples, rate = _kokoro.create(text, voice=voice, lang="en-gb",
                                           speed=1 + int(options.get("speed", 0)) / 100)
        wav = io.BytesIO()
        soundfile.write(wav, samples, rate, format="WAV", subtype="PCM_16")
        return "data:audio/wav;base64," + base64.b64encode(wav.getvalue()).decode()

    def spoken(self):
        self._speaking = self._named = False

    def listen(self):
        self.stop()
        self._listen.set()

    def _ears(self):
        """One microphone stream: waits for 'Hey Jarvis' / button / hotkey, then records."""
        try:
            import numpy as np
            import sounddevice as sd
            from faster_whisper import WhisperModel
            from openwakeword.model import Model

            wake = Model(wakeword_models=["hey_jarvis_v0.1"], inference_framework="onnx")
            whisper = self._whisper = WhisperModel("base.en", device="cpu", compute_type="int8")
            stream = sd.InputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=FRAME,
                                    callback=lambda data, *_: self._frames.put(data[:, 0].copy()))
            stream.start()
        except Exception as error:
            self._ui("error", text=f"Microphone or voice models unavailable: {error}")
            return
        self._ui("ready")
        part = greeting(time.localtime().tm_hour)
        hello = f"{part}, sir. All systems online."
        if not self._clip(part):  # first run: not recorded yet
            self._say(hello)
        self._show_text(hello)
        self._end_speech()
        floor, recording, end, deaf = 100.0, [], None, 0
        while True:
            frame = self._frames.get()
            rms = float(np.sqrt(np.mean(frame.astype(np.float32) ** 2)))
            if end is None:
                woke = False
                if self._mic:
                    talking = self._speaking or self._busy.locked()
                    # "Hey Jarvis" cuts in; stricter while talking so its own voice doesn't trigger it
                    woke = max(wake.predict(frame).values()) > (0.7 if talking else 0.5) and not self._named
                    if not talking:
                        floor = 0.98 * floor + 0.02 * min(rms, 1000.0)
                if woke or self._listen.is_set():
                    self._listen.clear()
                    self.stop()
                    recording, end, deaf = [], Endpoint(floor), 0
                    self._ui("state", state="listening")
                continue
            recording.append(frame)
            self._ui("level", value=min(1.0, rms / 4000))
            if deaf:  # our own "Yes, sir?" is playing
                deaf -= 1
                continue
            result = end.feed(rms)
            if end.frames == 8 and not end.spoke:  # they said the name and paused
                self._clip("wake")
                deaf = 18
            if not result:
                continue
            end = None
            wake.reset()
            text = ""
            if result == "done":
                self._ui("state", state="thinking")
                audio = np.concatenate(recording).astype(np.float32) / 32768
                segments, _ = whisper.transcribe(audio, language="en", vad_filter=True)
                text = ECHO.sub("", " ".join(s.text.strip() for s in segments).strip())
            if result == "nothing":
                self._clip("missed")
                self._end_speech()
            if extras.STOP.match(text):
                text = ""
                self._clip("stop")
            elif text and self._busy.acquire(timeout=5):  # let a stopped turn finish
                self._busy.release()
            if not self.send(text):
                self._ui("state", state="idle")
            while not self._frames.empty():
                self._frames.get()
            self._listen.clear()

    # ---- history, files and timers
    def _messages(self):
        path = f"/api/sessions/{self._session}/messages"
        try:
            found, offset = [], 0
            while True:
                page = json.load(call(f"{path}?limit=500&offset={offset}"))
                found += page["data"]
                if not page["pagination"].get("has_more"):
                    return sorted(found, key=lambda m: m.get("id") or 0)
                offset += len(page["data"]) or 500
        except (OSError, ValueError, KeyError):
            return []  # a new chat has no history yet

    def _show(self, target):
        item = show_item(target)
        path = Path(os.path.expandvars(target)).expanduser()
        if not re.match(r"https?://", target, re.I) and path.is_file() and (item["kind"] == "image" or "Shown in File" not in item.get("text", "")):
            self._ui("files", items=self._files(extras.log_files(
                [{"id": f"show-{path}", "how": "shown", "path": str(path), "time": time.time()}])))
        self._ui("show", item=item)

    def _log_files(self):
        self._ui("files", items=self._files(extras.log_files(extras.reads_in(self._messages()))))

    def _files(self, log):
        return [e for e in reversed(log) if not e.get("hidden")][:300]

    def ready(self):
        """The page has loaded: restore the chat and start the timers."""
        if not self._started:  # timers work even when Hermes does not
            self._started = True
            threading.Thread(target=self._prepare, daemon=True).start()
            threading.Thread(target=self._tick, daemon=True).start()
        try:
            ensure_gateway()
        except Exception as error:
            self._ui("error", text=str(error))
        chat = []
        for m in self._messages():
            text = m.get("content")
            if m.get("role") in ("user", "assistant") and isinstance(text, str):
                text = safety.split_deletes(extras.split_timers(split_shows(split_mood(text)[0])[0])[0])[0]
                if text:
                    chat.append({"role": m["role"], "text": text})
        self._log_files()
        return chat[-40:]

    def _tick(self):
        time.sleep(3)  # let the greeting go first
        seen, looked = {}, 0
        while True:
            if time.time() - looked > 30 and not self._busy.locked() and not self._speaking:
                looked = time.time()
                for text in alerts.check(seen):
                    self._ui("alarm", text=text)
                    self._say(text)
                    self._end_speech()
            if safety.purge_expired():
                self._ui("backups", items=safety.entries())
            for timer in extras.due_timers():
                text = f"Sir, a reminder: {timer['label']}."
                self._ui("alarm", text=text)
                self._say(f"{timer['label']}." if self._clip("timer") else text)
                self._end_speech()
                self._ui("timers", items=self.timers())
            time.sleep(0.5)

    def timers(self):
        return extras.settings().get("timers", [])

    def add_timer(self, minutes, label):
        try:
            seconds = float(minutes) * 60
        except (TypeError, ValueError):
            return self.timers()
        if seconds > 0:
            extras.add_timer(seconds, label or "Timer")
        return self.timers()

    def cancel_timer(self, timer_id):
        extras.remove_timer(timer_id)
        return self.timers()

    def open_file(self, entry_id):
        """Preview or reveal a logged file; the page can only name entries already logged."""
        for e in extras.log_files([]):
            if e["id"] == entry_id and e.get("how") != "command":
                self._ui("show", item=show_item(e["path"]))

    def clear_files(self):
        extras.clear_files()
        return []

    def new_chat(self):
        self.stop()
        self._session = f"jarvis-{int(time.time())}"
        extras.save(session=self._session)

    # ---- settings
    def options(self):
        o = extras.settings()
        return {"muted": bool(o.get("muted")), "volume": o.get("volume", 100), "speed": o.get("speed", 0),
                "voice": o.get("voice", VOICE), "voices": VOICES, "mic": self._mic,
                "on_top": bool(o.get("on_top")), "autostart": extras.autostart(), "effect": o.get("effect", True)}

    def set_option(self, name, value):
        if name == "effect":
            extras.save(effect=bool(value))
        elif name == "mic":
            self._mic = bool(value)
        elif name == "autostart":
            extras.set_autostart(bool(value))
        elif name == "on_top":
            extras.save(on_top=bool(value))
            self._window.on_top = bool(value)
        elif name == "muted":
            extras.save(muted=bool(value))
            if value:
                self._hush()
        elif name == "voice" and value in VOICES:
            extras.save(voice=value)
        elif name in ("volume", "speed"):
            low, high = (0, 100) if name == "volume" else (-25, 50)
            extras.save(**{name: max(low, min(high, int(value)))})
        if name in ("voice", "speed"):
            threading.Thread(target=self._prepare, daemon=True).start()
        return self.options()

    # ---- panel extras
    def buttons(self):
        return [b["name"] for b in self._buttons]

    def press(self, index):
        os.startfile(os.path.expandvars(self._buttons[index]["open"]))

    def stats(self):
        import psutil
        disk = psutil.disk_usage("C:\\")
        out = {"CPU": psutil.cpu_percent(), "Memory": psutil.virtual_memory().percent, "Disk C:": disk.percent}
        try:
            line = subprocess.run(
                ["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total",
                 "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=5, creationflags=NO_WINDOW).stdout
            use, used, total = (float(x) for x in line.split(",")[:3])
            out["GPU"], out["GPU memory"] = use, round(used / total * 100, 1)
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        return out


SHOW_EVENT = "JarvisShow"


def only_one():
    """False when JARVIS already runs: ask that one to show itself, rather than start a second bot."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW(None, False, "JarvisDesktop")  # Windows releases it when the process ends
    if ctypes.get_last_error() != 183:  # ERROR_ALREADY_EXISTS
        return True
    ctypes.windll.user32.AllowSetForegroundWindow(-1)
    kernel.SetEvent(kernel.CreateEventW(None, False, False, SHOW_EVENT))
    return False


def watch_for_show(window):
    """The window has to restore itself: restored from outside, the page stays blank."""
    kernel = ctypes.WinDLL("kernel32")
    event = kernel.CreateEventW(None, False, False, SHOW_EVENT)

    def wait():
        while kernel.WaitForSingleObject(ctypes.c_void_p(event), 0xFFFFFFFF) == 0:
            window.restore()
            window.show()
            window.evaluate_js("boot()")

    threading.Thread(target=wait, daemon=True).start()


def set_icon():
    """pythonw would otherwise show the Python icon on the window and taskbar."""
    user = ctypes.windll.user32
    user.LoadImageW.restype = ctypes.c_void_p
    user.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
    user.FindWindowW.restype = ctypes.c_void_p
    window = user.FindWindowW(None, "Jarvis")
    for which, size in ((0, 32), (1, 64)):  # ICON_SMALL, ICON_BIG
        icon = user.LoadImageW(None, str(HERE / "jarvis.ico"), 1, size, size, 0x10)  # IMAGE_ICON, from file
        if window and icon:
            user.SendMessageW(window, 0x80, which, icon)  # WM_SETICON


def main():
    if not only_one():
        return
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Jarvis.Desktop")
    os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = "--autoplay-policy=no-user-gesture-required"
    import webview
    from pynput import keyboard

    api = Api()
    page = (HERE / "ui.html").read_text(encoding="utf-8")
    api._window = webview.create_window("Jarvis", html=page, js_api=api,
                                        width=1360, height=840, background_color="#02060c",
                                        minimized="--minimised" in sys.argv,
                                        on_top=bool(extras.settings().get("on_top")))

    api._window.events.shown += set_icon  # the window does not exist before this

    def started():
        watch_for_show(api._window)
        keyboard.GlobalHotKeys({HOTKEY: api.listen, PANIC: api.panic}).start()
        threading.Thread(target=api._ears, daemon=True).start()
        try:
            ensure_gateway()
        except Exception as error:
            api._ui("error", text=str(error))

    webview.start(started)


if __name__ == "__main__":
    main()
