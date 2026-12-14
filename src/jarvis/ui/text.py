"""the lowercase rule, enforced in one place. no qt imports.

all application-authored text shown in jarvis goes through ui_text() or ui_fmt():

    ui_text("System Online")                      -> "system online"
    ui_fmt("opened {name}", name="Budget.XLSX")   -> "opened Budget.XLSX"

text that must keep its original case is left alone: urls, email addresses, windows paths,
file names with a known extension, `inline code`, ``` fenced code ```, and "quoted text".
user-written text and external content (email subjects, document titles) must not be passed
through ui_text at all; pass them as values to ui_fmt, which inserts values untouched.

the start-of-token lookbehinds on emails and file names keep matching linear: without them a long
unbroken string (a base64 blob in a reply) would take seconds and freeze the interface.

known limits: a path or file name that contains spaces cannot be recognised unless it is quoted
or passed as a ui_fmt value. an unfinished quote or code fence (a streaming reply) is kept as
written until the end of its line (quote) or of the text (fence), so case does not flicker.
"""

from __future__ import annotations

import re
import string

_EXTENSIONS = (
    "txt md pdf doc docx xls xlsx csv ppt pptx png jpg jpeg gif svg webp py json yaml yml toml "
    "ini cfg log db sqlite ttf otf html htm css js ts exe msi bat ps1 zip 7z rar mp3 mp4 wav mkv "
    "iso dll lnk eml ics xml"
).split()

_PROTECTED = re.compile(
    "|".join(
        [
            r"```.*?(?:```|\Z)",  # fenced code (unfinished fence runs to the end)
            r"`[^`\n]+`",  # inline code
            r'"[^"\n]*(?:"|$)',  # "quoted text" (unfinished quote runs to end of line)
            r"“[^”\n]*(?:”|$)",  # curly quotes
            r"(?:https?://|www\.)[^\s<>\"'`]*[^\s<>\"'`.,;:!?)\]]",  # urls
            r"(?<![A-Za-z0-9._%+\-])[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}",  # emails
            r"(?:[A-Za-z]:\\|\\\\|%[A-Za-z_]+%\\)[^\s\"<>|?*]*",  # windows / unc / %var% paths
            r"(?<![\w\-.()])[\w\-.()]+\.(?:" + "|".join(_EXTENSIONS) + r")\b",  # file names
        ]
    ),
    re.DOTALL | re.MULTILINE | re.IGNORECASE,
)

_FORMATTER = string.Formatter()
# placeholders for ui_fmt fields: private-use characters, written as escapes so they stay visible
_TOKEN = re.compile("\ue000(\\d+)\ue001")


def ui_text(text: str) -> str:
    """lowercase application-authored text, keeping protected spans exactly as written."""
    if not isinstance(text, str):
        raise TypeError("ui_text expects a str")
    out: list[str] = []
    position = 0
    for match in _PROTECTED.finditer(text):
        out.append(text[position : match.start()].lower())
        out.append(match.group())
        position = match.end()
    out.append(text[position:].lower())
    return "".join(out)


def ui_fmt(template: str, **values: object) -> str:
    """lowercase the template, then insert values untouched (never lowercased, never re-parsed)."""
    if not isinstance(template, str):
        raise TypeError("ui_fmt expects a str template")
    parts: list[str] = []
    fields: list[tuple[str, str, str | None]] = []
    for literal, field, spec, conversion in _FORMATTER.parse(template):
        parts.append(literal)
        if field is not None:
            parts.append(f"\ue000{len(fields)}\ue001")
            fields.append((field, spec or "", conversion))
    lowered = ui_text("".join(parts))

    def render(match: re.Match[str]) -> str:
        field, spec, conversion = fields[int(match.group(1))]
        value, _key = _FORMATTER.get_field(field, (), values)
        if conversion:
            value = _FORMATTER.convert_field(value, conversion)
        return _FORMATTER.format_field(value, spec)

    return _TOKEN.sub(render, lowered)  # single pass: inserted values are never re-scanned


def is_clean(text: str) -> bool:
    """true if text already obeys the rule. handy for auditing static strings in tests."""
    return ui_text(text) == text