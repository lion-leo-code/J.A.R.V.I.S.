"""teaching jarvis in plain words, with no model: "remember that ...", "what do you remember",
"forget ...". a strict grammar (like the hardware commands) so ordinary chat is never taken for
a teaching command. the user's own words are stored with their case kept."""

from __future__ import annotations

import re

from jarvis.core.secrets import looks_like_api_key
from jarvis.memory.learned import LearnedStore, NoteRejectedError
from jarvis.storage.db import StorageUnavailableError

TEACH = re.compile(
    r"^(?:(?:hey |hi |ok |okay )?jarvis[ ,]+)?(?:please |pls )?"
    r"(?:remember(?: that)?|note(?: that| down)?|learn that|keep in mind(?: that)?)\s*[:,-]?\s+(?P<text>.+)$",
    re.IGNORECASE | re.DOTALL,
)
FROM_NOW_ON = re.compile(r"^(?:(?:hey |hi |ok |okay )?jarvis[ ,]+)?(?P<text>from now on\b.+)$", re.IGNORECASE | re.DOTALL)
LIST = re.compile(
    r"^(?:(?:hey |hi |ok |okay )?jarvis[ ,]+)?(?:please )?(?:what (?:do you|have you|did you) (?:remember|learn(?:ed|t)?)|"
    r"what (?:have|did) i (?:told|tell) you|(?:show|list)(?: me)?(?: all)?(?: (?:my|your|the))? ?(?:notes|instructions|memory|memories)|"
    r"what(?:'s| is) in your memory)(?: so far| about me)?\s*[?.!]*$",
    re.IGNORECASE,
)
FORGET = re.compile(
    r"^(?:(?:hey |hi |ok |okay )?jarvis[ ,]+)?(?:please )?(?:forget|delete|remove)(?: about)?(?: that| the note| note)?\s+(?P<what>.+?)[.!]*$",
    re.IGNORECASE,
)
FORGET_ALL = re.compile(
    r"^(?:(?:hey |hi |ok |okay )?jarvis[ ,]+)?(?:please )?(?:forget everything(?: i (?:told|taught) you)?|"
    r"clear (?:all )?(?:your )?(?:notes|memory|instructions)|delete all (?:my )?(?:notes|instructions))\s*[.!]*$",
    re.IGNORECASE,
)
YES = frozenset({"yes", "y", "confirm", "yes forget everything", "confirm forget everything"})

VAGUE = frozenset({"it", "this", "that", "them", "him", "her", "about it", "all that", "that stuff"})
# phrases that belong to other commands handled elsewhere (never swallow them here)
NOT_MEMORY = ("groq", "api key", "my key", "conversation", "chat history", "the chat")


class MemoryCommands:
    def __init__(self, store: LearnedStore) -> None:
        self._store = store
        self._confirm_clear = False

    def handle(self, text: str) -> str | None:
        """returns jarvis's reply when `text` was a memory command, or None to carry on normally."""
        stripped = text.strip()
        if not stripped or len(stripped) > 700:
            return None
        if stripped.endswith("?") and not LIST.match(stripped):
            return None  # a question is chat, not teaching
        pending, self._confirm_clear = self._confirm_clear, False
        if pending and stripped.lower().strip(" .!") in YES:
            count = self._store.clear()
            return f"done. i forgot all {count} notes." if count else "there was nothing to forget."
        try:
            if FORGET_ALL.match(stripped):
                count = self._store.count()
                if not count:
                    return "i have no notes, so there is nothing to forget."
                self._confirm_clear = True
                return f"that would erase all {count} notes. say yes to confirm, or anything else to keep them."
            if LIST.match(stripped):
                return self._list()
            m = FORGET.match(stripped)
            if m and m.group("what").strip().lower() in VAGUE:
                return None
            if m and not any(w in stripped.lower() for w in NOT_MEMORY):
                return self._forget(m.group("what"))
            m = TEACH.match(stripped) or FROM_NOW_ON.match(stripped)
            if m:
                return self._teach(m.group("text"))
        except NoteRejectedError as exc:
            return str(exc)
        except StorageUnavailableError:
            return "the data file is locked, so i could not use my notes. try again."
        return None

    def _teach(self, text: str) -> str | None:
        if any(looks_like_api_key(token) for token in text.split()):
            raise NoteRejectedError("i will not store api keys or passwords as notes.")
        if len(text.split()) < 2:
            return None  # "remember me" is chat, not an instruction
        note, created = self._store.add(text)
        if not created:
            return f"i already know that (note {note.id})."
        return f"ok, i will remember that (note {note.id}). say forget {note.id} to undo it."

    def _list(self) -> str:
        notes = self._store.all()
        if not notes:
            return "i have no notes yet. tell me: remember that ..."
        shown = notes[-20:]
        lines = "\n".join(f"{n.id}. {n.text}" for n in shown)
        extra = f"\n(showing the latest 20 of {len(notes)})" if len(notes) > 20 else ""
        return f"here is what you asked me to remember:\n{lines}{extra}"

    def _forget(self, what: str) -> str:
        what = what.strip()
        number = re.fullmatch(r"(?:note |number |#)?(\d{1,6})", what, re.IGNORECASE)
        if number:
            note = self._store.get(int(number.group(1)))
            if note is None:
                return f"i have no note {number.group(1)}."
            self._store.delete([note.id])
            return f"forgot note {note.id}."
        found = self._store.find(what)
        if not found:
            return "i could not find a note about that. say what do you remember to see them."
        if len(found) > 5:
            return f"that matches {len(found)} notes. be more specific, or use a note number."
        self._store.delete([n.id for n in found])
        if len(found) == 1:
            return f"forgot note {found[0].id}."
        return f"forgot {len(found)} notes ({', '.join(str(n.id) for n in found)})."
