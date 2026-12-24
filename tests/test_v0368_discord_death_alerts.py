"""Confirmed-death terminal stop and isolated Discord transport tests."""

import json
import threading
from pathlib import Path

import numpy as np
import pytest

from priestbot.bridge import BridgeNotFound, _player_dead_state
from priestbot.config import Config
from priestbot.engine import Observation, PriestEngine
from priestbot.notifications import (confirmed_death_alert, send_discord_async,
                                     send_discord_message, validate_discord_webhook)
from priestbot.recovery import RecoveryCoordinator


def fake_death_strip(compact=False, value=None, marker=True):
    pixels = np.zeros((145, 552, 3), dtype=np.uint8)
    y = (64 if compact else 120) + 4
    if marker:
        pixels[y, 508] = (217, 46, 89)
    if value is True:
        pixels[y, 523] = (0, 255, 0)
    elif value is False:
        pixels[y, 523] = (255, 0, 0)
    else:
        pixels[y, 523] = (77, 77, 77)
    return pixels


@pytest.mark.parametrize('compact', [False, True])
@pytest.mark.parametrize('dead', [True, False, None])
def test_explicit_player_death_pixel(compact, dead):
    assert _player_dead_state(fake_death_strip(compact, dead), 0, 0, 1, compact) is dead


def test_old_addon_or_covered_marker_is_not_a_death():
    assert _player_dead_state(fake_death_strip(marker=False), 0, 0, 1, False) is None
    image = fake_death_strip(value=True)
    image[124, 523] = (15, 150, 220)
    with pytest.raises(BridgeNotFound, match='death signal'):
        _player_dead_state(image, 0, 0, 1, False)


def test_confirmed_death_terminates_even_with_positive_health():
    engine = PriestEngine(Config())
    observation = Observation(hp=.95, mana=1., target_hp=1.,
                              target_exists=True, player_dead=True)
    decision = engine.update(observation, 1)
    assert decision.stop
    assert decision.action is None
    assert decision.reason.startswith('DEAD:')
    after_recovery, changed = RecoveryCoordinator().resolve(
        decision, engine, observation, 1)
    assert changed
    assert after_recovery.stop  # never downgrade into an infinite pause
    assert confirmed_death_alert(observation, after_recovery)


def test_zero_optical_hp_without_confirmed_death_is_not_an_alert():
    engine = PriestEngine(Config())
    observation = Observation(hp=0., mana=.8, target_hp=0., player_dead=None)
    decision = engine.update(observation, 1)
    assert decision.stop  # existing engine fail-closed behavior
    recovered, _ = RecoveryCoordinator().resolve(decision, engine, observation, 1)
    assert not recovered.stop  # retain old ambiguous-telemetry pause behavior
    assert not confirmed_death_alert(observation, recovered)


def test_discord_webhook_rejects_non_discord_and_insecure_urls():
    valid = 'https://discord.com/api/webhooks/123456789/abcdefghijklmnopqrstuvwxyz'
    assert validate_discord_webhook(valid) == valid
    for bad in ('http://discord.com/api/webhooks/123/abcdefghijklmnopqrstuvwxyz',
                'https://discord.com.evil.example/api/webhooks/123/abcdefghijklmnopqrstuvwxyz',
                'https://discord.com@evil.example/api/webhooks/123/abcdefghijklmnopqrstuvwxyz',
                'https://discord.com/api/webhooks/123/abcdefghijklmnopqrstuvwxyz?test=1',
                'https://discord.com/api/other'):
        with pytest.raises(ValueError):
            validate_discord_webhook(bad)


def test_discord_transport_sends_one_plain_message_without_mentions(monkeypatch):
    sent = []

    class DummyResponse:
        status = 204

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class DummyOpener:
        def open(self, request, timeout):
            sent.append((request, timeout))
            return DummyResponse()

    monkeypatch.setattr('priestbot.notifications.urllib.request.build_opener',
                        lambda *handlers: DummyOpener())
    send_discord_message('https://discord.com/api/webhooks/123/abcdefghijklmnop',
                         '**Priest died**')
    request, timeout = sent[0]
    payload = json.loads(request.data)
    assert request.get_method() == 'POST'
    assert payload['content'] == '**Priest died**'
    assert payload['allowed_mentions'] == {'parse': []}
    assert timeout == 5.0
    assert len(sent) == 1


def test_discord_async_failure_does_not_block_or_leak_secret(monkeypatch):
    finished = threading.Event()
    result = []

    def unavailable(url, message):
        raise OSError(f'Unable to contact {url}')

    monkeypatch.setattr('priestbot.notifications.send_discord_message', unavailable)

    def complete(success, message):
        result.append((success, message))
        finished.set()

    webhook = 'https://discord.com/api/webhooks/123/abcdefghijklmnop'
    worker = send_discord_async(webhook, 'Death', complete)
    assert worker.daemon
    assert finished.wait(2)
    assert result == [(False, 'Discord network request failed')]
    assert 'abcdefghijklmnop' not in result[0][1]


def test_user_config_defaults_to_no_unrequested_webhook_calls():
    saved = Config.from_dict({})
    assert saved.discord_death_alerts is False
    assert saved.discord_webhook_url == ''
    assert Config.from_dict({'discord_death_alerts': 'yes'}).discord_death_alerts is False


def test_lua_has_explicit_death_event_latch_and_compact_tile():
    text = (Path(__file__).resolve().parents[1] /
            'addons/PriestBridge/PriestBridge.lua').read_text(encoding='utf-8')
    assert "event == 'PLAYER_DEAD'" in text
    assert "event == 'PLAYER_ALIVE'" in text
    assert "event == 'PLAYER_UNGHOST'" in text
    assert 'position(deathMarker,504,lootRow)' in text
    assert 'position(deathTile,518,lootRow)' in text
