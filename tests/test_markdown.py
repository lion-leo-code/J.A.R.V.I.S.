from jarvis.ui.markdown import plain, safe_url, to_html


def test_bold_italic_code_and_headings():
    h = to_html("# Title\n**b** and *i* and `c<d>`")
    assert "<b>Title</b>" in h and "<b>b</b>" in h and "<i>i</i>" in h
    assert "c&lt;d&gt;</code>" in h and "**" not in h


def test_html_never_passes_through():
    h = to_html('<img src=x onerror=alert(1)> <a href="javascript:1">x</a>')
    assert "<img" not in h and "&lt;img" in h and "<a href=\"javascript" not in h


def test_safe_urls_only():
    assert safe_url("https://a.com") and safe_url("http://a.com/x?y=1") and safe_url("mailto:a@b.co")
    for bad in ("javascript:alert(1)", "file:///x", "ftp://a", "https://", "https://a b", "data:x", ""):
        assert safe_url(bad) == ""


def test_markdown_link_and_bare_url_and_trailing_punctuation():
    h = to_html("[docs](https://a.com/p?x=1&y=2) and https://b.com/z. done")
    assert 'href="https://a.com/p?x=1&amp;y=2"' in h
    assert 'href="https://b.com/z"' in h and ">https://b.com/z</a>." in h


def test_unsafe_markdown_link_becomes_text():
    h = to_html("[click](javascript:alert(1))")
    assert "href" not in h and "click" in h


def test_lists_nested_lists_and_numbers():
    h = to_html("- a\n- b\n  - c\n\n1. x\n2. y")
    assert h.count("<ul") == 2 and "<ol" in h and h.count("<li>") == 5


def test_code_block_is_escaped_and_unfinished_block_ok():
    h = to_html("```py\nprint('<x>')\n")
    assert "<pre" in h and "&lt;x&gt;" in h


def test_table():
    h = to_html("| a | b |\n|---|---|\n| 1 | 2 |")
    assert "<table" in h and "<th" in h and "<td>1</td>" in h


def test_underscores_inside_words_are_left_alone():
    assert "<i>" not in to_html("snake_case_name and 2*3*4")


def test_odd_input_does_not_raise():
    for t in ("", "\n\n", "**", "`", "[a](", "|", "```", "- ", "#", ">", "\x00 1 \x00"):
        to_html(t)


def test_plain_strips_marks():
    assert "**" not in plain("**b** [l](https://a.com) `c`")
