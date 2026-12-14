"""the chat service: turns a typed message into a streamed, saved reply.

it owns the current conversation, runs the provider on a worker thread, keeps the assistant
state honest (thinking while the model works, completed, error, offline when the provider is
not reachable), saves everything, and tells the ui what happened through signals. it never
imports the ui. all methods are called from the ui thread; the worker only emits signals.
"""

from __future__ import annotations

import contextlib
import dataclasses
import logging
import sqlite3
import threading
import time

from PySide6.QtCore import QObject, Qt, QTimer, Signal

from jarvis.agent.loop import AgentStream
from jarvis.ai.context import DEFAULT_SYSTEM_PROMPT, build_context
from jarvis.ai.errors import ModelNotFoundError, ProviderTimeoutError, ProviderUnavailableError
from jarvis.ai.provider import AIProvider
from jarvis.ai.types import (
    AUTH,
    ERROR,
    MODEL_MISSING,
    READY,
    UNREACHABLE,
    CancelToken,
    Chunk,
    GenerationOptions,
    ProviderStatus,
    Usage,
)
from jarvis.commands.runner import CommandRunner
from jarvis.core.config import AI
from jarvis.core.errors import AuthError, JarvisError, RateLimitedError, classify
from jarvis.core.state import AppState, AssistantState, InvalidStateTransitionError
from jarvis.memory.commands import MemoryCommands
from jarvis.memory.learned import LearnedStore, system_addition
from jarvis.memory.personal import Personal
from jarvis.storage.conversations import ConversationStore, StoredMessage
from jarvis.tools.executor import Approval, ApprovalRequest, ToolExecutor

S = AssistantState

NOTE_OLLAMA_DOWN = "ollama is not running. start ollama, then send your message again."
NOTE_TIMEOUT = "the model took too long to respond. try again, or raise the timeout in settings."
NOTE_EMPTY = "the model sent an empty reply. try again."
NOTE_NO_AI = "no ai model is connected. offline commands such as volume, brightness and screenshots still work."
NOTE_SAVE = "the message could not be saved, so it was not sent. the data file may be locked."
NOTE_TRIMMED = "older messages no longer fit in the model's memory, so they are not being sent with new ones."
NOTE_CLOUD_DOWN = "the cloud service is not reachable. check your connection, then send your message again."
NOTE_CLOUD_AUTH = "the cloud service rejected the api key. check the key, then restart jarvis."
NOTE_CLOUD_MODEL = "the model {model} is not offered by the cloud service. choose another cloud model in settings."
NOTE_MODEL_MISSING = "the model {model} is not installed. run: ollama pull {model}, or choose another model in settings."


class _Relay(QObject):
    """signals emitted from the worker thread; queued onto the ui thread by qt."""

    # only plain types cross threads: python objects in queued signals can crash pyside.
    chunk = Signal(int, str)
    finished = Signal(int, int, int)  # request, prompt tokens, completion tokens (-1 when unknown)
    failed = Signal(int)  # request; the exception waits in the service's mailbox
    health = Signal()  # the status waits in the relay's mailbox
    warmed = Signal()
    model = Signal(int, str)  # request, the model now being used
    phase = Signal(int, bool)  # request, a tool is running (True) or the model is thinking (False)
    approval = Signal()  # the request waits in the approver

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)  # owned by the service, so it is never deleted on a worker thread
        self.lock = threading.Lock()
        self.errors: dict[int, BaseException] = {}
        self.statuses: list[ProviderStatus] = []
        self._emit_lock = threading.Lock()
        self._open = True

    def close(self) -> None:
        """after this nothing is emitted any more. waits for an emit already in progress, so a worker
        thread can never touch the signals of an object that is about to be deleted (on windows that
        is an access violation, not a python error)."""
        with self._emit_lock:
            self._open = False

    def safe(self, signal, *args) -> None:
        with self._emit_lock:
            if not self._open:
                return
            try:
                signal.emit(*args)
            except RuntimeError:  # the service is already gone (jarvis is closing)
                pass


class UiApprover:
    """asks the user before a tool runs. `request` blocks the worker thread; the ui thread answers."""

    TIMEOUT = 120.0

    def __init__(self, relay: _Relay) -> None:
        self._relay = relay
        self._event = threading.Event()
        self._answer = Approval.DENY
        self.pending: ApprovalRequest | None = None
        self.cancelled = lambda: False  # replaced by the service with the live cancel flag

    def request(self, request: ApprovalRequest) -> Approval:
        self._event.clear()
        self._answer = Approval.DENY
        self.pending = request
        self._relay.safe(self._relay.approval)
        waited = 0.0
        while not self._event.wait(0.1):
            waited += 0.1
            if waited >= self.TIMEOUT or self.cancelled():
                break
        self.pending = None
        return self._answer if self._event.is_set() else Approval.DENY

    def answer(self, answer: Approval) -> None:
        self._answer = answer
        self._event.set()


FALLBACK_ERRORS = (RateLimitedError, ModelNotFoundError, ProviderUnavailableError)


def _run_stream(provider, relay: _Relay, request: int, messages, models, options, token) -> None:
    """the worker. it holds no reference to the service, which therefore always dies on the ui thread.
    `models` is tried in order; a model that fails before saying anything hands over to the next."""
    models = [models] if isinstance(models, str) else list(models)
    usage: Usage | None = None
    try:
        for position, model in enumerate(models):
            spoke = False
            try:
                if position:
                    relay.safe(relay.model, request, model)
                for chunk in provider.stream_chat(messages, model, options, token):
                    if chunk.text:
                        spoke = True
                        relay.safe(relay.chunk, request, chunk.text)
                    if chunk.done:
                        usage = chunk.usage
                break
            except FALLBACK_ERRORS:
                if spoke or getattr(provider, "acted", False) or position == len(models) - 1 or token.cancelled:
                    raise
        relay.safe(relay.finished, request, usage.prompt_tokens if usage else -1,
                   usage.completion_tokens if usage else -1)
    except BaseException as exc:  # noqa: BLE001 - reported to the ui thread, never lost
        try:
            with relay.lock:
                relay.errors[request] = exc
        except RuntimeError:
            return
        relay.safe(relay.failed, request)


class _TextStream:
    """a reply that is already written (a memory command's answer), shown like a model reply."""

    def __init__(self, text: str) -> None:
        self._text = text

    def stream_chat(self, messages, model, options, cancel):
        yield Chunk(text=self._text)
        yield Chunk(done=True)


class _CommandStream:
    """runs an offline command and presents its answer like a one-chunk model reply."""

    def __init__(self, runner: CommandRunner, intent) -> None:
        self._runner = runner
        self._intent = intent

    def stream_chat(self, messages, model, options, cancel):
        text = self._runner.run(self._intent, cancelled=lambda: cancel.cancelled)
        if not cancel.cancelled:
            yield Chunk(text=text)
            yield Chunk(done=True)


def _run_warmup(provider, relay: _Relay, model: str) -> None:
    with contextlib.suppress(Exception):  # warming up is a courtesy, never an error
        provider.warm_up(model)
    relay.safe(relay.warmed)


def _run_probe(provider, relay: _Relay, model: str) -> None:
    status = provider.health(model)
    try:
        with relay.lock:
            relay.statuses.append(status)
    except RuntimeError:
        return
    relay.safe(relay.health)


class ChatService(QObject):
    reply_started = Signal()
    approval_requested = Signal(str, str, str, bool, str)  # tool, what would happen, risk, can be remembered, detail
    reply_chunk = Signal(str)
    reply_finished = Signal(str)  # "complete" or "cancelled"
    reply_failed = Signal(str)  # a lowercase note for the user
    notice = Signal(str)
    status_changed = Signal(object)  # ProviderStatus
    usage_changed = Signal(int, int, float)  # context tokens used, context budget, tokens per second (0 = unknown)
    model_changed = Signal(str)  # the model that is answering (it can change when one is rate limited)
    warming_changed = Signal(bool)  # the local model is being loaded into memory
    conversation_changed = Signal(int)  # id of the current conversation, 0 for a new, empty one

    COMPLETED_PULSE_MS = 700
    ERROR_HOLD_MS = 2500
    HEALTH_POLL_MS = 10_000
    FLUSH_SECONDS = 1.5

    def __init__(self, provider: AIProvider | None, store: ConversationStore, state: AppState, ai: AI,
                 log: logging.Logger | None = None, commands: CommandRunner | None = None,
                 unavailable_note: str = "", tools: ToolExecutor | None = None,
                 learned: LearnedStore | None = None, personal: Personal | None = None) -> None:
        """`provider` may be None (no ai configured); offline commands still work, and anything
        else answers with `unavailable_note` saying why."""
        super().__init__()
        self._provider = provider
        self._commands = commands
        self._unavailable_note = unavailable_note or NOTE_NO_AI
        self._is_command = False
        self._store = store
        self._state = state
        self._ai = ai
        self._model = ai.active_model
        self._offered: tuple[str, ...] = ()  # models the cloud service says it offers
        self._log = log or logging.getLogger("jarvis.chat")
        self._relay = _Relay(self)
        self._tools = tools
        self._learned = learned
        self._personal = personal
        self._teaching = MemoryCommands(learned) if learned is not None else None
        self._approver = UiApprover(self._relay)
        if tools is not None:
            tools.approver = self._approver
        for signal, slot in ((self._relay.chunk, self._on_chunk), (self._relay.finished, self._on_finished),
                             (self._relay.failed, self._on_failed), (self._relay.health, self._on_health),
                             (self._relay.warmed, self._on_warmed), (self._relay.model, self._on_model),
                             (self._relay.phase, self._on_phase), (self._relay.approval, self._on_approval)):
            signal.connect(slot, Qt.ConnectionType.QueuedConnection)
        self._conversation: int | None = None
        self._request = 0
        self._token: CancelToken | None = None
        self._assistant_id = 0
        self._parts: list[str] = []
        self._last_flush = 0.0
        self._busy = False
        self._warming = False
        self._warmed = False
        self._first_chunk_at: float | None = None
        self._estimate = 0  # estimated tokens of what was last sent
        self._status: ProviderStatus | None = None
        self._warned_trim: set[int] = set()
        self._poll = QTimer(self)
        self._poll.setSingleShot(True)
        self._poll.timeout.connect(self.check_health)

    # -- read-only -----------------------------------------------------------------

    @property
    def busy(self) -> bool:
        return self._busy

    @property
    def status(self) -> ProviderStatus | None:
        return self._status

    @property
    def conversation_id(self) -> int | None:
        return self._conversation

    @property
    def _cloud(self) -> bool:
        return self._ai.provider == "cloud"

    @property
    def model(self) -> str:
        """the model that is (or was last) answering."""
        return self._model

    # -- lifecycle ----------------------------------------------------------------------

    def start(self) -> None:
        self._store.recover_interrupted()
        self.check_health()

    def set_provider(self, provider: AIProvider | None, unavailable_note: str = "") -> None:
        """switch the ai on, off or to another provider while jarvis is running (e.g. a key was just saved)."""
        if self._busy:
            self.cancel()
        old, self._provider = self._provider, provider
        if old is not None and old is not provider:
            with contextlib.suppress(Exception):
                old.close()
        self._unavailable_note = unavailable_note or NOTE_NO_AI
        self._warmed = self._warming = False
        self._status = None
        self._model = self._ai.active_model
        if provider is None:
            self._poll.stop()
        else:
            self.check_health()

    def stop(self) -> None:
        self.cancel()
        self._poll.stop()
        self._relay.close()  # late answers from probe and warm-up threads are dropped from here on

    def load_latest(self) -> list[StoredMessage]:
        """make the most recent conversation current and return its messages for display."""
        latest = self._store.latest()
        if latest is None:
            self._conversation = None
            return []
        self._conversation = latest.id
        return [m for m in self._store.messages(latest.id) if m.content.strip()]

    def new_conversation(self) -> bool:
        if self._busy:
            return False
        self._conversation = None
        self.conversation_changed.emit(0)
        self.usage_changed.emit(0, self._ai.context_tokens, 0.0)
        return True

    # -- sending ---------------------------------------------------------------------------

    def submit(self, text: str) -> bool:
        if self._busy or not text.strip():
            return False
        intent = self._commands.match(text) if self._commands is not None else None
        try:
            conversation = self._conversation or self._store.create().id
            self._conversation = conversation
            self._store.add_message(conversation, "user", text)
            taught = None
            if intent is None and self._teaching is not None:
                taught = self._teaching.handle(text)  # "remember that ...", answered with no model
            local = intent is not None or taught is not None
            if not local and self._provider is None:
                self.reply_failed.emit(self._unavailable_note)
                return False
            context = None
            if not local:
                history = self._store.chat_history(conversation)
                prompt = DEFAULT_SYSTEM_PROMPT
                if self._learned is not None:
                    notes = self._learned.relevant(text)
                    self._learned.touch(notes)
                    prompt += system_addition(notes)
                if self._personal is not None:
                    prompt += self._personal.profile.system_addition() + self._personal.contacts.system_addition(text)
                context = build_context(history, self._ai.context_tokens, prompt,
                                        reply_reserve=self._ai.reply_reserve_tokens)
            assistant = self._store.add_message(conversation, "assistant", "", status="streaming")
        except (JarvisError, sqlite3.Error, ValueError) as exc:
            self._log.warning("could not save a message: %s", exc.__class__.__name__)
            self.reply_failed.emit(NOTE_SAVE)
            return False
        if context is not None and context.trimmed and conversation not in self._warned_trim:
            self._warned_trim.add(conversation)
            self.notice.emit(NOTE_TRIMMED)

        self._request += 1
        self._assistant_id = assistant.id
        self._parts = []
        self._first_chunk_at = None
        self._is_command = local
        self._estimate = context.estimated_tokens if context is not None else 0
        self._last_flush = time.monotonic()
        self._token = CancelToken()
        self._approver.cancelled = lambda t=self._token: t.cancelled
        self._busy = True
        self._to_busy(S.EXECUTING if local else S.THINKING)
        self.reply_started.emit()
        chain = self._usable(self._ai.model_chain(text))
        if taught is not None:
            backend, messages = _TextStream(taught), []
        elif intent is not None:
            backend, messages = _CommandStream(self._commands, intent), []
        else:
            backend, messages = self._provider, context.messages
            if self._tools is not None and getattr(self._provider, "supports_tools", False):
                request = self._request
                backend = AgentStream(self._provider, self._tools,
                                      lambda running, r=request: self._relay.safe(self._relay.phase, r, running))
            self._announce_model(chain[0])
        options = GenerationOptions(num_ctx=self._ai.context_tokens)
        threading.Thread(
            target=_run_stream,
            args=(backend, self._relay, self._request, messages, chain, options, self._token),
            name="chat-worker", daemon=True,
        ).start()
        return True

    def cancel(self) -> bool:
        """stop the reply that is being written. what arrived so far is kept."""
        if not self._busy:
            return False
        if self._token is not None:
            self._token.cancel()
        self._request += 1  # anything still in flight from the worker is now stale
        text = "".join(self._parts)
        self._store.update_message(self._assistant_id, content=text, status="cancelled")
        self._busy = False
        self._set_state(S.IDLE)
        self.reply_finished.emit("cancelled")
        return True

    # -- results, back on the ui thread ----------------------------------------------------------

    def answer_approval(self, answer: str) -> None:
        """the user's answer to an approval request: once, session or deny."""
        try:
            choice = Approval(answer)
        except ValueError:
            choice = Approval.DENY
        self._approver.answer(choice)

    def _on_approval(self) -> None:
        request = self._approver.pending
        if request is not None:
            self.approval_requested.emit(request.tool, request.summary, request.risk, request.can_remember, request.detail)

    def _on_phase(self, request: int, running: bool) -> None:
        if request != self._request or not self._busy:
            return
        self._set_state(S.EXECUTING if running else S.THINKING)

    def _usable(self, chain: list[str]) -> list[str]:
        """drop models the service is known not to offer (retired or not on this plan)."""
        if self._offered:
            offered = [m for m in chain if m in self._offered]
            if offered:
                return offered
        return chain

    def _announce_model(self, model: str) -> None:
        if model != self._model:
            self._model = model
            self.model_changed.emit(model)

    def _on_model(self, request: int, model: str) -> None:
        if request == self._request and self._busy:
            self._announce_model(model)

    def _on_chunk(self, request: int, text: str) -> None:
        if request != self._request or not self._busy:
            return
        self._parts.append(text)
        now = time.monotonic()
        if self._first_chunk_at is None:
            self._first_chunk_at = now
        if now - self._last_flush >= self.FLUSH_SECONDS:  # keep what has arrived safe if jarvis dies
            self._last_flush = now
            self._store.update_message(self._assistant_id, content="".join(self._parts))
        self.reply_chunk.emit(text)

    def _on_finished(self, request: int, prompt_tokens: int, tokens: int) -> None:
        if request != self._request or not self._busy:
            return
        text = "".join(self._parts)
        self._busy = False
        if not text.strip():
            self._store.update_message(self._assistant_id, content="", status="error")
            self._fail(NOTE_EMPTY, S.ERROR)
            return
        self._store.update_message(self._assistant_id, content=text, status="complete",
                                   tokens=tokens if tokens >= 0 else None)
        self._set_state(S.COMPLETED)
        if not self._is_command:
            self._report_usage(text, prompt_tokens, tokens)
        self.reply_finished.emit("complete")
        QTimer.singleShot(self.COMPLETED_PULSE_MS, self._settle)

    def _report_usage(self, text: str, prompt_tokens: int, completion_tokens: int) -> None:
        """how full the model's memory is, and how fast it wrote. real counts when the provider
        gives them, otherwise the same estimate used for trimming."""
        reply = completion_tokens if completion_tokens >= 0 else int(len(text) / 3.2)
        used = (prompt_tokens + reply) if prompt_tokens > 0 else (self._estimate + reply)
        speed = 0.0
        if self._first_chunk_at is not None:
            seconds = time.monotonic() - self._first_chunk_at
            if seconds >= 0.25 and reply > 1:
                speed = reply / seconds
        self.usage_changed.emit(used, self._ai.context_tokens, speed)

    def _on_failed(self, request: int) -> None:
        with self._relay.lock:
            exc = self._relay.errors.pop(request, None)
            for old in [r for r in self._relay.errors if r < self._request]:
                del self._relay.errors[old]  # errors of cancelled requests are never read
        if exc is None or request != self._request or not self._busy:
            return
        self._busy = False
        self._store.update_message(self._assistant_id, content="".join(self._parts), status="error")
        info = classify(exc)
        self._log.warning("reply failed: %s (%s)", info.code, info.detail)
        if isinstance(exc, ProviderUnavailableError):
            self._apply_status(ProviderStatus(UNREACHABLE, detail=info.detail))
            self.reply_failed.emit(NOTE_CLOUD_DOWN if self._cloud else NOTE_OLLAMA_DOWN)
            return
        if isinstance(exc, AuthError):
            self._apply_status(ProviderStatus(AUTH, detail=info.detail))
            self._fail(NOTE_CLOUD_AUTH, S.ERROR)
            return
        if isinstance(exc, ModelNotFoundError):
            self._apply_status(ProviderStatus(MODEL_MISSING, detail=info.detail))
            note = NOTE_CLOUD_MODEL if self._cloud else NOTE_MODEL_MISSING
            self._fail(note.format(model=self._ai.active_model), S.ERROR)
            return
        note = NOTE_TIMEOUT if isinstance(exc, ProviderTimeoutError) else info.user_message
        self._fail(note, S.ERROR)

    def _fail(self, note: str, state: AssistantState) -> None:
        self._set_state(state)
        self.reply_failed.emit(note)
        QTimer.singleShot(self.ERROR_HOLD_MS, self._settle)

    def _settle(self) -> None:
        """after the completed pulse or the error hold, go back to resting."""
        if not self._busy and self._state.state in (S.COMPLETED, S.ERROR):
            self._set_state(S.IDLE)

    # -- provider health -----------------------------------------------------------------------------

    def check_health(self) -> None:
        if self._provider is None:
            return
        if self._busy:
            self._poll.start(self.HEALTH_POLL_MS)
            return

        threading.Thread(target=_run_probe, args=(self._provider, self._relay, self._ai.active_model),
                         name="chat-health", daemon=True).start()

    def _on_health(self) -> None:
        with self._relay.lock:
            status = self._relay.statuses.pop() if self._relay.statuses else None
            self._relay.statuses.clear()
        if status is not None and not self._busy and self._provider is not None:  # late answers of an old provider are dropped
            self._apply_status(status)

    def _apply_status(self, status: ProviderStatus) -> None:
        if self._cloud and status.models:
            self._offered = tuple(status.models)
            usable = self._usable(self._ai.model_chain(""))
            if status.state == MODEL_MISSING and usable[0] in self._offered:
                # the first-choice model is gone, but another model in the chain works: carry on with it
                status = dataclasses.replace(status, state=READY)
            if usable[0] in self._offered:
                self._announce_model(usable[0])
        changed = self._status is None or self._status.state != status.state
        self._status = status
        if status.state in (READY, MODEL_MISSING):
            if self._state.state is S.OFFLINE:  # the provider came back: wake up again
                self._set_state(S.INITIALISING)
                self._set_state(S.IDLE)
        elif status.state in (UNREACHABLE, ERROR, AUTH) and not self._busy and self._state.state is not S.OFFLINE:
            self._set_state(S.OFFLINE)
        if status.state == READY:
            self._poll.stop()
        else:
            self._poll.start(self.HEALTH_POLL_MS)  # keep looking until it is ready
        if status.state == UNREACHABLE:
            self._warmed = False  # a restarted server has forgotten the model
        if changed:
            self.status_changed.emit(status)
        if status.state == READY:
            self._maybe_warm_up()

    def _maybe_warm_up(self) -> None:
        """a local model takes a long time to load on the first request, so load it early."""
        warm = getattr(self._provider, "warm_up", None)
        if self._provider is None or self._warmed or self._warming or self._cloud or not self._ai.warm_up or warm is None:
            return
        self._warming = True
        self.warming_changed.emit(True)
        threading.Thread(target=_run_warmup, args=(self._provider, self._relay, self._ai.active_model),
                         name="chat-warmup", daemon=True).start()

    def _on_warmed(self) -> None:
        self._warming = False
        self._warmed = True
        self.warming_changed.emit(False)

    # -- state helpers -----------------------------------------------------------------------------------

    def _to_busy(self, target: AssistantState) -> None:
        if self._state.state is S.OFFLINE:  # the provider was down: wake up (a command needs no provider)
            self._set_state(S.INITIALISING)
            self._set_state(S.IDLE)
        self._set_state(target)

    def _set_state(self, target: AssistantState) -> None:
        try:
            self._state.set(target)
        except InvalidStateTransitionError:
            self._log.debug("ignored state change to %s from %s", target.value, self._state.state.value)
