# architecture

jarvis is a python 3.11 desktop app (pyside6) for windows. it must be light when idle, because it runs all day in the tray.

## stack

| area | choice | note |
|---|---|---|
| ui | pyside6 (qt) | custom-painted vector widgets, qss theme, tray, frameless overlay |
| ai | groq (openai-compatible), ollama optional | provider abstraction; cloud is opt-in and gated |
| storage | sqlite (wal) with versioned migrations | single file in `%appdata%\jarvis` |
| secrets | keyring (windows credential manager) | env-var fallback |
| http | httpx, built lazily | sync, run on worker threads |
| validation | pydantic v2 | settings and tool arguments |
| system | psutil, pycaw, opencv-headless (lazy) | stats, volume, camera |
| packaging | pyinstaller one-folder, inno setup | unsigned exe |
| tests, lint | pytest, ruff | about 1100 tests, run headless with `QT_QPA_PLATFORM=offscreen` |

## layers

```
ui  ->  services  ->  agent  ->  tools / integrations  ->  core
```

nothing below imports ui. core never imports ui.

```
src/jarvis/
  core/         config, paths, logging, errors, events, state, secrets, lazy http
  storage/      sqlite, migrations, backups, conversations
  ai/           provider interface, openai-compatible (groq), ollama, context trimming
  agent/        the tool loop (hard step limit)
  tools/        registry, permissions, executor and the tools (hardware, google, maps, settings, skills, diagnose)
  commands/     offline command router and runner (hardware with no ai)
  memory/       learned notes, personal store and its chat commands
  google/       oauth, gmail and calendar api
  maps/         place and route lookup
  skills/       model-written skills: policy review, store, sandbox runner
  diagnostics/  self-check, backups, restore
  system/       hotkey, autostart, hardware, memory monitor, single instance
  services/     chat service, background service (tray, hotkeys)
  brand/        logo geometry and asset generation
  ui/           theme, components, pages, reactor, overlay, markdown, bridge, mods
  app.py        wires everything together
```

## request flow

1. text arrives from the input or overlay.
2. shortcut expansion, then personal commands, self-care commands, then the offline command router. these never touch the ai.
3. anything else goes to the chat service, which builds the prompt (profile, mentioned contacts, learned notes) and streams from the provider.
4. the model may call tools. every call is validated and permission-checked; write tools ask the user first, dangerous tools always ask.
5. the reply streams into the conversation view and is stored.

## threading

only plain types cross threads in queued qt signals. the sqlite connection is used from the ui thread only. tools run on worker threads; `UiBridge.call` runs a function on the ui thread with a timeout. when the chat service stops, its relay is closed so late worker threads cannot emit on a deleted object.

## ui rules

- all app-authored text is lowercase (enforced by `ui_text` and a test). user text, model text, code, urls, emails and filenames keep their case.
- deep-space palette (background `#030712`, blue `#087BCE`, cyan `#36D9FF`, ice white `#F2F8FF`); gold only on the reactor and logo.
- fonts: space grotesk, inter, ibm plex sans (bundled).
- replies render safe markdown through `ui/markdown.py`: html is escaped first, links limited to http, https and mailto.
- modes: compact overlay, expanded command centre, ambient reactor.

## data locations

settings, database, logs, mods and skills live in `%appdata%\jarvis` (override with `JARVIS_HOME`). secrets are in the credential manager. the repo never holds user data.

## key decisions

1. hardware commands run without any ai, so they are instant and work offline.
2. cloud ai is optional and gated; there is no silent provider switching.
3. src layout with pyproject, so the package imports the same in dev, tests and the exe.
4. the model can extend jarvis (skills, style, settings) only through reviewed, reversible, user-approved paths.
5. the lowercase rule lives in one helper plus a test, not scattered `.lower()` calls.
6. the copilot key sends `win+shift+f23`; it can be captured as an optional hotkey.
