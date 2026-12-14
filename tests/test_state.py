import pytest

from jarvis.core.errors import ErrorCategory, classify
from jarvis.core.events import EventBus
from jarvis.core.state import AppState, AssistantState, InvalidStateTransitionError, StateChanged

S = AssistantState


def make():
    bus, seen = EventBus(), []
    bus.subscribe(StateChanged, seen.append)
    return AppState(bus), seen


def test_starts_offline():
    state, _ = make()
    assert state.state is S.OFFLINE


def test_normal_lifecycle_publishes_each_change_in_order():
    state, seen = make()
    for nxt in (S.INITIALISING, S.IDLE, S.THINKING, S.EXECUTING, S.COMPLETED, S.IDLE):
        assert state.set(nxt) is True
    assert [(e.old, e.new) for e in seen] == [
        (S.OFFLINE, S.INITIALISING),
        (S.INITIALISING, S.IDLE),
        (S.IDLE, S.THINKING),
        (S.THINKING, S.EXECUTING),
        (S.EXECUTING, S.COMPLETED),
        (S.COMPLETED, S.IDLE),
    ]


def test_same_state_is_a_noop_without_event():
    state, seen = make()
    state.set(S.INITIALISING)
    assert state.set(S.INITIALISING) is False
    assert len(seen) == 1


@pytest.mark.parametrize(
    ("start_path", "illegal"),
    [
        ([], S.THINKING),  # offline cannot jump to thinking
        ([], S.IDLE),
        ([S.INITIALISING], S.EXECUTING),
        ([S.INITIALISING, S.IDLE], S.COMPLETED),
    ],
)
def test_invalid_transitions_raise_and_leave_state_unchanged(start_path, illegal):
    state, seen = make()
    for s in start_path:
        state.set(s)
    before, events_before = state.state, len(seen)
    with pytest.raises(InvalidStateTransitionError):
        state.set(illegal)
    assert state.state is before
    assert len(seen) == events_before


def test_offline_is_reachable_from_every_state():
    for path in ([S.INITIALISING], [S.INITIALISING, S.IDLE], [S.INITIALISING, S.ERROR]):
        state, _ = make()
        for s in path:
            state.set(s)
        state.set(S.OFFLINE)
        assert state.state is S.OFFLINE


def test_error_can_recover_to_idle():
    state, _ = make()
    for s in (S.INITIALISING, S.IDLE, S.ERROR, S.IDLE):
        state.set(s)
    assert state.state is S.IDLE


def test_invalid_transition_is_classified_as_defect():
    state, _ = make()
    with pytest.raises(InvalidStateTransitionError) as caught:
        state.set(S.THINKING)
    assert classify(caught.value).category is ErrorCategory.DEFECT


def test_state_values_are_lowercase_labels():
    assert all(s.value == s.value.lower() for s in S)


def test_failing_subscriber_does_not_stop_state_change():
    bus = EventBus()
    bus.subscribe(StateChanged, lambda _e: 1 / 0)
    state = AppState(bus)
    state.set(S.INITIALISING)
    assert state.state is S.INITIALISING