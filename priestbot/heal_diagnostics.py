"""Non-invasive alerts for an unconfirmed Heal and suspicious cast mismatches.

The addon supplies a generic failure sequence rather than the spell ID that
failed; correlation with the last successfully *dispatched* keypress is only a
hint. Do not change combat decisions based on these warnings.
"""
from __future__ import annotations


class HealOutcomeMonitor:
    def __init__(self, binding: str):
        self.binding = binding
        self.last_sent_spell: str | None = None
        self.last_sent_at = float('-inf')
        self.consecutive_failures = 0
        self._warned_mismatch_at = float('-inf')

    def on_sent(self, action: str, now: float) -> None:
        if action != 'heal' and now - self.last_sent_at > 5.0:
            self.consecutive_failures = 0
        self.last_sent_spell = action
        self.last_sent_at = now

    def on_failure(self, now: float, error: str | None, hp: float, mana: float) -> str | None:
        if error != 'failed' or self.last_sent_spell != 'heal':
            return None
        if not 0 <= now - self.last_sent_at <= 4.0:
            return None
        self.consecutive_failures += 1
        return (f'HEAL WARNING: generic spell failure after Heal key {self.binding!r} '
                f'(HP {hp:.0%}, mana {mana:.0%}, consecutive warnings '
                f'{self.consecutive_failures}). Heal not confirmed; '
                'check self-cast macro, binding, mana, movement, and interruption. '
                'The failure event does not identify which spell failed.')

    def on_success(self, now: float, spell: str | None) -> str | None:
        if spell == 'heal':
            self.consecutive_failures = 0
            self.last_sent_spell = None
            return None
        if (spell == 'renew' and self.last_sent_spell == 'heal' and
                0 <= now - self.last_sent_at <= 5.0 and
                self._warned_mismatch_at != self.last_sent_at):
            self._warned_mismatch_at = self.last_sent_at
            return (f'HEAL KEYBIND CHECK: Renew succeeded soon after Heal key '
                    f'{self.binding!r} was pressed, but no Heal success was observed. '
                    'Verify what that key/macro casts; this may also be a manually cast Renew.')
        return None
