import time

import pytest

from jarvis.ui.text import is_clean, ui_fmt, ui_text


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("Settings", "settings"),
        ("JARVIS", "jarvis"),
        ("Jarvis", "jarvis"),
        ("System Online", "system online"),
        ("Task Completed. Executing Next Step!", "task completed. executing next step!"),
        ("Can't Find It", "can't find it"),
        ("ÉCOLE", "école"),
        ("", ""),
        ("press CTRL + SPACE", "press ctrl + space"),
    ],
)
def test_ordinary_text_is_lowercased(source, expected):
    assert ui_text(source) == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            "Open https://Example.com/Path?Q=1 Now",
            "open https://Example.com/Path?Q=1 now",
        ),
        (
            "SEE https://Example.com/A. Done",
            "see https://Example.com/A. done",
        ),
        ("Visit WWW.Example.com/Docs Please", "visit WWW.Example.com/Docs please"),
        (
            "Sent To Bob.Smith@Example.COM Today",
            "sent to Bob.Smith@Example.COM today",
        ),
        (
            "Saved To C:\\Users\\Bob\\Docs\\Report Final.docx",
            "saved to C:\\Users\\Bob\\Docs\\Report Final.docx",
        ),
        ("Logs In %APPDATA%\\Jarvis\\Logs", "logs in %APPDATA%\\Jarvis\\Logs"),
        (
            "Opened Budget-2026.XLSX And Notes.md",
            "opened Budget-2026.XLSX and Notes.md",
        ),
        ("Run `Get-Process` Now", "run `Get-Process` now"),
        (
            'File "Quarterly Report" Not Found',
            'file "Quarterly Report" not found',
        ),
        ("He Said “Hello World” Twice", "he said “Hello World” twice"),
    ],
)
def test_protected_spans_keep_their_case(source, expected):
    assert ui_text(source) == expected


def test_fenced_code_block_is_preserved():
    source = "Here Is Code:\n```python\nPrint('Hello')\nX = Foo()\n```\nThat Is All"
    expected = "here is code:\n```python\nPrint('Hello')\nX = Foo()\n```\nthat is all"
    assert ui_text(source) == expected


def test_unfinished_fence_and_quote_do_not_flicker_while_streaming():
    assert ui_text("Code Follows ```Print(X)\nMore") == "code follows ```Print(X)\nMore"
    assert ui_text('He Said "Hello World\nNext Line') == 'he said "Hello World\nnext line'


def test_ui_text_is_idempotent():
    samples = [
        "Open https://Example.com/A Now",
        'File "Big Name.TXT" Missing',
        "Run `Dir` In C:\\Windows\\System32",
        "Plain Words Only",
        "```\nCode\n```",
    ]
    for sample in samples:
        once = ui_text(sample)
        assert ui_text(once) == once


def test_non_string_input_is_rejected():
    with pytest.raises(TypeError):
        ui_text(None)
    with pytest.raises(TypeError):
        ui_fmt(5)


def test_ui_fmt_lowercases_template_but_not_values():
    out = ui_fmt("Opened {name} From {folder}", name="Budget.XLSX", folder="C:\\My Docs")
    assert out == "opened Budget.XLSX from C:\\My Docs"


def test_ui_fmt_values_with_quotes_around_fields():
    assert ui_fmt('File "{name}" Not Found', name="MyFile") == 'file "MyFile" not found'
    assert ui_fmt('Cannot Open "{name}"', name="Q3 Review") == 'cannot open "Q3 Review"'


def test_ui_fmt_handles_literal_braces_specs_and_conversions():
    assert ui_fmt("{{Literal}} Braces") == "{literal} braces"
    assert ui_fmt("{n:03d} Items", n=7) == "007 items"
    assert ui_fmt("Value {v!r}", v="Ab") == "value 'Ab'"


def test_ui_fmt_never_reparses_inserted_values():
    assert ui_fmt("Got {x}", x="{OTHER}") == "got {OTHER}"
    assert ui_fmt("Got {x}", x="\ue0000\ue001") == "got \ue0000\ue001"


def test_ui_fmt_missing_value_raises():
    with pytest.raises(KeyError):
        ui_fmt("Hello {name}")


def test_ui_fmt_supports_attribute_access():
    class Item:
        title = "Big Title"

    assert ui_fmt("Item: {item.title}", item=Item()) == "item: Big Title"


def test_is_clean_audit_helper():
    assert is_clean("system online")
    assert is_clean("open https://Example.com")
    assert not is_clean("System Online")


@pytest.mark.parametrize(
    "nasty",
    [
        "A" * 200_000,
        "a." * 50_000,
        "QWxhZGRpbjpvcGVuIHNlc2FtZQ" * 8000,
        "a_b-" * 25_000,
        "a@" * 50_000,
        "x@" + "a." * 30_000,
        "%a" * 50_000,
        "`a " * 50_000,
        '"a" ' * 50_000,
        "http://" * 30_000,
        "C:\\" * 30_000,
        "The Quick Brown Fox Jumps Over. " * 6000,
    ],
    ids=[
        "long-token", "dots", "base64", "underscores", "at-signs", "email-like",
        "percent", "backticks", "quotes", "urls", "paths", "prose",
    ],
)
def test_long_or_odd_input_stays_fast(nasty):
    # regression: a long unbroken token used to take ~30 s and would freeze the interface
    start = time.perf_counter()
    ui_text(nasty)
    assert time.perf_counter() - start < 2.0