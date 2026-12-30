"""Quest step tables (quest_steps.json per game, ER quest_flags.json) and the
DS2 quest flag accessor."""

from __future__ import annotations

from pathlib import Path

import pytest

from er_save_manager.data.quest_flags_db import (
    QUEST_FLAGS,
    er_quest_moves,
    load_quest_table,
)
from er_save_manager.games.DS2.save import EventFlags
from er_save_manager.games.DS3.quest_triggers import quest_fixes as ds3_fixes
from er_save_manager.games.DS3.quest_triggers import quest_moves as ds3_moves
from er_save_manager.games.DS3.quest_triggers import trigger_flags
from er_save_manager.games.DS3.slot import DS3Slot
from er_save_manager.games.DS3.tabs.bosses import _set_boss
from er_save_manager.games.DSR.quest_triggers import quest_fixes as dsr_fixes
from er_save_manager.games.DSR.quest_triggers import quest_moves as dsr_moves
from er_save_manager.ui.quest_progress_dialog import is_tracked, steps_up_to

GAMES = Path(__file__).parent.parent / "src" / "er_save_manager" / "games"
TABLES = {
    "DS3": GAMES / "DS3" / "data" / "quest_steps.json",
    "DSR": GAMES / "DSR" / "data" / "quest_steps.json",
    "DS2": GAMES / "DS2" / "data" / "quest_steps.json",
}


def test_tables_load_with_labels_and_flags():
    for path in TABLES.values():
        table = load_quest_table(path)
        assert table, path
        for steps in table.values():
            for step in steps:
                assert step["description"].strip()
                assert any(f["value"] == 1 for f in step["flags"])


# DS3 NPCs freed through common_func 20006003: states up to these stay set
# together, so their steps only clear later states; later steps clear the
# whole range.
CUMULATIVE = {
    "Greirat of the Undead Settlement": 1203,
    "Orbeck of Vinheim": 1221,
    "Cornyx of the Great Swamp": 1241,
    "Irina of Carim": 1282,
    "Karla": 1261,
}


def test_steps_cover_the_whole_range():
    """A step sets its state and clears the rest of the NPC's range, the way
    the game's events move a quest on."""
    for game in ("DS3", "DSR"):
        for npc, steps in load_quest_table(TABLES[game]).items():
            ranges = set()
            for step in steps:
                on = [f["id"] for f in step["flags"] if f["value"] == 1]
                assert len(on) == 1
                if on[0] <= CUMULATIVE.get(npc, -1):
                    assert all(f["id"] > on[0] for f in step["flags"] if not f["value"])
                    continue
                ids = sorted(f["id"] for f in step["flags"])
                assert ids == list(range(ids[0], ids[-1] + 1))
                ranges.add((ids[0], ids[-1]))
            assert len(ranges) <= 1, npc
    # DS3 range = alive_flag - 15 .. alive_flag - 1, alive_flag at x15 or x35
    # (Old Woman of Londor 1575, range 1560-1574)
    for steps in load_quest_table(TABLES["DS3"]).values():
        ids = [f["id"] for step in steps for f in step["flags"]]
        assert min(ids) % 20 in (0, 15) and max(ids) - min(ids) < 15


def test_er_block_states_have_steps_for_dlc_npcs():
    """NPC block states (base+5..base+17) added for NPCs the community table
    did not cover, Shadow of the Erdtree ones included."""
    for npc in ("Thiollier", "Sir Ansbach", "Boc the Seamster"):
        assert QUEST_FLAGS[npc]


ANCHOR = 0x30000
COPY_DISTANCE = 0x604C


def test_ds2_quest_flags_write_both_copies():
    data = bytearray(ANCHOR + 0x8000)
    flags = EventFlags(data, ANCHOR, [])
    flags.set_flag(102480, True)
    first = ANCHOR - 0x15A0 + 8 + (102480 - 100000) // 8
    mask = 0x80 >> ((102480 - 100000) % 8)
    assert data[first] == mask
    assert data[first + COPY_DISTANCE] == mask
    assert flags.get_flag(102480)
    flags.set_flag(102480, False)
    assert not any(data)
    with pytest.raises(ValueError):
        flags.get_flag(99999)


def _step(*flags):
    return {"flags": [{"id": i, "value": v} for i, v in flags]}


# Greirat-style steps: each sets its state and clears only later ones.
RESCUE_STEPS = [
    _step((1201, 1), (1202, 0), (1203, 0)),
    _step((1202, 1), (1203, 0)),
    _step((1203, 1)),
]


def _is_complete(state):
    return lambda s: all(state.get(f["id"], 0) == f["value"] for f in s["flags"])


def test_steps_up_to_applies_the_steps_in_between():
    chain = steps_up_to(RESCUE_STEPS, 2, _is_complete({1201: 1}))
    assert chain == RESCUE_STEPS[1:]
    assert steps_up_to(RESCUE_STEPS, 0, _is_complete({})) == RESCUE_STEPS[:1]
    # Steps that only clear flags are not tracked
    assert not is_tracked(_step((10, 0), (11, 0)))
    assert is_tracked(_step((10, 0), (11, 1)))


def _move_on(moves, npc, state, *on):
    on = {state, *on}
    return moves.move_on(npc, {state: True}, on.__contains__)


def test_ds3_flags_that_move_a_quest_on():
    def moving(npc, *on):
        return _move_on(ds3_moves(), npc, *on).clear

    # Healed Dark Sigil: Yuria leaves from both states before and after the
    # wedding. Before it, the wedding reward flag moves her on as well.
    assert moving("Yuria of Londor", 1041, 74000124) == [74000124]
    assert moving("Yuria of Londor", 1042, 50006193) == []
    assert set(moving("Yuria of Londor", 1041, 74000124, 50006193)) == {
        74000124,
        50006193,
    }
    # One flag is enough where the event needs several: the tomes stay given.
    tomes = range(73101710, 73101751, 10)
    assert moving("Irina of Carim", 1282, 74000351, *tomes) == [74000351]
    # Every flag offered can be written, or is skipped when read as off.
    unstored = {f for f, _, _ in trigger_flags() if not DS3Slot.flag_stored(f)}
    assert not unstored


@pytest.mark.parametrize(
    ("moves", "npc", "alive", "state", "boss", "to"),
    [
        (ds3_moves, "Hawkwood the Deserter", 1115, 1100, 9303, 1101),
        (dsr_moves, "Knight Solaire", 1007, 1007, 11410901, 1009),
        (er_quest_moves, "Knight Bernahl", 3880, 3885, 16000800, 3888),
    ],
)
def test_defeated_boss_moves_a_quest_on(moves, npc, alive, state, boss, to):
    move = _move_on(moves(), npc, state, alive, boss)
    assert (move.clear, move.to, move.because) == ([], to, [(boss, True)])
    assert _move_on(moves(), npc, state, alive).to is None


def test_er_block_event_runs_in_order():
    """A later check of the block event overrules an earlier one, so the state
    it writes last stays."""
    rya = (3420, 1038519205, 16009208, 16009319)
    assert _move_on(er_quest_moves(), "Rya", 3429, *rya).clear == []
    assert 16009319 in _move_on(er_quest_moves(), "Rya", 3427, *rya).clear


def test_moves_name_known_npcs():
    tables = {ds3_moves: "DS3", dsr_moves: "DSR"}
    for moves in (ds3_moves, dsr_moves, er_quest_moves):
        steps = load_quest_table(TABLES[tables[moves]]) if moves in tables else None
        data = moves().data
        assert set(data["transitions"]) <= set(steps or QUEST_FLAGS)
        assert set(data["transitions"]) == set(data["states"])


def test_fixes_that_keep_the_step():
    def fixes(moves, fixes, npc, state, *on):
        plan = moves().fixes_for(npc, {state: True}, {state, *on}.__contains__, fixes())
        return plan and ([fix.text for fix in plan[0]], plan[1])

    # Either boss is enough for the move, so both have to be revived.
    assert fixes(ds3_moves, ds3_fixes, "Hawkwood the Deserter", 1100, 9303, 9306) == (
        ["Revive Curse-rotted Greatwood", "Revive Crystal Sage"],
        [],
    )
    assert fixes(ds3_moves, ds3_fixes, "Ringfinger Leonhard", 1140, 9301, 13000005) == (
        ["Unlight the Tower on the Wall bonfire", "Revive Vordt of the Boreal Valley"],
        [],
    )
    door = fixes(dsr_moves, dsr_fixes, "Griggs of Vinheim", 1110, 11010181)
    assert door[0][0].startswith("Close the door: Lower Undead Burg cell door")
    # Both bells are rung: no page undoes that.
    bells = (11010700, 11400200)
    assert fixes(dsr_moves, dsr_fixes, "Domhnall of Zena", 1430, *bells) is None


def test_ds3_boss_respawn_clears_the_quest_flags():
    class Char(set):
        get_flag = set.__contains__

        def set_flag(self, flag, on):
            (self.add if on else self.discard)(flag)

    boss = {"dead_flag": 1, "progress_flag": None, "quest_flags": [2, 3]}
    char = Char()
    _set_boss(char, boss, True)
    assert char == {1, 2, 3}
    _set_boss(char, boss, False)
    assert not char
