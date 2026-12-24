"""Optional Discord push alerts with no game-input or UI-thread dependencies.

The webhook URL is a bearer credential. Never include it in logs, exception
messages, exported diagnostics, or outgoing message content.
"""
from __future__ import annotations

import json
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable


_WEBHOOK_PATH = re.compile(r"/api(?:/v\d+)?/webhooks/\d+/[A-Za-z0-9._-]{10,}")


def validate_discord_webhook(value: str) -> str:
    """Only accept a genuine HTTPS Discord webhook; never post to arbitrary URLs."""
    if not isinstance(value, str):
        raise ValueError('Enter a Discord webhook URL.')
    url = value.strip()
    parsed = urllib.parse.urlsplit(url)
    if (parsed.scheme != 'https' or parsed.netloc != 'discord.com' or
            parsed.query or parsed.fragment or
            not _WEBHOOK_PATH.fullmatch(parsed.path)):
        raise ValueError('Use the HTTPS webhook URL copied from Discord Channel Settings → Integrations.')
    return url


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        return None  # Never forward the credential to another domain.


def send_discord_message(url: str, content: str, *, timeout_s: float = 5.0) -> None:
    """Send one notification. The caller is responsible for running off-thread."""
    validated = validate_discord_webhook(url)
    payload = json.dumps({
        'username': 'PriestBot',
        'content': content[:1800],
        'allowed_mentions': {'parse': []},
    }).encode('utf-8')
    request = urllib.request.Request(
        validated, data=payload,
        headers={'Content-Type': 'application/json', 'User-Agent': 'PriestBot/0.38.2'},
        method='POST')
    # A fresh opener avoids sharing application-wide urllib opener state.
    with urllib.request.build_opener(_NoRedirect()).open(request, timeout=timeout_s) as reply:
        if not 200 <= reply.status < 300:
            raise RuntimeError('Discord did not accept the notification')


def send_discord_async(url: str, content: str,
                       completed: Callable[[bool, str], None]) -> threading.Thread:
    """Fire-and-report: never block the game worker waiting on the network."""
    validated = validate_discord_webhook(url)

    def worker():
        try:
            send_discord_message(validated, content)
        except urllib.error.HTTPError as exc:
            completed(False, f'Discord HTTP {exc.code}')
        except (OSError, ValueError, RuntimeError, urllib.error.URLError):
            completed(False, 'Discord network request failed')
        else:
            completed(True, 'Delivered to Discord')

    thread = threading.Thread(target=worker, name='PriestBotDiscordAlert', daemon=True)
    thread.start()
    return thread


def confirmed_death_alert(obs, decision) -> bool:
    """A 0%-HP optical reading alone must never claim a confirmed death."""
    return obs.player_dead is True and decision.stop
