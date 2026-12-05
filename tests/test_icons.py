"""Tray icons are drawn in code; check each state looks different."""

from __future__ import annotations

import pytest

from sabi.common import TrayState
from sabi.ui.icons import ICON_SIZE, render_icon

LOOKS = [
    (TrayState.IDLE, False),
    (TrayState.IDLE, True),  # paused
    (TrayState.RECORDING, False),
    (TrayState.TRANSCRIBING, False),
    (TrayState.ERROR, False),
]


@pytest.mark.parametrize("size", [16, 24, 32, ICON_SIZE])
def test_every_state_renders_a_distinct_image_of_the_requested_size(size):
    images = [render_icon(state, paused, size=size) for state, paused in LOOKS]
    for img in images:
        assert img.size == (size, size)
        assert img.mode == "RGBA"
        assert img.getbbox() is not None  # not blank
    assert len({img.tobytes() for img in images}) == len(LOOKS)


def test_default_size():
    assert render_icon(TrayState.IDLE).size == (ICON_SIZE, ICON_SIZE)


@pytest.mark.parametrize("state", [TrayState.RECORDING, TrayState.TRANSCRIBING, TrayState.ERROR])
def test_pause_only_changes_the_idle_icon(state):
    assert render_icon(state, True).tobytes() == render_icon(state, False).tobytes()


def test_accepts_state_value_strings():
    assert render_icon("recording").tobytes() == render_icon(TrayState.RECORDING).tobytes()


def test_corners_are_transparent():
    img = render_icon(TrayState.IDLE)
    assert img.getpixel((0, 0))[3] == 0
