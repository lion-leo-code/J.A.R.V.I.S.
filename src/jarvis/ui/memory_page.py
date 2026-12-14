"""the memory page: everything jarvis stores about the user, in one place, editable.
name and what to call you, instructions it learned, contacts, shortcuts. it all sits in the data
file on this computer; nothing here leaves it. the page reloads whenever it is shown."""

from __future__ import annotations

from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import QWidget

from jarvis.memory.learned import LearnedStore, NoteRejectedError
from jarvis.memory.personal import Personal, PersonalError
from jarvis.storage.db import StorageUnavailableError
from jarvis.ui.components import Button, Label, TextInput
from jarvis.ui.page_kit import AddRow, ItemList, ItemRow, PageScroll, Section

LOCKED = "the data file is locked. try again."


class MemoryPage(PageScroll):
    def __init__(self, personal: Personal, learned: LearnedStore, parent: QWidget | None = None) -> None:
        super().__init__("memory", "everything jarvis keeps about you. it is stored only on this computer, "
                         "and you can change or delete any of it here or by asking in chat.", parent)
        self._personal = personal
        self._learned = learned

        about = Section("about you", "jarvis uses your name in its answers. leave a box empty to forget it.")
        self.name_input = TextInput("your name")
        self.nick_input = TextInput("what should i call you?")
        self.save_about = Button("save", "primary")
        about.add(Label("name", tone="muted"))
        about.add(self.name_input)
        about.add(Label("call me", tone="muted"))
        about.add(self.nick_input)
        about.add(self.save_about)
        self.save_about.clicked.connect(self._save_about)
        self.add(about)

        self.notes_list = ItemList("nothing yet. say remember that ... in chat, or add one here.")
        notes = Section("instructions and notes", "things you asked jarvis to remember. notes that start with "
                        "always or never are followed every time.")
        notes.add(self.notes_list)
        self.notes_add = AddRow(["remember that ..."])
        self.notes_add.submitted.connect(self._add_note)
        notes.add(self.notes_add)
        self.add(notes)

        self.contacts_list = ItemList("no contacts yet. save one here or say: save contact priya priya@example.com")
        contacts = Section("contacts", "so you can say email priya instead of typing the address.")
        contacts.add(self.contacts_list)
        self.contacts_add = AddRow(["name", "email address"])
        self.contacts_add.submitted.connect(self._add_contact)
        contacts.add(self.contacts_add)
        self.add(contacts)

        self.shortcuts_list = ItemList("no shortcuts yet. say: shortcut gm = open gmail")
        shortcuts = Section("shortcuts", "a short phrase that stands for a longer command. type the phrase, "
                            "and jarvis does the command.")
        shortcuts.add(self.shortcuts_list)
        self.shortcuts_add = AddRow(["phrase", "what it should do"])
        self.shortcuts_add.submitted.connect(self._add_shortcut)
        shortcuts.add(self.shortcuts_add)
        self.add(shortcuts)

        self.refresh()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self.refresh()

    # -- loading -------------------------------------------------------------------------

    def refresh(self) -> None:
        try:
            self.name_input.setText(self._personal.profile.get("name"))
            self.nick_input.setText(self._personal.profile.get("nickname"))
            self.notes_list.set_rows([
                ItemRow(n.text, "pinned: followed every time" if n.pinned else "",
                        [("delete", "ghost", lambda i=n.id: self._delete_note(i))])
                for n in self._learned.all()])
            self.contacts_list.set_rows([
                ItemRow(c.name, c.email, [("delete", "ghost", lambda i=c.id: self._delete_contact(i))])
                for c in self._personal.contacts.all()])
            self.shortcuts_list.set_rows([
                ItemRow(s.phrase, f"does: {s.target}", [("delete", "ghost", lambda i=s.id: self._delete_shortcut(i))])
                for s in self._personal.shortcuts.all()])
        except StorageUnavailableError:
            self.say(LOCKED)

    # -- actions -------------------------------------------------------------------------

    def _run(self, action, done: str = "") -> bool:
        try:
            action()
        except (PersonalError, NoteRejectedError) as exc:
            self.say(str(exc))
            return False
        except StorageUnavailableError:
            self.say(LOCKED)
            return False
        self.say(done)
        self.refresh()
        return True

    def _save_about(self) -> None:
        def save() -> None:
            self._personal.profile.set("name", self.name_input.text())
            self._personal.profile.set("nickname", self.nick_input.text())
        self._run(save, "saved.")

    def _add_note(self, values: list) -> None:
        if self._run(lambda: self._learned.add(values[0]), "i will remember that."):
            self.notes_add.clear()

    def _delete_note(self, note_id: int) -> None:
        self._run(lambda: self._learned.delete([note_id]), "forgotten.")

    def _add_contact(self, values: list) -> None:
        if self._run(lambda: self._personal.contacts.add(values[0], values[1]), "contact saved."):
            self.contacts_add.clear()

    def _delete_contact(self, contact_id: int) -> None:
        self._run(lambda: self._personal.contacts.delete(contact_id), "contact deleted.")

    def _add_shortcut(self, values: list) -> None:
        if self._run(lambda: self._personal.shortcuts.add(values[0], values[1]), "shortcut saved."):
            self.shortcuts_add.clear()

    def _delete_shortcut(self, shortcut_id: int) -> None:
        self._run(lambda: self._personal.shortcuts.delete(shortcut_id), "shortcut deleted.")
