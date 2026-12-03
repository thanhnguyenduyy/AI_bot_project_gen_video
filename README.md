# AI Bot Projects Gen Video

Source code for the desktop video-generation workflow. Application code is in `src/`.

## Python setup

Create and activate a virtual environment, then install Python dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Create a local `.env` file from `.env.example` and set `GEMINI_API_KEY` there. Never commit `.env` or share the API key.

## Start

```bash
python3 -m src.main
```

The app was developed on Windows. macOS may require additional setup for Tkinter, browser automation, and external video tools; those platform-specific requirements have not yet been verified.

## Repository hygiene

Local browser profiles, generated project media, logs, backups, virtual environments, and secrets are excluded by `.gitignore`.