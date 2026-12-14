"""plain-words commands for the personal stores, answered with no model: "my name is ...",
"call me ...", "save contact ...", "shortcut gm = ...", "add task ...". strict grammars, so ordinary
chat is never mistaken for a command. what the user typed is stored with its case kept."""

from __future__ import annotations

import re

from jarvis.memory.personal import Personal, PersonalError
from jarvis.storage.db import StorageUnavailableError

_LEAD = r"^(?:(?:hey |hi |ok |okay )?jarvis[ ,]+)?(?:please |pls )?"
_NAME = r"(?P<n>[^\W\d_][\w.'-]*(?: [\w.'-]+){0,2})"
_EMAIL = r"(?<![\w.])(?P<e>[^\s@<>,;]+@[^\s@<>,;]+\.[^\s@<>,;]*[^\s@<>,;.!])"

MY_NAME = re.compile(_LEAD + r"my (?:full )?name is " + _NAME + r"\s*[.!]*$", re.IGNORECASE)
CALL_ME = re.compile(_LEAD + r"(?:(?:you can |i want you to |i'd like you to )?call me|address me as|i go by|refer to me as) "
                     + _NAME + r"\s*[.!]*$", re.IGNORECASE)
ASK_NAME = re.compile(_LEAD + r"(?:what(?:'s| is) my name|what do you call me|do you know my name)\s*\??$", re.IGNORECASE)
FORGET_ME = re.compile(_LEAD + r"(?:forget my name|stop calling me .+)\s*[.!]*$", re.IGNORECASE)

SAVE_CONTACT = re.compile(_LEAD + r"(?:save|add|new)(?: a)?(?: new)? contact:? " + _NAME
                          + r"(?:'s)?(?: email| at| as| is|:|=|-)? ?" + _EMAIL + r"\s*[.!]*$", re.IGNORECASE)
EMAIL_IS = re.compile(_LEAD + r"" + _NAME + r"'s (?:email|e-mail|email address) is " + _EMAIL + r"\s*[.!]*$", re.IGNORECASE)
DROP_CONTACT = re.compile(_LEAD + r"(?:forget|delete|remove) contact (?P<n>.+?)\s*[.!]*$", re.IGNORECASE)
LIST_CONTACTS = re.compile(_LEAD + r"(?:list|show)(?: me)?(?: all)?(?: my)? contacts|who are my contacts\s*[?.!]*$", re.IGNORECASE)

SHORTCUT = re.compile(_LEAD + r"(?:(?:create|add|save|new) )?shortcut:? (?P<p>.+?)\s*(?:=|->|=>|means|:)\s*(?P<t>.+?)\s*$", re.IGNORECASE)
WHEN_I_SAY = re.compile(_LEAD + r"when i say [\"']?(?P<p>[^\"',]+?)[\"']?,\s*(?:please )?(?:(?:do|run|say) )?(?P<t>.+?)\s*$", re.IGNORECASE)
DROP_SHORTCUT = re.compile(_LEAD + r"(?:forget|delete|remove) shortcut (?P<p>.+?)\s*[.!]*$", re.IGNORECASE)
LIST_SHORTCUTS = re.compile(_LEAD + r"(?:list|show)(?: me)?(?: all)?(?: my)? shortcuts\s*[?.!]*$", re.IGNORECASE)

ADD_TASK = re.compile(_LEAD + r"(?:add|new|create)(?: a)?(?: new)? (?:task|todo|to-do|to do)\s*[:,-]?\s+(?P<t>.+?)\s*$", re.IGNORECASE)
FINISH_TASK = re.compile(_LEAD + r"(?:done|finish|finished|complete|completed|tick off|check off)(?: with)?(?: task)? #?(?P<id>\d{1,6})\s*[.!]*$", re.IGNORECASE)
DROP_TASK = re.compile(_LEAD + r"(?:delete|remove|cancel) task #?(?P<id>\d{1,6})\s*[.!]*$", re.IGNORECASE)
LIST_TASKS = re.compile(_LEAD + r"(?:(?:list|show)(?: me)?(?: all)?(?: my)? (?:tasks|todos|to-dos|to do list|to-do list)|"
                        r"what(?:'s| is| are)(?: on)? my (?:tasks|todos|to-dos|to do list|to-do list))\s*[?.!]*$", re.IGNORECASE)
CLEAR_DONE = re.compile(_LEAD + r"clear (?:the )?(?:finished|done|completed) tasks\s*[.!]*$", re.IGNORECASE)

_NOT_NAMES = frozenset({"back", "later", "tomorrow", "now", "soon", "maybe", "when", "if", "after", "before"})


class PersonalCommands:
    def __init__(self, personal: Personal) -> None:
        self._p = personal

    def handle(self, text: str) -> str | None:
        """jarvis's reply when `text` was a command for the personal stores, else None."""
        stripped = text.strip()
        if not stripped or len(stripped) > 400:
            return None
        try:
            return self._route(stripped)
        except PersonalError as exc:
            return str(exc)
        except StorageUnavailableError:
            return "the data file is locked, so i could not do that. try again."

    def _route(self, text: str) -> str | None:
        p = self._p
        if ASK_NAME.match(text):
            name, nick = p.profile.get("name"), p.profile.get("nickname")
            if not (name or nick):
                return "i do not know your name yet. tell me: my name is ..."
            return f"your name is {name}. i call you {nick}." if name and nick else (
                f"your name is {name}." if name else f"i call you {nick}.")
        if FORGET_ME.match(text):
            p.profile.delete("name")
            p.profile.delete("nickname")
            return "ok, i forgot your name."
        if (m := MY_NAME.match(text)) and m.group("n").split()[0].lower() not in _NOT_NAMES:
            p.profile.set("name", m.group("n"))
            return f"nice to meet you, {m.group('n')}. say call me ... if you prefer another name."
        if (m := CALL_ME.match(text)) and m.group("n").split()[0].lower() not in _NOT_NAMES:
            p.profile.set("nickname", m.group("n"))
            return f"ok, i will call you {m.group('n')}."
        if LIST_CONTACTS.match(text):
            rows = p.contacts.all()
            if not rows:
                return "i have no contacts yet. say: save contact priya priya@example.com"
            return "your contacts:\n" + "\n".join(f"{c.name}: {c.email}" for c in rows)
        if (m := SAVE_CONTACT.match(text) or EMAIL_IS.match(text)):
            c = p.contacts.add(m.group("n"), m.group("e"))
            return f"saved {c.name} ({c.email})."
        if (m := DROP_CONTACT.match(text)):
            return f"forgot {m.group('n')}." if p.contacts.delete_named(m.group("n")) else "i have no contact by that name."
        if LIST_SHORTCUTS.match(text):
            rows = p.shortcuts.all()
            if not rows:
                return "i have no shortcuts yet. say: shortcut gm = open gmail"
            return "your shortcuts:\n" + "\n".join(f"{s.phrase} -> {s.target}" for s in rows)
        if (m := DROP_SHORTCUT.match(text)):
            return f"forgot shortcut {m.group('p')}." if p.shortcuts.delete_named(m.group("p")) else "i have no shortcut by that name."
        if (m := SHORTCUT.match(text) or WHEN_I_SAY.match(text)):
            s = p.shortcuts.add(m.group("p"), m.group("t"))
            return f"ok. when you say {s.phrase}, i will do: {s.target}"
        if LIST_TASKS.match(text):
            rows = p.tasks.all()
            if not rows:
                return "your task list is empty. say: add task ..."
            return "your tasks:\n" + "\n".join(f"{t.id}. [{'x' if t.done else ' '}] {t.text}" for t in rows)
        if CLEAR_DONE.match(text):
            return f"cleared {p.tasks.clear_done()} finished tasks."
        if (m := ADD_TASK.match(text)):
            t = p.tasks.add(m.group("t"))
            return f"added task {t.id}. say done {t.id} when it is finished."
        if (m := FINISH_TASK.match(text)):
            return f"marked task {m.group('id')} as done." if p.tasks.set_done(int(m.group("id")), True) else f"i have no task {m.group('id')}."
        if (m := DROP_TASK.match(text)):
            return f"deleted task {m.group('id')}." if p.tasks.delete(int(m.group("id"))) else f"i have no task {m.group('id')}."
        return None
