"""Nightreign relic grid sort orders, the equipped-by map and the Equipped in
places of the relic pane."""

from __future__ import annotations

from types import SimpleNamespace as NS

from er_save_manager.games.NR import editor_tab as et


def test_sort_orders_and_equipped_map():
    relics = [NS(ga_handle=h, real_item_id=1000) for h in (1, 2, 3)]
    items = {
        1: NS(acquisition_id=5, is_favorite=False),
        2: NS(acquisition_id=9, is_favorite=False),
        3: NS(acquisition_id=7, is_favorite=True),
    }

    def order(sort):
        return [r.ga_handle for r in et._sorted_relics(relics, sort, items)]

    assert order("Acquisition (Oldest First)") == [1, 3, 2]
    assert order("Acquisition (Newest First)") == [2, 3, 1]
    assert order("Favorites First")[0] == 3
    assert order("Favorites Last")[-1] == 3

    skipped = NS(vessel_id=0, relics=[3, 0])
    slot = NS(
        heroes={
            1: NS(
                hero_type=1,
                vessels=[NS(vessel_id=0, relics=[1, 0]), skipped],
                presets=[],
            ),
            4: NS(
                hero_type=4,
                vessels=[],
                presets=[NS(name="Bleed", vessel_id=0, relics=[1, 2])],
            ),
        },
        unassigned_vessels=[NS(vessel_id=0, relics=[2])],
    )
    assert et._equipped_by(slot, skip=skipped) == {1: {1, 4}, 2: {4, 0}}
    places = et._equipped_places(slot, 1)
    assert [(h, k) for _, h, k, _ in places] == [(1, "vessel"), (4, "preset")]
    assert places[0][0].startswith("Wylder: ") and places[0][0].endswith(", slot 1")
    assert places[1][0].startswith("Duchess: preset Bleed (")
    assert places[1][3] is slot.heroes[4].presets[0]


def test_deep_filters_use_the_relic_deep_flag(monkeypatch):
    from er_save_manager.games.NR import item_db

    rows = {100: {"deep": False}, 10004: {"deep": True}, 2000100: {"deep": True}}
    monkeypatch.setattr(item_db, "get_relic", rows.get)
    deep = [i for i in rows if et._relic_filter_match(i, "Deep")]
    assert deep == [10004, 2000100]
    assert [i for i in rows if et._relic_filter_match(i, "Not Deep")] == [100]
