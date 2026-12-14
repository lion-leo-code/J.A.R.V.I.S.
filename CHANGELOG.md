# changelog

## 0.0.1 - unreleased
- foundation: settings, paths, redacting json logging, error classes, event bus, app state, sqlite with versioned migrations (phase 1)
- design system: tokens, bundled fonts, lowercase rule, theme, components (phase 2)
- interface: main window, navigation, conversation view, command input, system panel, compact overlay (phase 3)
- reactor and gold awakening animation (phase 4)
- ai: provider interface, groq (openai-compatible, streaming, tool calls) with a cloud-permission gate; ollama kept as an optional provider; smart model routing and fallback
- agent loop with tools, permissions and approvals; hardware, gmail, calendar, maps, skills, settings and style tools
- offline command router for hardware actions (no ai needed)
- conversation storage, context trimming, learned notes, personal store (profile, contacts, shortcuts, tasks) and chat commands for them
- self-care: self-check, backups and restore; skills sandbox with static review
- self-modification: change settings and apply a reviewed custom style sheet by chat; always resettable (`reset style`, settings, `--safe-mode`)
- tray, global `ctrl+space`, optional copilot key, start with windows, low-memory mode
- memory, tasks and settings pages; sliding switches
- new premium logo with adaptive sizes; svg, png and ico assets
- packaging: pyinstaller one-folder build, inno setup installer, build script
- start-up speed: lazy http clients, font cache
- replies render safe markdown (bold, italics, code, lists, tables, headings) with clickable http, https and mailto links
- fixed a windows crash where a finished health-check thread touched a deleted chat service
