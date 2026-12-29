"""Turn on Hermes' local API server. Adds a random key to Hermes' .env; prints no secrets."""
import os
import secrets
from pathlib import Path

env = Path(os.environ["LOCALAPPDATA"]) / "hermes" / ".env"
text = env.read_text(encoding="utf-8") if env.exists() else ""
have = {line.split("=", 1)[0].strip() for line in text.splitlines() if "=" in line}
add = {"API_SERVER_ENABLED": "true", "API_SERVER_KEY": secrets.token_hex(32)}
new = [f"{k}={v}" for k, v in add.items() if k not in have]
if new:
    env.write_text(text.rstrip("\n") + "\n" + "\n".join(new) + "\n", encoding="utf-8")
print("added:", [n.split("=")[0] for n in new])
