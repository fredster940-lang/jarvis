"""Backups that make "approve all" survivable: kept 36 hours, then deleted for good."""
import json, os, re, shutil, time
from pathlib import Path

import extras

BACKUPS = extras.HERE / "backups"
KEEP = 36 * 3600
LIMIT = 2 * 1024 ** 3  # larger things are not copied automatically
TAG = re.compile(r"\[\[delete:\s*(.+?)\s*\]\]", re.I)
# things no backup can bring back: these always ask
NEVER = re.compile(r"\b(format|diskpart|vssadmin|bcdedit|cipher|reg(\.exe)?\s+(delete|add)|shutdown|restart-computer|"
                   r"stop-computer|mkfs|drop\s+(table|database)|git\s+push|net\s+user)\b|HK(LM|CU):", re.I)
CHANGES = re.compile(r"\b(rm|del|erase|rd|rmdir|ri|remove-item|unlink|mv|move|move-item|ren|rename-item|clear-content|"
                     r"set-content|out-file|truncate|remove|rmtree|delete)\b|>", re.I)
SIMPLE = re.compile(r"^\s*(rm|del|erase|rd|rmdir|ri|remove-item)\b", re.I)

# every way of destroying data that should still stop and ask
DELETES = re.compile(r"\b(rm|del|erase|rd|rmdir|ri|remove(-\w+)?|unlink|rmtree|delete\w*|clear-content|clear-recyclebin|"
                     r"truncate|(?<!-)format(?!-)|diskpart|vssadmin|cipher|mkfs|drop\s+(table|database)|git\s+(clean|reset\s+--hard)|"
                     r"robocopy\b.*/(mir|purge))\b", re.I)


def deletes(command):
    return bool(DELETES.search(command))


def split_deletes(text):
    """Return (text without delete tags, paths)."""
    return TAG.sub("", text).strip(), TAG.findall(text)


def _protected(path):
    """True for places that must never be deleted, or that contain one."""
    home = Path.home()
    keep = [Path(os.environ.get(n, "C:/Windows")) for n in ("WINDIR", "PROGRAMFILES", "APPDATA", "LOCALAPPDATA")]
    keep += [home, home / "Desktop", home / "Documents", home / "Downloads", extras.HERE, BACKUPS]
    inside = [Path(os.environ.get(n, "C:/Windows")) for n in ("WINDIR", "PROGRAMFILES")] + [BACKUPS]
    return (path.parent == path or any(k.resolve().is_relative_to(path) for k in keep)
            or any(path.is_relative_to(k.resolve()) for k in inside))


def _size(path):
    return path.stat().st_size if path.is_file() else sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def plan(command):
    """Paths to copy before auto-approving a command, or None when the user has to decide."""
    if NEVER.search(command):
        return None
    if command.startswith("computer_use") and not CHANGES.search(command):
        return []  # a mouse or keyboard action: nothing that could be copied first
    # anything else Hermes flagged is risky, so only a single plain delete command can be read reliably enough to back up
    if not SIMPLE.match(command) or re.search(r"[;&|<>$%`*?()\n{}]", command):
        return None
    tokens = [a or b or c for a, b, c in re.findall(r'"([^"]*)"|\'([^\']*)\'|(\S+)', command)][1:]
    paths = [Path(t) for t in tokens if not re.match(r"^(-|/\w$)", t) and t.lower() not in ("true", "false")]
    if not paths or not all(p.is_absolute() and p.exists() for p in paths):
        return None
    return [str(p) for p in paths]


def backup(target, remove, now=None):
    """Copy (or move, for a deletion) a file or folder into the backups. Raises if that is not safe."""
    path = Path(os.path.expandvars(str(target))).expanduser()
    if not path.is_absolute() or not path.exists():
        raise ValueError(f"Not a full path to something that exists: {target}")
    if path.is_symlink() or os.path.isjunction(path):
        raise ValueError(f"I will not touch a link: {path}")
    path = path.resolve()
    if _protected(path):
        raise ValueError(f"That location is protected: {path}")
    if not remove and _size(path) > LIMIT:
        raise ValueError(f"Too large to back up: {path}")
    entry = {"id": str(time.time_ns()), "path": str(path), "expires": (now or time.time()) + KEEP, "removed": remove}
    saved = BACKUPS / entry["id"] / path.name
    saved.parent.mkdir(parents=True)
    if remove:
        shutil.move(str(path), str(saved))
    elif path.is_dir():
        shutil.copytree(path, saved, symlinks=True)
    else:
        shutil.copy2(path, saved)
    with extras._lock:
        extras.save(backups=entries() + [entry])
    return entry


def entries():
    return extras.settings().get("backups", [])


def _take(backup_id):
    with extras._lock:
        found = next((e for e in entries() if e["id"] == backup_id), None)
        if found:
            extras.save(backups=[e for e in entries() if e["id"] != backup_id])
        return found


def restore(backup_id):
    """Put a backup back. Anything now in its place is left alone and the copy goes beside it."""
    entry = next((e for e in entries() if e["id"] == backup_id), None)
    if not entry:
        return None
    target = Path(entry["path"])
    if target.exists():
        target = target.with_name(f"{target.stem} (restored {backup_id[-4:]}){target.suffix}")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(BACKUPS / backup_id / Path(entry["path"]).name), str(target))
    _take(backup_id)
    shutil.rmtree(BACKUPS / backup_id, ignore_errors=True)
    return str(target)


def purge(backup_id):
    """Delete one backup for good."""
    if _take(backup_id):
        shutil.rmtree(BACKUPS / backup_id, ignore_errors=True)


def purge_expired(now=None):
    old = [e["id"] for e in entries() if e["expires"] <= (now or time.time())]
    for backup_id in old:
        purge(backup_id)
    return len(old)
