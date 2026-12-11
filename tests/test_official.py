import json
import struct
from pathlib import Path
from types import SimpleNamespace

from er_save_manager import community_fetch as cf
from er_save_manager.character_manager import CharacterManager
from er_save_manager.transfer import official
from er_save_manager.transfer.official import OfficialOptions
from er_save_manager.ui.dialogs.community.characters import ERCharacterAdapter


def test_er_options_written(sanitized_save, tmp_path):
    from er_save_manager.parser import load_save

    slot = next(
        i for i, s in enumerate(sanitized_save.character_slots) if not s.is_empty()
    )
    astrologer = official.er_classes()[4]
    stats = {s: astrologer[s] for s in official.ER_STATS}
    options = OfficialOptions(
        "Kirin", 4, 0, dict(stats, intelligence=60), souls=5000, storage=True
    )
    assert (
        official.er_level(options) == astrologer["level"] + 60 - stats["intelligence"]
    )
    assert "minimum" in official.er_problem(
        OfficialOptions("Kirin", 4, 0, dict(stats, vigor=1))
    )
    assert official.er_problem(OfficialOptions(" ", 4, 0, stats)) == "Name is empty."
    assert official.er_problem(OfficialOptions("Kirin", 10, 0, stats))  # Tarnished Pack

    official.apply_er(sanitized_save, slot, options)
    path = tmp_path / "ER0000.co2"
    sanitized_save.to_file(str(path))
    save = load_save(str(path))
    pgd = save.character_slots[slot].player_game_data
    assert (pgd.character_name, pgd.archetype, pgd.gender, pgd.intelligence) == (
        "Kirin",
        4,
        0,
        60,
    )
    assert pgd.level == official.er_level(options)
    # Astrologer Vigor 9, Mind 15: 396 HP, 95 FP
    assert (pgd.runes, pgd.hp, pgd.max_hp, pgd.fp, pgd.base_max_fp) == (
        5000,
        396,
        396,
        95,
        95,
    )
    profile = save.user_data_10_parsed.profile_summary.profiles[slot]
    assert (profile.character_name, profile.level) == ("Kirin", pgd.level)


def test_ds2_options_written():
    from er_save_manager.games.DS2.appearance import GENDER
    from er_save_manager.games.DS2.save import APPEARANCE_OFFSET, Character

    sorcerer = official.ds2_classes()[7]
    stats = {s: sorcerer[s] for s in official.DS2_STATS}
    options = OfficialOptions("Kirin", 7, 1, dict(stats, intelligence=40))
    assert official.ds2_problem(OfficialOptions("x" * 15, 7, 1, stats))
    profile = official.apply_ds2_profile(bytes(0x12000), options)
    char = Character(bytearray(profile))
    assert (char.name, char.starting_class_name) == ("Kirin", "Sorcerer")
    assert char.get_stat("level") == sorcerer["level"] + 40 - stats["intelligence"]
    assert profile[APPEARANCE_OFFSET + GENDER] == 1
    assert char.soul_memory > 0


def test_official_entries_from_local_folder(tmp_path, monkeypatch):
    repo = tmp_path / "er-character-library" / "main"
    repo.mkdir(parents=True)
    index = {
        "characters": [{"id": "character_000", "name": "a", "created_at": "2"}],
        "official": [{"id": "character_9000", "name": "o", "created_at": "1"}],
    }
    (repo / "index.json").write_text(json.dumps(index))
    monkeypatch.setenv(cf.LOCAL_DIR_ENV, str(tmp_path))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))

    adapter = ERCharacterAdapter.__new__(ERCharacterAdapter)
    adapter.manager = CharacterManager("er")
    adapter.browser = SimpleNamespace(entry_metrics=lambda e: {})
    entries = adapter.fetch_entries()
    adapter.sort_entries(entries, "Recent")
    assert [(e["id"], e.get("official", False)) for e in entries] == [
        ("character_000", False),
        ("character_9000", True),
    ]
    assert [e["id"] for e in entries if adapter.matches(e, "", "All")] == [
        "character_000"
    ]


def _ds_file(path, magic, data):
    import hashlib
    import struct

    body = magic + struct.pack("<II", 1, len(data)) + data
    path.write_bytes(body + hashlib.md5(body).digest())


def test_ds3_dsr_files_written(tmp_path):
    import zipfile

    from er_save_manager.games.DS3.character_ops import parse_character_file
    from er_save_manager.games.DS3.slot import DS3Slot
    from er_save_manager.games.DSR.character_ops import read_character_file
    from er_save_manager.games.DSR.save import SLOT_DATA_SIZE, DSRCharacter

    fixture = Path(__file__).parent / "fixtures" / "DS3_slot0_sanitized.bin.zip"
    with zipfile.ZipFile(fixture) as zf:
        slot = zf.read("DS3_slot0_sanitized.bin")
    ds3 = tmp_path / "o.ds3c"
    _ds_file(ds3, b"DS3C", slot)
    knight = official.ds3_classes()[0]
    stats = {s: knight[s] for s in official.DS3_STATS}
    options = OfficialOptions("Kirin", 0, 0, dict(stats, str=30), souls=777)
    official.apply_file("ds3", ds3, options)
    char = DS3Slot(0, parse_character_file(ds3))
    assert char.souls == 777
    assert (char.name, char.starting_class, char.body_type) == ("Kirin", 0, 0)
    assert (char.get_stat("str"), char.level) == (30, official.ds3_level(options))
    # A community appearance replaces the face and sets its own body type
    from er_save_manager.games.DS3.appearance import Appearance

    look = Appearance(1, char.face_block[:-1] + b"\x07").to_json()
    assert official.appearance_body_type("ds3", look) == 1
    official.apply_file(
        "ds3", ds3, OfficialOptions("Kirin", 0, 0, stats, appearance=look)
    )
    char = DS3Slot(0, parse_character_file(ds3))
    assert (char.body_type, char.face_block[-1]) == (1, 7)

    from er_save_manager.games.DSR.save import FLAG_SEARCH_START, OFF_HP_CURRENT

    dsr = tmp_path / "o.dsrc"
    data = bytearray(SLOT_DATA_SIZE)
    # Flag array record, so flags can be written
    record = FLAG_SEARCH_START + 0x1000
    data[record : record + 10] = bytes.fromhex("ffffffff123456000008")
    _ds_file(dsr, b"DSRC", bytes(data))
    pyro = official.dsr_classes()[7]
    stats = {s: pyro[s] for s in official.DSR_STATS}
    options = OfficialOptions("Kirin", 7, 1, dict(stats, int=20), lordvessel=True)
    assert "Intelligence: minimum" in official.dsr_problem(
        OfficialOptions("Kirin", 7, 1, dict(stats, int=1))
    )
    struct.pack_into("<II", data, OFF_HP_CURRENT, 1, 500)  # current, max HP
    _ds_file(dsr, b"DSRC", bytes(data))
    official.apply_file("ds1", dsr, options)
    char = DSRCharacter(_data=bytearray(read_character_file(dsr)))
    assert char.hp_current == char.hp_max
    assert (char.name, int(char.player_class), char.body_type) == ("Kirin", 7, 1)
    assert char.level == pyro["level"] + 20 - pyro["int"]
    assert char.get_flag(11800100) and char.get_flag(710)
    assert [f for f in official.DSR_FRAMPT_STATES if char.get_flag(f)] == [1644]

    entry = {"erc_url": "a.erc", "variants": {"alive": "b.erc", "preburn": "c.erc"}}
    assert official.has_alive_variant(entry)
    assert official.has_variant(entry, "preburn")
    assert official.file_url(entry, "erc_url", options) == "a.erc"
    options.erdtree_burned = False
    assert official.file_url(entry, "erc_url", options) == "c.erc"
    options.bosses_alive = True
    assert official.file_url(entry, "erc_url", options) == "b.erc"
