# Jarvis

A voice assistant for Windows, in front of [Hermes Agent](https://hermes-agent.nousresearch.com/) with a local AI model.

> **Warning:** Jarvis lets an AI run commands, read files and control the mouse and keyboard on your PC. There is no password: anyone who can use your PC can use it. Run it only on a PC you own.

## Install

1. Install [Hermes Agent](https://hermes-agent.nousresearch.com/docs/getting-started/installation) and open it once.
2. [Download Jarvis](../../archive/refs/heads/main.zip) and extract it somewhere you will keep it.
3. Double-click `setup.bat`. It installs Python 3.12 and Ollama if missing, then downloads several GB of models.
4. Double-click `Jarvis.vbs`. Say "Hey Jarvis".

`setup.bat` changes your Hermes model, approval and hook settings. The old file is kept as `config.yaml.before-jarvis`.

## Fish Audio voice (optional)

Without it, Jarvis uses the free built-in voice.

1. Sign up at [fish.audio](https://fish.audio).
2. Create a key at [fish.audio/app/api-keys](https://fish.audio/app/api-keys). It is shown only once.
3. Open a voice in the voice library. The 32-character code in the page address is the voice ID.
4. Run `setup.bat` again and paste both when asked.

Jarvis uses the free model, which has [fair-use limits](https://docs.fish.audio/developer-guide/models-pricing/pricing-and-rate-limits). The text it speaks is sent to Fish Audio.

## Gemini or OpenRouter keys (optional)

Used when you ask for "the smart model". Get one at [aistudio.google.com/apikey](https://aistudio.google.com/apikey) or [openrouter.ai/keys](https://openrouter.ai/keys), then add `GEMINI_API_KEY=your_key` or `OPENROUTER_API_KEY=your_key` to `%LOCALAPPDATA%\hermes\.env`.

Never share or upload that file.

## Status

These setup steps have not been tried on a second computer.
