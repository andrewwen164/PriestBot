"""Discord message when the character dies. The webhook URL is a password: never log it."""
from __future__ import annotations

import json
import re
import threading
from typing import Callable
import urllib.error
import urllib.request

_WEBHOOK = re.compile(r"https://(?:ptb\.|canary\.)?discord\.com/api(?:/v\d+)?/webhooks/\d+/[\w.-]{10,}")


def valid_webhook(url: str) -> bool:
    return _WEBHOOK.fullmatch(url.strip()) is not None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None  # never hand the URL to another site


def send(url: str, message: str) -> None:
    if not valid_webhook(url):
        raise ValueError("not a Discord webhook")
    body = json.dumps({"username": "PriestBot", "content": message, "allowed_mentions": {"parse": []}})
    request = urllib.request.Request(url.strip(), data=body.encode(), method="POST", headers={
        "Content-Type": "application/json", "User-Agent": "PriestBot"})
    with urllib.request.build_opener(_NoRedirect()).open(request, timeout=6):
        pass


def send_in_background(url: str, message: str, done: Callable[[str], None]) -> None:
    def work():
        try:
            send(url, message)
            done("Discord message sent")
        except urllib.error.HTTPError as exc:
            done(f"Discord refused the message (error {exc.code}). Check the webhook link.")
        except (OSError, ValueError):
            done("The Discord message could not be sent. Check the webhook link and your internet.")
    threading.Thread(target=work, daemon=True).start()
