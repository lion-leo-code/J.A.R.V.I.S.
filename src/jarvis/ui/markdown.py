"""a small, safe markdown renderer for what the model writes: bold, italics, inline code, code blocks,
headings, lists, tables, quotes, links. it produces the html subset that qt labels understand.

safety first: every piece of text is html-escaped before anything is added, so nothing the model (or an
email, or a web page it read) writes can become markup of its own. links are limited to http, https and
mailto; anything else (javascript:, file:, data: ...) is shown as plain text. no images are ever loaded.
no qt in here, so it is easy to test."""

from __future__ import annotations

import html
import re

from jarvis.ui.tokens import COLORS

ALLOWED_SCHEMES = ("http", "https", "mailto")
MAX_LINK_CHARS = 2000

_CODE_FONT = "Consolas, 'Cascadia Mono', 'Courier New', monospace"
_CODE_STYLE = f"background-color:{COLORS.background_alt}; color:{COLORS.text}; font-family:{_CODE_FONT}"
_PRE_STYLE = (f"background-color:{COLORS.background_alt}; color:{COLORS.text}; font-family:{_CODE_FONT}; "
              "margin-top:4px; margin-bottom:6px")

_FENCE = re.compile(r"^\s*(```|~~~)")
_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_RULE = re.compile(r"^\s{0,3}([-*_])(?:\s*\1){2,}\s*$")
_ITEM = re.compile(r"^(\s*)([-*+]|\d{1,3}[.)])\s+(.*)$")
_QUOTE = re.compile(r"^\s{0,3}>\s?(.*)$")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
_CODE_SPAN = re.compile(r"`([^`\n]+)`")
_LINK = re.compile(r"\[([^\]\n]+)\]\(\s*([^)\s]+)(?:\s+(?:&quot;|\")[^)]*?(?:&quot;|\"))?\s*\)")
_URL = re.compile(r"(?<![\w/@=\"'])https?://[^\s<>\"']+")
_BOLD = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*|__(?=\S)(.+?)(?<=\S)__")
_ITALIC_STAR = re.compile(r"(?<![\w*])\*(?![\s*])(.+?)(?<![\s*])\*(?![\w*])")
_ITALIC_UNDER = re.compile(r"(?<![\w_])_(?![\s_])(.+?)(?<![\s_])_(?![\w_])")
_STRIKE = re.compile(r"~~(?=\S)(.+?)(?<=\S)~~")
_TRAILING = ".,;:!?)]}'\""


def safe_url(url: str) -> str:
    """the url if it may be opened (http, https, mailto), else ''. takes a plain, unescaped url."""
    url = url.strip()
    if not url or len(url) > MAX_LINK_CHARS or any(ord(ch) < 32 or ch.isspace() for ch in url):
        return ""
    scheme = url.split(":", 1)[0].lower() if ":" in url else ""
    if scheme not in ALLOWED_SCHEMES:
        return ""
    if scheme in ("http", "https") and not re.match(r"^https?://[^/\s?#]+", url, re.IGNORECASE):
        return ""
    return url


def _anchor(plain_url: str, label_html: str) -> str:
    return f'<a href="{html.escape(plain_url, quote=True)}" style="color:{COLORS.cyan}">{label_html}</a>'


def _inline(raw: str) -> str:
    """one run of text (no line breaks needed) to html. `raw` is plain text, not yet escaped."""
    holds: list[str] = []

    def hold(markup: str) -> str:
        holds.append(markup)
        return f"\x00{len(holds) - 1}\x00"

    text = html.escape(raw, quote=False)
    text = _CODE_SPAN.sub(lambda m: hold(f'<code style="{_CODE_STYLE}">{m.group(1)}</code>'), text)

    def link(m: re.Match) -> str:
        label, target = m.group(1), html.unescape(m.group(2))
        url = safe_url(target)
        if not url:
            return hold(_emphasis(label) + f" ({html.escape(target, quote=False)})")
        return hold(_anchor(url, _emphasis(label)))

    text = _LINK.sub(link, text)

    def bare(m: re.Match) -> str:
        found = m.group(0)
        tail = ""
        while found and (found[-1] in _TRAILING or found.endswith(("&gt;", "&lt;"))):
            cut = 4 if found.endswith(("&gt;", "&lt;")) else 1
            tail = found[-cut:] + tail
            found = found[:-cut]
        plain = html.unescape(found)
        url = safe_url(plain)
        if not url:
            return m.group(0)
        return hold(_anchor(url, found)) + tail

    text = _URL.sub(bare, text)
    text = _emphasis(text)
    return re.sub(r"\x00(\d+)\x00", lambda m: holds[int(m.group(1))], text)


def _emphasis(text: str) -> str:
    text = _BOLD.sub(lambda m: f"<b>{m.group(1) or m.group(2)}</b>", text)
    text = _STRIKE.sub(r"<s>\1</s>", text)
    text = _ITALIC_STAR.sub(r"<i>\1</i>", text)
    return _ITALIC_UNDER.sub(r"<i>\1</i>", text)


def _cells(line: str) -> list[str]:
    line = line.strip()
    line = line.removeprefix("|")
    line = line.removesuffix("|")
    return [c.strip() for c in line.split("|")]


def _table(header: list[str], rows: list[list[str]]) -> str:
    out = ['<table cellspacing="0" cellpadding="5" style="margin-top:4px; margin-bottom:6px">']
    out.append("<tr>" + "".join(f'<th align="left" bgcolor="{COLORS.panel_elevated}">{_inline(c)}</th>' for c in header) + "</tr>")
    for row in rows:
        row = (row + [""] * len(header))[: len(header)]
        out.append("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in row) + "</tr>")
    out.append("</table>")
    return "".join(out)


def _list(items: list[tuple[int, bool, str]]) -> str:
    """items are (indent, ordered, text). deeper indents become nested lists."""
    out: list[str] = []
    stack: list[tuple[int, str]] = []
    style = 'style="margin-top:2px; margin-bottom:4px; margin-left:16px"'
    for indent, ordered, text in items:
        tag = "ol" if ordered else "ul"
        while stack and indent < stack[-1][0]:
            out.append(f"</li></{stack.pop()[1]}>")
        if stack and indent == stack[-1][0] and tag == stack[-1][1]:
            out.append("</li>")
        elif stack and indent == stack[-1][0]:  # same depth, other kind of list
            out.append(f"</li></{stack.pop()[1]}>")
            out.append(f"<{tag} {style}>")
            stack.append((indent, tag))
        elif not stack or indent > stack[-1][0]:
            out.append(f"<{tag} {style}>")
            stack.append((indent, tag))
        out.append(f"<li>{_inline(text)}")
    while stack:
        out.append(f"</li></{stack.pop()[1]}>")
    return "".join(out)


def to_html(text: str) -> str:
    """markdown to the html a qt label shows. never raises for odd input."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = []
    para: list[str] = []

    def flush() -> None:
        if para:
            out.append('<p style="margin-top:0; margin-bottom:6px">' + "<br>".join(_inline(p) for p in para) + "</p>")
            para.clear()

    i = 0
    while i < len(lines):
        line = lines[i]
        if _FENCE.match(line):
            flush()
            fence = _FENCE.match(line).group(1)
            body: list[str] = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith(fence):
                body.append(lines[i])
                i += 1
            i += 1  # the closing fence (or the end, while a reply is still streaming in)
            code = html.escape("\n".join(body), quote=False)
            out.append(f'<pre style="{_PRE_STYLE}">{code}</pre>')
            continue
        if not line.strip():
            flush()
            i += 1
            continue
        if m := _HEADING.match(line):
            flush()
            size = {1: 20, 2: 18, 3: 16}.get(len(m.group(1)), 14)
            out.append(f'<p style="margin-top:6px; margin-bottom:3px"><span style="font-size:{size}px"><b>{_inline(m.group(2))}</b></span></p>')
            i += 1
            continue
        if _RULE.match(line) and not para:
            out.append("<hr>")
            i += 1
            continue
        if "|" in line and i + 1 < len(lines) and _TABLE_SEP.match(lines[i + 1]) and "|" in lines[i + 1] + line:
            flush()
            header = _cells(line)
            rows = []
            i += 2
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                rows.append(_cells(lines[i]))
                i += 1
            out.append(_table(header, rows))
            continue
        if _ITEM.match(line):
            flush()
            items: list[tuple[int, bool, str]] = []
            while i < len(lines):
                m = _ITEM.match(lines[i])
                if m:
                    items.append((len(m.group(1).expandtabs(4)) // 2 * 2, m.group(2)[0].isdigit(), m.group(3)))
                    i += 1
                elif lines[i].strip() and lines[i].startswith("  ") and items:  # a wrapped line of the last item
                    indent, ordered, text_ = items[-1]
                    items[-1] = (indent, ordered, text_ + "  \n" + lines[i].strip())
                    i += 1
                else:
                    break
            out.append(_list([(a, b, c.replace("  \n", " ")) for a, b, c in items]))
            continue
        if _QUOTE.match(line):
            flush()
            quoted = []
            while i < len(lines) and (m := _QUOTE.match(lines[i])):
                quoted.append(m.group(1))
                i += 1
            inner = "<br>".join(_inline(q) for q in quoted)
            out.append(f'<p style="margin-top:2px; margin-bottom:6px; margin-left:12px; color:{COLORS.text_muted}"><i>{inner}</i></p>')
            continue
        para.append(line)
        i += 1
    flush()
    return "".join(out)


def plain(text: str) -> str:
    """the text without markdown marks, used to size the bubble."""
    text = re.sub(r"```[^\n]*\n?", "", text)
    text = _LINK.sub(lambda m: m.group(1), text)
    text = re.sub(r"[*_`~]{1,3}", "", text)
    text = re.sub(r"^\s{0,3}#{1,6}\s+", "", text, flags=re.MULTILINE)
    return re.sub(r"^\s*(?:[-*+]|\d{1,3}[.)])\s+", "  - ", text, flags=re.MULTILINE)
