# session handoff

for the next work session: read this file, `ROADMAP.md` and the relevant part of `ARCHITECTURE.md`, then check the real code state before changing anything.

- **state**: phases 0-11 built; the app is installed on the author's windows 10 pc through the inno setup installer. about 1120 tests pass (linux sandbox about 40 s, windows about 3 min).
- **last done**: safe markdown rendering and clickable links in replies (`ui/markdown.py`, `ui/conversation.py`); fix for a windows crash from a late health-check thread (`services/chat_service.py` relay close).
- **waiting on the author**: feedback from real use of the installed app (taskbar icon, tray, `ctrl+space`, groq key flow, settings switches, memory and tasks pages, "turn on reduce motion", "make the buttons rounder", close to tray, ram), and a fresh `scripts\profile_startup.py` run.
- **not verified on windows**: tray, global hotkey, copilot key, memory trim, autostart, google flows, maps, camera, screenshots, skills with a real model.
- **decisions**: function first, polish last; low ram by default; free tools only; no zips (send full files); hardware commands need no ai; cloud ai is opt-in; github and licence at the very end with the author's approval.
- **how work is delivered**: the sandbox cannot see the author's `c:\jarvis`; files are sent individually, the author copies them in, then runs `.\.venv\Scripts\python.exe -m pytest -q`.
- **next**: fix what real use shows, speed up windows tests, phase 12 qa, then the aesthetics pass.
- **resume (from the project folder)**: `.\.venv\Scripts\python.exe -m pip install -e ".[dev]"` then `.\.venv\Scripts\python.exe -m pytest -q`.
