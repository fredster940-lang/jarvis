"""Points Hermes at the local model and Jarvis's safety hook. Keeps a backup of config.yaml."""
import os
import shutil
import sys
from pathlib import Path

import yaml

here = Path(__file__).resolve().parent
path = Path(os.environ["LOCALAPPDATA"]) / "hermes" / "config.yaml"
if not path.exists():
    sys.exit("Hermes config not found. Install Hermes, open it once, then run setup.bat again.")
config = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
backup = path.with_name("config.yaml.before-jarvis")
if not backup.exists():
    shutil.copy2(path, backup)
config["model"] = {"provider": "custom", "base_url": "http://localhost:11434/v1",
                   "default": "hermes-qwen", "context_length": 64000}
config["approvals"] = {"mode": "manual", "unattended_mode": "deny"}
command = f'"{Path(sys.executable).as_posix()}" "{(here / "gate.py").as_posix()}"'
hooks = config.get("hooks") or {}
others = [h for h in hooks.get("pre_tool_call") or [] if "gate.py" not in str(h.get("command"))]
hooks["pre_tool_call"] = others + [{"command": command, "timeout": 15, "fail_closed": True}]
config["hooks"] = hooks
path.write_text(yaml.safe_dump(config, sort_keys=False, allow_unicode=True), encoding="utf-8")
print(f"Hermes configured. Old settings: {backup}")

key = input("Fish Audio API key (Enter to skip): ").strip()
if key:
    voice = input("Fish Audio voice ID or voice page link: ").strip()
    env = path.with_name(".env")
    lines = env.read_text(encoding="utf-8").splitlines() if env.exists() else []
    lines = [x for x in lines if not x.startswith(("FISH_API_KEY=", "FISH_VOICE_ID="))]
    env.write_text("\n".join(lines + [f"FISH_API_KEY={key}", f"FISH_VOICE_ID={voice}"]) + "\n", encoding="utf-8")
    print("Fish voice saved.")
