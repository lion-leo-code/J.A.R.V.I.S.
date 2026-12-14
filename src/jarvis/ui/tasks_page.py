"""the tasks page: a plain to-do list kept in the data file on this computer."""

from __future__ import annotations

from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import QWidget

from jarvis.memory.personal import PersonalError, TaskStore
from jarvis.storage.db import StorageUnavailableError
from jarvis.ui.components import Button
from jarvis.ui.page_kit import AddRow, ItemList, ItemRow, PageScroll, Section


class TasksPage(PageScroll):
    def __init__(self, tasks: TaskStore, parent: QWidget | None = None) -> None:
        super().__init__("tasks", "your to-do list. you can also say add task ... in chat.", parent)
        self._tasks = tasks
        todo = Section("to do")
        self.todo_list = ItemList("nothing to do. add a task below.")
        todo.add(self.todo_list)
        self.adder = AddRow(["add a task"])
        self.adder.submitted.connect(self._add)
        todo.add(self.adder)
        self.add(todo)
        finished = Section("finished")
        self.done_list = ItemList("nothing finished yet.")
        finished.add(self.done_list)
        self.clear_button = Button("clear finished", "ghost")
        self.clear_button.clicked.connect(self._clear)
        finished.add(self.clear_button)
        self.add(finished)
        self.refresh()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self.refresh()

    def refresh(self) -> None:
        try:
            tasks = self._tasks.all()
        except StorageUnavailableError:
            self.say("the data file is locked. try again.")
            return
        self.todo_list.set_rows([
            ItemRow(t.text, "", [("done", "primary", lambda i=t.id: self._set(i, True)),
                                  ("delete", "ghost", lambda i=t.id: self._delete(i))])
            for t in tasks if not t.done])
        self.done_list.set_rows([
            ItemRow(t.text, "", [("undo", "ghost", lambda i=t.id: self._set(i, False)),
                                  ("delete", "ghost", lambda i=t.id: self._delete(i))], dim=True)
            for t in tasks if t.done])
        self.clear_button.setEnabled(self.done_list.count > 0 and any(t.done for t in tasks))

    def _run(self, action, done: str = "") -> bool:
        try:
            action()
        except PersonalError as exc:
            self.say(str(exc))
            return False
        except StorageUnavailableError:
            self.say("the data file is locked. try again.")
            return False
        self.say(done)
        self.refresh()
        return True

    def _add(self, values: list) -> None:
        if self._run(lambda: self._tasks.add(values[0]), "task added."):
            self.adder.clear()

    def _set(self, task_id: int, done: bool) -> None:
        self._run(lambda: self._tasks.set_done(task_id, done))

    def _delete(self, task_id: int) -> None:
        self._run(lambda: self._tasks.delete(task_id), "task deleted.")

    def _clear(self) -> None:
        self._run(self._tasks.clear_done, "finished tasks cleared.")
