"""sample conversation for trying the interface without a model (python -m jarvis --mock)."""

from __future__ import annotations

from jarvis.ui.conversation import Message


def mock_conversation() -> list[Message]:
    return [
        Message("system", "mock conversation: no model is connected yet"),
        Message("user", "What's on my calendar tomorrow?"),
        Message(
            "assistant",
            "You have three events tomorrow:\n"
            "  09:30  Standup with Priya\n"
            "  13:00  Lunch with Akshay\n"
            "  16:00  Dentist (Dr. Mehta)\n"
            "The lunch overlaps nothing, but the dentist is 40 minutes from your 15:00 call.",
        ),
        Message("user", "Move the dentist to Friday."),
        Message("assistant", "Done. I moved Dentist (Dr. Mehta) to Friday at 16:00."),
        Message("user", "Write me a python one-liner that reverses a string, and explain it."),
        Message(
            "assistant",
            "Here it is:\n\n    reversed_text = text[::-1]\n\n"
            "The slice [::-1] walks the string from the end to the start with a step of -1, "
            "so the last character comes first. It works on any sequence, including lists "
            "and tuples, and it creates a new object instead of changing the original. "
            "For a very long string this copies every character once, which is fast enough "
            "for almost any realistic input.",
        ),
        Message("user", "thanks"),
        Message("assistant", "Anytime."),
    ]