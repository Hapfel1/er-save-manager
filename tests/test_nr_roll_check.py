"""Roll check verdicts (games/NR/roll_check.py)."""

from er_save_manager.games.NR.item_db import effects_for_curse_slot, effects_for_slot
from er_save_manager.games.NR.roll_check import EMPTY, check_roll

NORMAL = {n: k for k, n in effects_for_slot(False)}
DEEP = {n: k for k, n in effects_for_slot(True)}
CURSE = {n: k for k, n in effects_for_curse_slot()}


def test_normal_rows():
    three = [NORMAL[n] for n in ("Vigor +3", "Strength +3", "Improved Critical Hits")]
    v = check_roll(three, [], deep=False)
    # Grand Burning, Drizzly, Luminous and Tranquil Scene
    assert v.ok and len(v.relics) == 4
    assert check_roll([EMPTY, three[0]], [], deep=False).ok
    assert check_roll([], [], deep=False) is None
    clash = check_roll([NORMAL["Vigor +3"], NORMAL["Vigor +2"]], [], deep=False)
    assert clash.reasons == ("Vigor +2 and Vigor +3 cannot be on the same relic.",)
    fixed = check_roll([NORMAL["Improved Critical Hits +1"]], [], deep=False)
    assert "fixed relics" in fixed.reasons[0]


def test_deep_rows():
    rows = [DEEP[n] for n in ("Physical Attack Up +3", "Improved Poison Resistance +1")]
    curse = CURSE["Taking Damage Causes Poison Buildup"]
    assert check_roll(rows, [curse], deep=True).ok
    # The effect needing a curse is in the second row; no row number is given
    missing = check_roll(rows[::-1], [], deep=True)
    assert missing.reasons == ("Physical Attack Up +3 needs a curse.",)
    assert check_roll([NORMAL["Vigor +3"]], [], deep=True).reasons == (
        "Vigor +3 rolls only on normal relics.",
    )
    # Deep Grand Burning Scene with one effect
    assert not check_roll(rows[:1], [curse], deep=False, relic_id=2000002).ok
