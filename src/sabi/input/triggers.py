"""Hold / tap / double-press trigger logic as a pure state machine.

No keyboard, mic, threads or clocks in here: feed it key events and timestamps
(seconds, any monotonic clock) and it tells you what to do. QA can unit-test it
directly.

    m = TriggerMachine(hold_threshold_s=0.3, double_press_window_s=0.4, max_recording_s=300)
    m.key_down(0.00)   -> [Action.START]    (start recording right away)
    m.key_up(0.10)     -> []                (short tap: wait for a second press)
    m.key_down(0.30)   -> []                (second press in window: latched)
    m.key_up(0.40)     -> []
    m.key_down(5.00)   -> [Action.FINISH]   (third press ends the latched recording)
    m.key_up(5.10)     -> []

Each method returns the list of actions to perform, in order (usually zero or
one; e.g. a press arriving after an expired tap window gives [DISCARD, START]).

Timeouts (tap window expiry, safety cap) fire on ``tick(now)`` or on the next key event.
``deadline()`` returns the next time a tick could change anything, so a driver
can sleep until then.

States
------
IDLE          nothing happening
HELD          first press is down; recording. Up >= hold threshold -> FINISH,
              up < threshold -> TAPPED
TAPPED        short tap released; still recording while we wait for a second
              press. Press in window -> LATCH_HELD; window expires -> DISCARD
LATCH_HELD    second press is down; latched mode chosen. Up -> LATCHED
LATCHED       hands-free recording. Next press -> FINISH, then WAIT_RELEASE
WAIT_RELEASE  recording is over but the key is still down; swallow its
              repeats and its release, then IDLE

Rules
-----
- Repeated key-downs while the key is already down (auto-repeat) are ignored.
- Key-ups while the key is not down are ignored (e.g. key held while resuming).
- The safety cap applies to every recording, measured from the first key-down.
  Hitting it gives FINISH (with what was captured), never DISCARD.
- ``cancel()`` ends any recording without an event of its own: the driver
  decides what to emit (pause -> discarded, mic failure -> error).
"""

from __future__ import annotations

from enum import Enum


class Action(str, Enum):
    """What the driver must do after feeding an event."""

    START = "start"  # open the mic, emit on_recording_started
    FINISH = "finish"  # stop the mic, emit on_recording_finished(audio)
    DISCARD = "discard"  # stop the mic, drop the audio, emit on_recording_discarded


class State(str, Enum):
    IDLE = "idle"
    HELD = "held"
    TAPPED = "tapped"
    LATCH_HELD = "latch_held"
    LATCHED = "latched"
    WAIT_RELEASE = "wait_release"


_RECORDING = {State.HELD, State.TAPPED, State.LATCH_HELD, State.LATCHED}
_KEY_DOWN = {State.HELD, State.LATCH_HELD, State.WAIT_RELEASE}


class TriggerMachine:
    """Pure trigger state machine. Not thread-safe; drive it from one thread."""

    def __init__(
        self,
        hold_threshold_s: float,
        double_press_window_s: float,
        max_recording_s: float,
    ) -> None:
        self.hold_threshold_s = hold_threshold_s
        self.double_press_window_s = double_press_window_s
        self.max_recording_s = max_recording_s
        self.state = State.IDLE
        self._started_at = 0.0  # first key-down of the current recording
        self._pressed_at = 0.0  # key-down that began HELD
        self._released_at = 0.0  # key-up that began TAPPED

    # -- queries -----------------------------------------------------------

    @property
    def recording(self) -> bool:
        """True while the mic should be open."""
        return self.state in _RECORDING

    @property
    def key_is_down(self) -> bool:
        return self.state in _KEY_DOWN

    def deadline(self) -> float | None:
        """Earliest time at which ``tick`` may return something, or None."""
        if self.state == State.TAPPED:
            return min(self._released_at + self.double_press_window_s, self._cap_at())
        if self.recording:
            return self._cap_at()
        return None

    # -- events ------------------------------------------------------------

    def key_down(self, t: float) -> list[Action]:
        """Hotkey pressed (or auto-repeated) at time ``t``."""
        actions = self._timeouts(t)  # a deadline may have passed before this event
        s = self.state
        if s == State.IDLE:
            self.state = State.HELD
            self._started_at = self._pressed_at = t
            actions.append(Action.START)
        elif s == State.TAPPED:
            self.state = State.LATCH_HELD
        elif s == State.LATCHED:
            self.state = State.WAIT_RELEASE
            actions.append(Action.FINISH)
        # HELD / LATCH_HELD / WAIT_RELEASE: auto-repeat, ignore
        return actions

    def key_up(self, t: float) -> list[Action]:
        """Hotkey released at time ``t``."""
        actions = self._timeouts(t)
        s = self.state
        if s == State.HELD:
            if t - self._pressed_at >= self.hold_threshold_s:
                self.state = State.IDLE
                actions.append(Action.FINISH)
            else:
                self.state = State.TAPPED
                self._released_at = t
        elif s == State.LATCH_HELD:
            self.state = State.LATCHED
        elif s == State.WAIT_RELEASE:
            self.state = State.IDLE
        # IDLE / TAPPED / LATCHED: stray release, ignore
        return actions

    def tick(self, now: float) -> list[Action]:
        """Apply timeouts that have passed by ``now`` (tap window, safety cap)."""
        return self._timeouts(now)

    def _timeouts(self, now: float) -> list[Action]:
        if not self.recording:
            return []
        if now >= self._cap_at():
            self.state = State.WAIT_RELEASE if self.key_is_down else State.IDLE
            return [Action.FINISH]
        if self.state == State.TAPPED and now >= self._released_at + self.double_press_window_s:
            self.state = State.IDLE
            return [Action.DISCARD]
        return []

    def cancel(self) -> bool:
        """Abort any recording (pause, stop, mic failure). Returns True if one was running.

        If the key is still down, its release is swallowed.
        """
        was_recording = self.recording
        self.state = State.WAIT_RELEASE if self.key_is_down else State.IDLE
        return was_recording

    def reset(self) -> None:
        """Forget everything, including whether the key is down."""
        self.state = State.IDLE

    # -- helpers -----------------------------------------------------------

    def _cap_at(self) -> float:
        return self._started_at + self.max_recording_s

