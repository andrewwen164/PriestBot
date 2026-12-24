"""Headless coverage for the original decorative assets and retained UI events."""
from types import SimpleNamespace

import pytest

from priestbot.ui_icons import icon_image
from priestbot.ui_theme import GoldCheck, ModernNotebook


@pytest.mark.parametrize("kind", [
    "halo", "health", "mana", "target", "play", "stop", "verify",
    "download", "keyboard", "gear", "sun", "session", "document", "check",
])
def test_icon_is_nonempty_transparent_asset(kind):
    image = icon_image(kind, size=36)
    assert image.mode == "RGBA"
    assert image.size == (36, 36)
    assert image.getchannel("A").getextrema()[1] > 0
    assert image.getpixel((0, 0))[3] == 0


def test_gold_checkbox_toggles_original_variable_then_calls_saver():
    result = []

    class Value:
        value = False

        def get(self):
            return self.value

        def set(self, value):
            self.value = value

    value = Value()
    checkbox = SimpleNamespace(box=SimpleNamespace(focus_set=lambda: None),
                               variable=value, command=lambda: result.append(value.value))
    GoldCheck._toggle(checkbox, None)
    GoldCheck._toggle(checkbox, None)
    assert result == [True, False]


def test_custom_notebook_hides_old_page_and_preserves_selected_page():
    class Page:
        def __init__(self):
            self.packed = False

        def pack(self, **_kwargs):
            self.packed = True

        def pack_forget(self):
            self.packed = False

    class Button:
        def set_selected(self, selected):
            self.selected = selected

    pages = [Page(), Page()]
    buttons = [Button(), Button()]
    notebook = SimpleNamespace(_pages=pages, _buttons=buttons, _selected=-1)
    ModernNotebook.select(notebook, 0)
    assert pages[0].packed and not pages[1].packed
    ModernNotebook.select(notebook, 1)
    assert pages[1].packed and not pages[0].packed
    assert [b.selected for b in buttons] == [False, True]
    assert notebook._selected == 1
