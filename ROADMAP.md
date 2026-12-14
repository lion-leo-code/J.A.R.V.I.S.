# roadmap

one active task at a time. a phase is complete only when it is implemented, tested, free of known regressions and documented.

## done
- **phase 0 planning and setup**: stack, skeleton, setup script, env check
- **phase 1 foundation**: config, paths, redacting logs, errors, event bus, app state, sqlite with migrations (now at migration 4) and backups
- **phase 2 design system**: tokens, bundled fonts, lowercase rule, theme, components
- **phase 3 interface**: main window, navigation, conversation, input, system panel, compact overlay, resizable panels
- **phase 4 reactor**: layered vector reactor, state animation, gold awakening, performance limits
- **phase 5 ai**: provider interface, groq with cloud gate and tool calls, smart routing and fallback, ollama kept optional, conversation storage, context trimming, streaming chat, cancel
- **phase 6 agent and tools**: tool registry, validation, permissions, approvals, executor with timeouts, agent loop with hard limits
- **phase 7 capabilities**: hardware without ai, apps, files, gmail, calendar, maps, screenshots, camera
- **phase 8 memory**: learned notes, personal store (profile, contacts, shortcuts, tasks), commands and pages
- **phase 9 security pass (first)**: credential storage tests, redaction tests, approval rules, backup and restore
- **phase 10 advanced (part)**: self-check, skills sandbox, self-modification of settings and style
- **phase 11 windows integration**: tray, global hotkey, copilot key, start with windows, low-memory mode, pyinstaller build, inno setup installer, new logo

## next
1. fix whatever the installed app shows on real use (taskbar icon, tray, hotkeys, key flow, memory use)
2. cut windows test time (start-up work per test)
3. phase 12 qa and release: regression, ram budget check, security review, docs audit
4. aesthetics pass: ambient reactor mode, animation and ui polish
5. licence choice and github release (needs the author's approval)

## later ideas
- ui extensions layer (reviewed in-app python with a safe ui api)
- model-callable memory writes through the ui bridge
- voice
- optional gemini provider (opt-in)
- code signing for the exe (costs money)

## standing priorities
function first, polish last. runs on low ram by default. free tools only. security rules in `SECURITY.md` never get weaker.
