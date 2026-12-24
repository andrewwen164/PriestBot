"""Headless checks for the rounded visual layer and unchanged safety callbacks."""
from types import SimpleNamespace

from priestbot.ui_theme import COLORS, LiveSwitch, RoundedButton, rounded_image


def test_rounded_image_produces_soft_corners_and_preserves_center():
    image = rounded_image(210, 70, background=COLORS["background"],
                          fill=COLORS["panel"], outline=COLORS["border"], radius=14)
    assert image.size == (210, 70)
    assert image.getpixel((0, 0)) == (16, 24, 35)
    assert image.getpixel((105, 35)) == (27, 39, 54)
    assert image.getpixel((15, 1)) != image.getpixel((0, 0))


def test_rounded_button_keeps_original_callback():
    result = []
    button = SimpleNamespace(focus_set=lambda: None, command=lambda: result.append("stop"))
    RoundedButton._activate(button, None)
    assert result == ["stop"]


def test_live_switch_keeps_boolean_variable_and_save_callback():
    result = []

    class Boolean:
        value = False

        def get(self):
            return self.value

        def set(self, value):
            self.value = value

    state = Boolean()
    switch = SimpleNamespace(variable=state, focus_set=lambda: None,
                             command=lambda: result.append(state.value))
    LiveSwitch._toggle(switch, None)
    LiveSwitch._toggle(switch, None)
    assert result == [True, False]
