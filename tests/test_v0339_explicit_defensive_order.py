"""Log and timing regression: Stop Wand, GCD, Shield, GCD, Heal, Wand."""

from priestbot.config import Config
from priestbot.engine import PriestEngine
from test_v0334_rotation_regressions import sample


def test_defense_wait_is_before_shield_and_wand_resumes_after_heal():
    bot = PriestEngine(Config(main_damage='wand', use_pain=False,
                              use_heal=True, use_shield=True,
                              stop_wand_before_heal=True))
    assert bot.update(sample(), 0).action == 'wand'

    stop = bot.update(sample(hp=.48, shield_aura='absent'), .25)
    assert stop.action == 'stop_wand'
    assert 'STOP Wand now -> WAIT full GCD -> Shield -> Heal' in stop.reason

    waiting = bot.update(sample(hp=.48, shield_aura='absent'), 1.8)
    assert waiting.action is None and 'DEFENSE WAIT STEP 2/5' in waiting.reason
    game_gcd = bot.update(sample(hp=.48, shield_aura='absent', gcd_active=True), 1.95)
    assert game_gcd.action is None and 'Shield not sent' in game_gcd.reason

    shield = bot.update(sample(hp=.48, shield_aura='absent'), 2.2)
    assert shield.action == 'shield'
    assert 'AFTER Wand-stop full GCD' in shield.reason

    shield_gcd = bot.update(sample(hp=.48, shield_aura='present', gcd_active=True), 3.0)
    assert shield_gcd.action is None
    heal = bot.update(sample(hp=.48, shield_aura='present'), 4.0)
    assert heal.action == 'heal'
    assert 'DEFENSE STEP 4/5' in heal.reason

    assert bot.update(sample(hp=.48, casting=True, heal_casting=True), 4.3).action is None
    resumed = bot.update(sample(hp=.87, success_seq=1, success_spell='heal'), 6.6)
    assert resumed.action == 'wand'
    assert 'DEFENSE STEP 5/5: resuming Wand after Heal' in resumed.reason
