from types import SimpleNamespace

from er_save_manager.ui.dialogs.community.appearance import ERAppearanceAdapter
from er_save_manager.ui.dialogs.community.characters import ERCharacterAdapter


def _adapter(cls, game, metrics):
    adapter = cls.__new__(cls)
    adapter.game = game
    adapter.browser = SimpleNamespace(
        entry_metrics=lambda e: metrics.get(adapter.metrics_id(e["id"]), {})
    )
    return adapter


def test_filter_sort_and_metrics_ids():
    presets = [
        {
            "id": "preset_001",
            "name": "B",
            "author": "x",
            "tags": ["male"],
            "created": "2",
        },
        {
            "id": "preset_002",
            "name": "a",
            "author": "Zed",
            "tags": "female, cosplay",
            "created": "1",
        },
        {"id": "preset_003", "name": "C", "author": "y", "tags": [], "created": "2"},
    ]
    likes = {"ds3/preset_002": {"thumbs_up": 3}, "ds3/preset_003": {"thumbs_up": 3}}
    adapter = _adapter(ERAppearanceAdapter, "ds3", likes)
    assert adapter.metrics_id("preset_001") == "ds3/preset_001"
    assert [p["id"] for p in presets if adapter.matches(p, "zed", "All")] == [
        "preset_002"
    ]
    assert [p["id"] for p in presets if adapter.matches(p, "", "Type B")] == [
        "preset_002"
    ]
    assert [p["id"] for p in presets if adapter.matches(p, "", "Type A")] == [
        "preset_001"
    ]
    for mode, order in (
        ("Likes", ["preset_003", "preset_002", "preset_001"]),
        ("Name", ["preset_002", "preset_001", "preset_003"]),
    ):
        entries = list(presets)
        adapter.sort_entries(entries, mode)
        assert [p["id"] for p in entries] == order

    chars = [
        {"id": "character_001", "name": "a", "level": 50, "created_at": "1"},
        {
            "id": "character_002",
            "name": "b",
            "level": 90,
            "created_at": "2",
            "overhaul_mod": {"name": "Reforged"},
        },
    ]
    adapter = _adapter(ERCharacterAdapter, "er", {})
    assert adapter.metrics_id("character_001") == "character_001"
    assert [c["id"] for c in chars if adapter.matches(c, "", "No Overhaul")] == [
        "character_001"
    ]
    adapter.sort_entries(chars, "Level")
    assert [c["id"] for c in chars] == ["character_002", "character_001"]


def test_ds_appearance_slots_round_trip():
    from er_save_manager.games.DSR import appearance as dsr_app
    from er_save_manager.games.DSR.save import OFF_FACE_DATA, DSRCharacter
    from er_save_manager.ui.dialogs.community.ds import (
        GAMES,
        DSAppearanceAdapter,
        DSHost,
    )

    char = DSRCharacter(slot_index=0, _data=bytearray(OFF_FACE_DATA + 0x100))
    char.hair_item_id = 1000
    char.body_type = 1
    char.face_data = dsr_app.face_preset(1, 0)
    char.name = "Solaire"
    applied = []
    host = DSHost(
        get_save=lambda: SimpleNamespace(characters=[char, None]),
        get_save_path=lambda: None,
        apply_appearance=lambda slot, app: applied.append((slot, app)) or True,
        character_tab=None,
    )
    adapter = DSAppearanceAdapter.__new__(DSAppearanceAdapter)
    adapter.game, adapter.host = "ds1", host
    adapter.spec = GAMES["ds1"]
    assert adapter.slot_labels() == ["1 - Solaire", "2 - Empty"]
    assert adapter.metrics_id("preset_001") == "ds1/preset_001"
    data = adapter.read_slot(0)
    assert adapter.read_slot(1) is None
    assert adapter.appearance_problem(data) is None
    from er_save_manager.community_dropbox import body_type_tag

    assert body_type_tag("ds1", data) == "male"
    assert body_type_tag("er", data) is None
    assert adapter.appearance_problem({"format": "nope"})
    assert adapter.write_slot(data, 0)
    assert applied[0][0] == 0
    assert applied[0][1] == dsr_app.Appearance.from_character(char)


def test_character_mods():
    from er_save_manager.ui.dialogs.community.characters import (
        SEAMLESS,
        entry_mods,
        parse_mods,
    )

    assert parse_mods(" Randomizer , seamless co-op,,  Item  Swap ", True) == [
        SEAMLESS,
        "Randomizer",
        "Item Swap",
    ]
    assert parse_mods("", False) == []
    adapter = _adapter(ERCharacterAdapter, "ds3", {})
    chars = [
        {"id": "character_001", "name": "a"},
        {"id": "character_002", "name": "b", "mods": [SEAMLESS]},
        {"id": "character_003", "name": "c", "mods": [SEAMLESS, "Randomizer"]},
    ]
    for value, ids in (
        ("Vanilla", ["character_001"]),
        (SEAMLESS, ["character_002", "character_003"]),
        ("Other mods", ["character_003"]),
    ):
        assert [c["id"] for c in chars if adapter.matches(c, "", value)] == ids
    assert entry_mods({"mods": "x"}) == []
