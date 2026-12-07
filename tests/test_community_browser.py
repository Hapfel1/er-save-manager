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
