"""UI-only regression tests; no display, game client, or injected input needed."""
from priestbot.app import App


class Value:
    def __init__(self, value):
        self.value = value
        self.callbacks = []

    def get(self):
        return self.value

    def set(self, value):
        self.value = value
        for callback in self.callbacks:
            callback()

    def trace_add(self, _mode, callback):
        self.callbacks.append(callback)


class Card:
    def __init__(self):
        self.values = []

    def update(self, value):
        self.values.append(value)


class Badge:
    def __init__(self):
        self.style = None

    def configure(self, **kwargs):
        self.style = kwargs["style"]


def test_cards_follow_live_telemetry_without_changing_gameplay():
    app = object.__new__(App)
    app.values_text = Value("HP --  | Mana --  | Target --")
    app.metric_cards = {name: Card() for name in ("hp", "mana", "target")}
    app._refresh_metric_cards()
    app.values_text.set("HP 86%  | Mana 72%  | Target 100%")
    app._refresh_metric_cards()
    assert [app.metric_cards[name].values for name in ("hp", "mana", "target")] == [
        [None, 86], [None, 72], [None, 100]]
    app.values_text.set("HP 0% | Mana 7% | Target --")
    app._refresh_metric_cards()
    assert [app.metric_cards[name].values[-1] for name in ("hp", "mana", "target")] == [
        0, 7, None]


def test_safety_badges_mirror_existing_state_only():
    app = object.__new__(App)
    app.running = False
    app.state_text = Value("Idle")
    app.live = Value(False)
    app.runtime_badge_text = Value("")
    app.input_badge_text = Value("")
    app.runtime_badge = Badge()
    app._refresh_mode_badge()
    app._refresh_runtime_badge()
    assert app.input_badge_text.get() == "DRY RUN"
    assert app.runtime_badge_text.get() == "READY"
    app.live.set(True)
    app._refresh_mode_badge()
    assert app.input_badge_text.get() == "LIVE INPUT ARMED"
    app.running = True
    app.state_text.set("Running: LIVE INPUT")
    app._refresh_runtime_badge()
    assert app.runtime_badge_text.get() == "RUNNING"
    app.state_text.set("PANIC STOP - no further inputs")
    app._refresh_runtime_badge()
    assert app.runtime_badge_text.get() == "STOPPED"
    assert app.runtime_badge.style == "Danger.TLabel"
