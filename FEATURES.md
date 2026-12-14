# features

verification key: **verified** = tested and run on the author's windows machine / **implemented** = tested in the linux sandbox, windows check pending / **planned**.

| feature | status |
|---|---|
| settings, paths, logging with redaction, errors, event bus, sqlite migrations | verified |
| design system, fonts, lowercase rule, components | verified |
| main window, navigation, conversation, input, system panel, compact overlay | verified |
| reactor, state animation, gold awakening | verified |
| chat with groq (streaming, cancel, tool calls, model fallback) | verified |
| hardware commands without ai (volume, brightness, battery, radios, media keys, apps) | verified |
| personal memory: name, contacts, shortcuts, notes, tasks and their pages | implemented |
| settings page with sliding switches | implemented |
| installer build (pyinstaller + inno setup) and installed app | verified |
| markdown rendering and clickable links in replies | implemented |
| change settings and style by chat (self-modification) | implemented |
| skills (model-written python, static review, approval, sandbox) | implemented |
| gmail read and search, approved send; calendar read and create | implemented |
| maps: place search and routes | implemented |
| self-check, backups, restore | implemented |
| tray, global `ctrl+space`, copilot key, start with windows, memory trim | implemented |
| new logo and taskbar icon | implemented |
| camera photos, screenshots | implemented |
| ambient reactor mode and animation polish | planned |
| voice | planned |
| ui extensions layer (reviewed in-app python) | planned |
| licence and public release | planned |

known limitations: the packaged exe is unsigned, so windows smartscreen may warn; the 16 px icon is the weakest size; tests run slowly on windows (about 3 minutes).
