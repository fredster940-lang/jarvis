"""Things worth saying unprompted: low disk, low battery, finished downloads."""
from pathlib import Path

import psutil

DOWNLOADS = Path.home() / "Downloads"
PARTIAL = (".crdownload", ".part", ".partial", ".tmp", ".download", ".ini")


def downloads():
    try:
        return {f.name for f in DOWNLOADS.iterdir()
                if f.is_file() and f.suffix.lower() not in PARTIAL and f.stat().st_size
                and not f.with_name(f.name + ".part").exists()}
    except OSError:
        return set()


def check(state):
    """New alerts since last time. `state` starts as {} and remembers what was already said."""
    said = []
    disk = psutil.disk_usage("C:\\")
    low = disk.free / disk.total < 0.10
    if low and not state.get("disk"):
        said.append(f"Sir, the C drive is nearly full: {disk.free / 2**30:.0f} gigabytes left.")
    state["disk"] = low
    battery = psutil.sensors_battery()  # None on a desktop
    flat = bool(battery and not battery.power_plugged and battery.percent <= 20)
    if flat and not state.get("battery"):
        said.append(f"Sir, the battery is at {battery.percent:.0f} percent.")
    state["battery"] = flat
    now = downloads()
    new = sorted(now - state.get("files", now))  # the first look only takes note
    state["files"] = now
    if new:
        said.append(f"Sir, {new[0]} has finished downloading." if len(new) == 1
                    else f"Sir, {len(new)} downloads have finished.")
    return said
