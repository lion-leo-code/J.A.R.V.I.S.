# development log

## 2026-12-09 to 2026-12-11: phases 0-5
- stack chosen: python 3.11, pyside6, sqlite, keyring, httpx, pydantic, pyinstaller + inno setup
- foundation, design system, interface and the reactor built and verified task by task on windows 10
- windows-only bug found early: a leaked sqlite handle blocked file moves, so handles are closed before moving files
- reactor stays qpainter vector (0.5-2 ms per frame, no caching needed)

## 2026-12-12: direction change
- hardware commands run with no ai; unmatched text goes to groq; ollama dropped from the default path (code kept optional)
- added on-disk learning, self-diagnosis, restore and a skills system
- cloud gate: provider chosen + permission on + key present; the model can never change them

## 2026-12-13: personal data, settings, self-modification
- memory, tasks and settings pages; sqlite migration 4 (profile, contacts, shortcuts, tasks)
- model-driven settings changes and reviewed custom style sheets, always resettable
- new logo with adaptive sizes; tray and taskbar identity
- copilot key option; skills run inside the packaged exe

## 2026-12-14: packaging and polish
- pyinstaller build and inno setup installer working; installed on the author's pc
- start-up speedups: lazy http clients (about 0.75 s saved), font cache
- windows test time cut from 475 s to 174 s
- replies now render safe markdown with clickable links
- fixed a windows access violation: a health-check thread emitted on a chat service that was already deleted; the relay is now closed on stop and tests stop their services
