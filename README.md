# Delay Injector Tool (MVP)

A PySide6 desktop tool that:
- Opens a source file
- Scans candidates for "send" calls locally
- Optionally refines candidates using Gemini structured output
- Inserts delay code (fixed / uniform / lognormal) before selected call sites
- Previews diff and saves with automatic backups

## Run
pip install -r requirements.txt
python main.py

## Gemini
Set GEMINI_API_KEY and toggle `gemini.enabled_default: true` in config.yaml.

Notes:
- MVP only injects into C/C++ (usleep + helper injection).
- For Python/Go/others, extend injector.py accordingly.
- $env:GEMINI_API_KEY="AIzaSyBXxj7nNwlc877MFvmVpgHLpXnEqB81zvA"

