"""ties the router to the tool executor: text in, a ready-to-show reply out. no ai involved."""

from __future__ import annotations

from jarvis.commands.router import CommandRouter, Intent
from jarvis.tools.base import ToolContext
from jarvis.tools.executor import ToolExecutor


class CommandRunner:
    def __init__(self, executor: ToolExecutor, router: CommandRouter | None = None) -> None:
        self.executor = executor
        self.router = router or CommandRouter()

    def match(self, text: str) -> Intent | None:
        return self.router.match(text)

    def run(self, intent: Intent, cancelled=lambda: False) -> str:
        """run the command the user typed. returns the sentence to show them."""
        result = self.executor.run(intent.tool, dict(intent.args), ToolContext(cancelled=cancelled),
                                   user_initiated=True)
        return result.output if result.ok else result.error
