"""Loadout files (games/NR/loadout_copy.py)."""

import pytest

from er_save_manager.games.NR import loadout_copy as lc

E = 0xFFFFFFFF


def test_loadout_file_round_trip_and_checks():
    relic = (1007222, (7060100, 7090100, 7001702), (E, E, E))
    loadouts = [
        lc.Loadout("chalice", 1, 1000, [relic, None, None, None, None, None]),
        lc.Loadout("preset", 2, 2001, [None] * 5 + [relic], "Boss"),
    ]
    doc = lc.to_json(loadouts)
    assert lc.from_json(doc) == loadouts
    bad = [
        {"format": "x"},
        dict(doc, version=2),
        dict(doc, loadouts=[dict(doc["loadouts"][0], kind="vessel")]),
        dict(doc, loadouts=[dict(doc["loadouts"][0], relics=[None] * 5)]),
        dict(doc, loadouts=[dict(doc["loadouts"][1], name="x" * 19)]),
    ]
    for d in bad:
        with pytest.raises(ValueError):
            lc.from_json(d)
