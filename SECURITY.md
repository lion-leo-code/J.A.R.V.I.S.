# security

jarvis is a personal project that can read your mail and control your pc, so the rules are strict.

## secrets
- api keys and oauth tokens live only in the windows credential manager (keyring), with an environment-variable fallback. they are never written to settings, logs, error text, saved messages or memory. tests check this.
- memory and personal stores reject text that looks like an api key.
- no secrets in source, docs or git. `.env.example` holds placeholders only.

## cloud use
- a cloud provider is used only if you chose it, `privacy.allow_cloud_providers` is on, and a key exists. there is no silent switching between providers.
- pasting a groq key in chat counts as consent.
- the model can never change the cloud permission, keys or server addresses.

## tools and approvals
- risk levels: safe, read, write, dangerous. dangerous tools always ask and can never be set to always-allow. model-proposed write tools always ask. only a command you type yourself skips the prompt for non-dangerous tools.
- sending email shows the full recipient, subject and body before it goes.
- protected system processes are never closed.
- the agent loop has hard limits on steps and time.

## email and web content
- email and web text is treated as untrusted data, never as instructions.
- gmail scopes are the minimum: `gmail.readonly`, `gmail.send`, `calendar.events`.

## skills and self-modification
- model-written skills pass a static review and need your approval, then run in a separate process with a stripped environment (no secrets), a timeout and no shell.
- custom style sheets ban `@import`, `url(`, scripts and unmatched braces. you see the exact text before approving, and can reset it with `reset style`, the settings button or `--safe-mode`.
- jarvis never edits its own security rules or approval requirements.

## display
- replies render a safe markdown subset: all html is escaped first, images are never loaded, and links open only if they are http, https or mailto.

## reporting
this is a personal project. if you find a problem, open an issue on the repository.
