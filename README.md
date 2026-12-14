# jarvis

a personal ai assistant for windows. it lives in the tray, opens with `ctrl+space`, and answers in a dark, deep-space interface with an animated reactor. built to stay light on memory: it is meant to run quietly all day.

status: early (version 0.0.1). it works on the author's windows 10 machine; expect rough edges. no licence has been chosen yet, so all rights are reserved until one is added.

## what it does

- **hardware commands without any ai**: volume, brightness, battery, wifi and bluetooth, media keys, opening and closing apps, screenshots and camera photos. these run instantly and offline.
- **chat**: anything jarvis does not recognise as a command goes to the configured ai provider (groq by default, with your own free api key). replies stream in and render markdown, with clickable links.
- **tools with approvals**: the model can call tools (settings, gmail, calendar, maps, skills). tools that change things always ask first; dangerous ones (like sending email) show exactly what will happen.
- **gmail and calendar**: read and search mail, send with approval, read and create calendar events (your own google cloud client).
- **memory about you**: your name and what to call you, saved contacts, shortcuts ("when i say x, y"), notes and tasks, all stored on your machine and editable in the memory and tasks pages.
- **self-extension**: jarvis can write small python skills (reviewed and approved by you before they run in a sandbox), change its own settings, and restyle its own interface with a reviewed style sheet that you can always reset.
- **self-care**: self-check, database backups and restore.
- **three modes**: compact overlay, expanded command centre, ambient reactor.

## privacy in one paragraph

nothing leaves your computer unless you choose a cloud provider, allow cloud providers in settings, and save a key. api keys are kept in the windows credential manager, never in files or logs. the model cannot change cloud permission, keys or addresses. see `SECURITY.md`.

## install (end users)

build the installer yourself (below) and run `dist\installer\jarvis-setup-0.0.1.exe`. it installs per user, with optional desktop icon and start-with-windows.

## develop (windows, powershell, from the project folder)

requirements: windows 10/11, python 3.11.

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1     # creates .venv, installs, runs tests
.\.venv\Scripts\python.exe -m jarvis                           # run the app
.\.venv\Scripts\python.exe -m jarvis --safe-mode               # run without custom styles
.\.venv\Scripts\python.exe -m pytest -q                        # tests (about 1100)
```

build the exe and installer (installer needs the free inno setup 6):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_exe.ps1
```

tests run headless on linux too: `QT_QPA_PLATFORM=offscreen python -m pytest -q`.

## first run

1. open settings, then paste a free groq api key (starts with `gsk_`) into the chat or the key field. pasting it counts as consent to use the cloud model.
2. press `ctrl+space` for the compact overlay.
3. try: "volume 30", "what's my battery", "my name is ...", "save contact sam sam@example.com", "add task buy milk".

## configuration

user data lives in `%APPDATA%\jarvis` (settings, database, logs, mods, skills). set `JARVIS_HOME` to use another folder. `.env.example` lists the optional development variables; never commit a real `.env`.

## project docs

`ARCHITECTURE.md` design and layers, `FEATURES.md` what works and how verified, `ROADMAP.md` phases, `SECURITY.md` rules, `CHANGELOG.md`, `DEVELOPMENT_LOG.md`, `SESSION_HANDOFF.md` current state for the next work session.

## credits

fonts: space grotesk, inter and ibm plex sans, bundled under the sil open font licence (texts in `src/jarvis/ui/assets/fonts`). built with pyside6 (qt), pydantic, httpx, psutil, keyring.
