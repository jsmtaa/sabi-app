"""TriggerMachine: the pure hold / tap / double-press state machine."""

from __future__ import annotations

import pytest

from sabi.input.triggers import Action, State, TriggerMachine

START, FINISH, DISCARD = Action.START, Action.FINISH, Action.DISCARD

# Binary-exact numbers so threshold comparisons are exact.
HOLD = 0.25
WINDOW = 0.5
CAP = 10.0


@pytest.fixture
def m() -> TriggerMachine:
    return TriggerMachine(hold_threshold_s=HOLD, double_press_window_s=WINDOW, max_recording_s=CAP)


def latch(m: TriggerMachine, t0: float = 0.0) -> None:
    """Drive ``m`` into LATCHED starting at ``t0``."""
    assert m.key_down(t0) == [START]
    assert m.key_up(t0 + 0.125) == []
    assert m.key_down(t0 + 0.25) == []
    assert m.key_up(t0 + 0.375) == []
    assert m.state is State.LATCHED


def test_starts_idle(m):
    assert m.state is State.IDLE
    assert not m.recording
    assert m.deadline() is None
    assert m.tick(100.0) == []


def test_hold_to_talk(m):
    assert m.key_down(1.0) == [START]
    assert m.state is State.HELD and m.recording and m.key_is_down
    assert m.key_up(2.0) == [FINISH]
    assert m.state is State.IDLE and not m.recording


def test_release_exactly_at_threshold_is_a_hold(m):
    assert m.key_down(1.0) == [START]
    assert m.key_up(1.0 + HOLD) == [FINISH]
    assert m.state is State.IDLE


def test_release_just_under_threshold_is_a_tap(m):
    m.key_down(1.0)
    assert m.key_up(1.0 + HOLD - 0.001) == []
    assert m.state is State.TAPPED
    assert m.recording  # still recording while waiting for a second press


def test_tap_alone_is_discarded_when_window_expires(m):
    m.key_down(0.0)
    m.key_up(0.125)
    assert m.deadline() == 0.125 + WINDOW
    assert m.tick(0.125 + WINDOW - 0.001) == []
    assert m.state is State.TAPPED
    assert m.tick(0.125 + WINDOW) == [DISCARD]
    assert m.state is State.IDLE
    assert m.tick(50.0) == []  # nothing more


def test_late_second_press_discards_then_starts_new_recording(m):
    m.key_down(0.0)
    m.key_up(0.125)
    # no tick in between: the press itself applies the expired window
    assert m.key_down(0.125 + WINDOW + 0.1) == [DISCARD, START]
    assert m.state is State.HELD
    assert m.key_up(0.125 + WINDOW + 1.0) == [FINISH]


def test_double_press_latches_and_next_press_finishes(m):
    latch(m)
    assert m.recording and not m.key_is_down
    assert m.tick(5.0) == []
    assert m.key_down(5.0) == [FINISH]
    assert m.state is State.WAIT_RELEASE and not m.recording
    assert m.key_up(5.125) == []
    assert m.state is State.IDLE
    # and a fresh press starts a new recording
    assert m.key_down(6.0) == [START]


def test_long_second_press_still_latches(m):
    m.key_down(0.0)
    m.key_up(0.125)
    assert m.key_down(0.25) == []
    assert m.state is State.LATCH_HELD
    assert m.key_up(3.0) == []  # held well past the hold threshold
    assert m.state is State.LATCHED
    assert m.recording


@pytest.mark.parametrize(
    "setup, state",
    [
        (lambda m: m.key_down(0.0), State.HELD),
        (lambda m: (m.key_down(0.0), m.key_up(0.125), m.key_down(0.25)), State.LATCH_HELD),
        (lambda m: (latch(m), m.key_down(2.0)), State.WAIT_RELEASE),
    ],
    ids=["held", "latch_held", "wait_release"],
)
def test_auto_repeat_is_ignored(m, setup, state):
    setup(m)
    assert m.state is state
    for i in range(1, 20):
        assert m.key_down(2.0 + i * 0.03) == []
        assert m.state is state


def test_auto_repeat_while_holding_still_finishes_on_release(m):
    m.key_down(0.0)
    for i in range(1, 10):
        m.key_down(i * 0.03)
    assert m.key_up(1.0) == [FINISH]


@pytest.mark.parametrize(
    "setup, state",
    [
        (lambda m: None, State.IDLE),
        (lambda m: (m.key_down(0.0), m.key_up(0.125)), State.TAPPED),
        (latch, State.LATCHED),
    ],
    ids=["idle", "tapped", "latched"],
)
def test_stray_key_up_is_ignored(m, setup, state):
    setup(m)
    assert m.key_up(0.4) == []
    assert m.state is state


def test_cap_while_held_finishes_then_swallows_release(m):
    m.key_down(0.0)
    assert m.deadline() == CAP
    assert m.tick(CAP - 0.001) == []
    assert m.tick(CAP) == [FINISH]  # FINISH, never DISCARD
    assert m.state is State.WAIT_RELEASE
    assert m.key_down(CAP + 0.1) == []  # auto-repeat
    assert m.key_up(CAP + 1.0) == []
    assert m.state is State.IDLE


def test_cap_applied_by_late_key_up(m):
    m.key_down(0.0)
    assert m.key_up(CAP + 5.0) == [FINISH]  # exactly one FINISH
    assert m.state is State.IDLE


def test_cap_while_latched(m):
    latch(m)
    assert m.deadline() == CAP  # measured from the first key-down
    assert m.tick(CAP) == [FINISH]
    assert m.state is State.IDLE  # key is up, nothing to swallow
    assert m.key_down(CAP + 1) == [START]


def test_cap_while_latch_held(m):
    m.key_down(0.0)
    m.key_up(0.125)
    m.key_down(0.25)
    assert m.tick(CAP) == [FINISH]
    assert m.state is State.WAIT_RELEASE
    assert m.key_up(CAP + 1) == []
    assert m.state is State.IDLE


def test_cap_shorter_than_tap_window():
    m = TriggerMachine(hold_threshold_s=0.25, double_press_window_s=5.0, max_recording_s=1.0)
    m.key_down(0.0)
    m.key_up(0.125)
    assert m.deadline() == 1.0
    assert m.tick(1.0) == [FINISH]


def test_deadline_is_none_when_not_recording(m):
    latch(m)
    m.key_down(2.0)  # finish -> WAIT_RELEASE
    assert m.deadline() is None


@pytest.mark.parametrize(
    "setup, was_recording, after",
    [
        (lambda m: None, False, State.IDLE),
        (lambda m: m.key_down(0.0), True, State.WAIT_RELEASE),
        (lambda m: (m.key_down(0.0), m.key_up(0.125)), True, State.IDLE),
        (lambda m: (m.key_down(0.0), m.key_up(0.125), m.key_down(0.25)), True, State.WAIT_RELEASE),
        (latch, True, State.IDLE),
        (lambda m: (latch(m), m.key_down(2.0)), False, State.WAIT_RELEASE),
    ],
    ids=["idle", "held", "tapped", "latch_held", "latched", "wait_release"],
)
def test_cancel_in_each_state(m, setup, was_recording, after):
    setup(m)
    assert m.cancel() is was_recording
    assert m.state is after
    assert not m.recording
    assert m.deadline() is None
    # no event of its own afterwards: release (if any) is swallowed, ticks do nothing
    assert m.tick(1000.0) == []
    assert m.key_up(1000.0) == []
    assert m.state is State.IDLE
    assert m.key_down(1001.0) == [START]


def test_reset_forgets_key_down(m):
    m.key_down(0.0)
    m.reset()
    assert m.state is State.IDLE
    assert m.key_down(1.0) == [START]
