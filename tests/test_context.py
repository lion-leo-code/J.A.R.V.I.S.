from __future__ import annotations

import pytest

from jarvis.ai.context import (
    CUT_MARK,
    DEFAULT_SYSTEM_PROMPT,
    MESSAGE_OVERHEAD,
    build_context,
    estimate_tokens,
)
from jarvis.ai.types import ChatMessage

U, A = "user", "assistant"


def chat(n, size=40):
    out = []
    for i in range(n):
        out.append(ChatMessage(U if i % 2 == 0 else A, f"{i:03d} " + "w" * size))
    return out


def test_short_conversation_is_sent_whole_after_the_system_prompt():
    history = chat(5)
    result = build_context(history, num_ctx=4096)
    assert result.messages[0] == ChatMessage("system", DEFAULT_SYSTEM_PROMPT)
    assert list(result.messages[1:]) == history
    assert result.dropped == 0 and not result.trimmed and result.estimated_tokens < result.budget


def test_estimates_are_conservative_and_monotonic():
    assert estimate_tokens("") == MESSAGE_OVERHEAD
    assert estimate_tokens("a" * 320) >= 100  # roughly 3.2 characters per token or fewer
    assert estimate_tokens("a" * 640) > estimate_tokens("a" * 320)


def test_old_messages_are_dropped_oldest_first():
    history = chat(60, size=200)
    result = build_context(history, num_ctx=1024)
    kept = list(result.messages[1:])
    assert result.dropped == 60 - len(kept) > 0
    assert kept == history[-len(kept):]  # a contiguous recent tail
    assert result.estimated_tokens <= result.budget
    assert kept[0].role == U  # starts with a user message, never mid-answer


def test_the_newest_message_is_always_kept():
    history = chat(30, size=300)
    result = build_context(history, num_ctx=512)
    assert result.messages[-1] == history[-1]


def test_an_oversized_newest_message_is_cut_in_the_middle():
    huge = ChatMessage(U, "START " + "x" * 50_000 + " END")
    result = build_context([ChatMessage(U, "earlier"), ChatMessage(A, "ok"), huge], num_ctx=1024)
    last = result.messages[-1]
    assert result.truncated_last and result.trimmed
    assert last.content.startswith("START") and last.content.endswith("END") and CUT_MARK in last.content
    assert result.estimated_tokens <= result.budget + 64


def test_reply_reserve_is_left_free_but_capped_for_tiny_windows():
    history = chat(40, size=100)
    roomy = build_context(history, num_ctx=2048, reply_reserve=1024)
    tight = build_context(history, num_ctx=2048, reply_reserve=0)
    assert len(tight.messages) > len(roomy.messages)
    tiny = build_context(history, num_ctx=512, reply_reserve=9999)
    assert tiny.budget == 512 - 128  # never more than a quarter of the window


def test_a_leading_assistant_message_is_dropped():
    history = [ChatMessage(A, "stray"), ChatMessage(U, "hello")]
    assert [m.role for m in build_context(history, 4096).messages] == ["system", U]


def test_blank_messages_and_system_messages_in_history_are_ignored():
    history = [ChatMessage("system", "old"), ChatMessage(U, "  "), ChatMessage(U, "real")]
    result = build_context(history, 4096)
    assert [m.content for m in result.messages[1:]] == ["real"]


def test_empty_history_and_empty_system_prompt():
    assert build_context([], 4096).messages == (ChatMessage("system", DEFAULT_SYSTEM_PROMPT),)
    assert build_context(chat(1), 4096, system_prompt="  ").messages[0].role == U


def test_custom_system_prompt_counts_against_the_budget():
    long_prompt = "p" * 2000
    with_it = build_context(chat(40, 100), 2048, system_prompt=long_prompt, reply_reserve=0)
    without = build_context(chat(40, 100), 2048, system_prompt="s", reply_reserve=0)
    assert len(with_it.messages) < len(without.messages)


@pytest.mark.parametrize("ctx", [256, 512, 4096, 32768])
def test_never_exceeds_the_window_for_any_size(ctx):
    result = build_context(chat(200, 150), ctx)
    assert result.estimated_tokens <= ctx
    assert result.messages[-1].role in (U, A) and result.messages[0].role == "system"
