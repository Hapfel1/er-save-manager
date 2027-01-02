"""
AC6 section chain and PlayerGameData tests.

The fixture holds USER_DATA000 and USER_DATA009 of a new game written by
the game, decrypted (IV + body), SteamID zeroed.
"""

from __future__ import annotations

import struct
import zipfile
from datetime import UTC
from pathlib import Path

import pytest

from er_save_manager.games.AC6.container import (
    BEGIN,
    END,
    ContainerError,
    Entry,
    decrypt_entry,
    encrypt_entry,
)

FIXTURE = Path(__file__).parent / "fixtures" / "AC6_fresh_sanitized.zip"


def _fixture_entry(index: int) -> Entry:
    with zipfile.ZipFile(FIXTURE) as z:
        raw = z.read(f"USER_DATA{index:03d}.bin")
    entry = Entry(index, raw[:16], bytearray(raw[16:]))
    return decrypt_entry(index, encrypt_entry(entry))


def test_fixture_chain_round_trip():
    e0 = _fixture_entry(0)
    names = [s.name for s in e0.sections if not s.is_marker]
    assert names[:3] == ["SaveFileHeader", "GameDataMan", "Event"]
    achieve = e0.find("GameDataMan/MissionAchieve")
    (count,) = struct.unpack_from("<I", achieve.data, 0)
    assert len(achieve.data) >= 4 + count * 5
    assert e0.build_body() == bytes(e0.body)
    e9 = _fixture_entry(9)
    assert e9.find("SteamID") is not None
    assert e9.build_body() == bytes(e9.body)


def _section(name: bytes, data: bytes) -> bytes:
    return name.ljust(16, b"\0") + struct.pack("<II8x", len(data), 0) + data


def test_resized_section_keeps_entry_length():
    group = _section(BEGIN, b"") + _section(b"Inner", b"abc") + _section(END, b"")
    body = (
        _section(BEGIN, b"")
        + _section(b"Group", group)
        + _section(b"Flat", b"\x01\x02")
        + _section(END, b"")
    )
    body += b"\xaa" * 32
    entry = decrypt_entry(0, encrypt_entry(Entry(0, bytes(16), bytearray(body))))
    assert entry.find("Group/Inner").data == b"abc"
    assert entry.build_body() == body

    entry.find("Group/Inner").data = bytearray(b"abcdefgh")
    again = decrypt_entry(0, encrypt_entry(entry))
    assert len(again.body) == len(body)
    assert again.find("Group/Inner").data == b"abcdefgh"
    assert again.find("Flat").data == b"\x01\x02"

    entry.find("Flat").data = bytearray(len(body))
    with pytest.raises(ContainerError):
        encrypt_entry(entry)


def test_bad_checksum_rejected():
    entry = Entry(0, bytes(16), bytearray(_section(BEGIN, b"") + _section(END, b"")))
    raw = bytearray(encrypt_entry(entry))
    raw[-20] ^= 1
    with pytest.raises(ContainerError):
        decrypt_entry(0, bytes(raw))


def test_player_add_item_like_purchase():
    from er_save_manager.games.AC6.player import HANDLE_WEAPON, PlayerData

    pgd = _fixture_entry(0).find("GameDataMan/PlayerGameData")
    player = PlayerData(bytes(pgd.data))
    assert player.to_bytes() == bytes(pgd.data)
    before = player.inventory()
    last_slot = max(i for i, s in enumerate(player.slots) if s is not None)

    row = player.add_item(10300000)
    assert row.handle == HANDLE_WEAPON | (last_slot + 1)
    assert row.index == max(r.index for r in before) + 1
    goods = next(r for r in before if r.item_id >> 28 == 4)
    player.add_item(goods.item_id)

    again = PlayerData(player.to_bytes())
    rows = {r.item_id: r for r in again.inventory()}
    assert len(rows) == len(before) + 1
    assert rows[10300000].quantity == 1
    assert rows[goods.item_id].quantity == goods.quantity + 1
    assert len(player.to_bytes()) == len(pgd.data) + 8


def test_emblem_list_add_and_file_round_trip():
    from datetime import datetime

    from er_save_manager.games.AC6 import designs as D
    from er_save_manager.games.AC6 import emblem_image as EI

    square = EI.Node(EI.SQUARE, scale_x=2048, scale_y=2048, rgba=(255, 0, 0, 100))
    group = EI.Node(EI.GROUP, children=[square, EI.Node(102, x=-160, flag=True)])
    image = EI.build([square, group])
    assert EI.build(EI.parse(image)) == image
    assert sum(n.count() for n in EI.parse(image)) == 3

    record = D.import_emblem(D.export_emblem(D.EmblemRecord.new(image, 2)))
    entry = Entry(D.EMBLEM_ENTRY, bytes(16), bytearray(0x400))
    emblems = D.EmblemList(entry)
    assert emblems.head == 0 and emblems.has_room(record.raw)
    emblems.add(record.with_category(3))
    over = EI.build([EI.Node(EI.SQUARE)] * (EI.MAX_SHAPES + 1))
    with pytest.raises(ContainerError):
        emblems.add(D.EmblemRecord.new(over))
    again = D.EmblemList(entry)
    assert again.head == 1
    assert [(r.category, r.image()) for r in again.records] == [(3, image)]
    assert len(entry.body) == 0x400

    # FILETIME, then year | ms << 12 | month << 22 | weekday << 26 | day << 29
    # | hour << 34 | minute << 39 | second << 45 (UTC)
    when = datetime(2026, 12, 24, 1, 29, 54, 135000, tzinfo=UTC)
    assert D.pack_datetime(when).hex() == "706e21474693dd01ea77081387ce0600"

    with pytest.raises(ContainerError):
        D.import_emblem(b"AC6DESIGN\0" + record.raw)


def test_picture_conversion_fits_limits():
    from PIL import Image, ImageDraw

    from er_save_manager.games.AC6 import emblem_image as EI

    picture = Image.new("RGBA", (40, 40), (0, 0, 0, 0))
    picture.paste((200, 30, 30, 255), (5, 5, 35, 35))
    picture.paste((20, 20, 220, 255), (15, 15, 25, 25))
    conv = EI.from_picture(picture, 16)
    assert 0 < conv.shapes <= 16
    assert EI.parse(EI.build(conv.layers)) == conv.layers
    rendered = EI.render(conv.layers, 64)
    assert rendered.getpixel((0, 0))[3] == 0
    centre = rendered.getpixel((32, 32))[:3]
    assert all(abs(a - b) <= 4 for a, b in zip(centre, (20, 20, 220), strict=True))

    # A white ring hole stays with "outside" and goes with "all"
    ring = Image.new("RGB", (60, 60), "white")
    ring.paste((0, 90, 0), (10, 10, 50, 50))
    ring.paste((255, 255, 255), (20, 20, 40, 40))
    outside = EI.remove_background(ring, False)
    assert outside.size == (40, 40) and outside.getpixel((20, 20))[3] == 255
    assert EI.remove_background(ring, True).getpixel((20, 20))[3] == 0
    assert EI.has_white_background(ring)

    # A picture of a game symbol becomes that symbol
    wolf = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
    wolf.paste((20, 30, 60, 255), (0, 0), EI.piece_mask(734))
    layers = EI.from_picture(wolf, 16).layers
    assert [n.piece for n in layers] == [734]

    # Mirror images count towards the limit, and later versions are closer
    found = list(EI.versions(picture, shapes=6))
    assert all(v.shapes <= 6 for v in found)
    assert [v.error for v in found] == sorted((v.error for v in found), reverse=True)

    # Slanted edges are traced: a square below one triangle
    flag = Image.new("RGB", (512, 512), "white")
    triangle = [(0, 0), (400, 0), (0, 300)]
    ImageDraw.Draw(flag).polygon(triangle, fill=(0, 60, 140))
    flag = flag.resize((256, 256), Image.LANCZOS)
    traced = EI.from_picture(flag, features=EI.OUTLINES)
    assert traced.shapes <= 4 and traced.error < 5

    # Shading inside a shape becomes gradients on that shape
    ramp = Image.linear_gradient("L").resize((128, 128))
    box = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
    shaded = Image.merge("RGB", (ramp, ramp, Image.new("L", ramp.size, 90)))
    box.paste(shaded.crop((16, 16, 112, 112)), (16, 16))
    traced = EI.from_picture(box, 4, features=EI.SHADED)
    assert traced.error < 5
    assert any(n.gradient for g in traced.layers for n in g.children)
    with pytest.raises(EI.EmblemImageError):
        EI.remove_background(Image.new("RGB", (9, 9), "white"), False)


def test_weapon_bay_check():
    from er_save_manager.games.AC6 import catalog

    arm = next(i for i, p in catalog.parts().items() if p["slot"] == "l_arm")
    back = next(i for i, p in catalog.parts().items() if p["slot"] == "l_back")
    assemble = [0xFFFFFFFF] * 16
    assemble[catalog.BACK_SLOTS[0]] = back
    assert not catalog.uses_weapon_bay(assemble)
    assemble[catalog.BACK_SLOTS[0]] = arm
    assert catalog.uses_weapon_bay(assemble)
    levels = [0] * len(catalog.tuning())
    assert not catalog.weapon_bay_unlocked(levels)
    bay = next(n for n in catalog.tuning() if n.tuning_id == catalog.WEAPON_BAY_TUNING)
    levels[bay.index] = 1
    assert catalog.weapon_bay_unlocked(levels)


def test_arena_cleared_written_sorted():
    from er_save_manager.games.AC6.save import AC6Save

    entry = _fixture_entry(0)
    save = AC6Save.__new__(AC6Save)
    save._game = entry
    save._find = entry.find
    assert save.arena_cleared() == []
    save.set_arena_cleared([201, 100, 105, 100])
    again = AC6Save.__new__(AC6Save)
    again._find = decrypt_entry(0, encrypt_entry(entry)).find
    assert again.arena_cleared() == [100, 105, 201]
    assert len(again._find("GameDataMan/NpcArena").data) == 4 + 3 * 4
    # OST chips count from the granted OsPoint rows, which follow the list
    tables = again.unlock_tables()
    assert tables[7] == [100, 105, 201] and {100, 105, 201} <= set(tables[3])

    from er_save_manager.games.AC6 import catalog

    final = catalog.arena_prerequisites(catalog.FINAL_ARENA)
    assert 100 in final and catalog.FINAL_ARENA not in final
    assert max(final) < catalog.FINAL_ARENA and not catalog.arena_prerequisites(100)
    # The first rank opens OS tuning with the arena
    assert catalog.arena_unlock_flags(100) == (3130, 3131)
    assert catalog.arena_unlock_flags(209)[0] in catalog.ARENA_UNLOCK_RESET


def test_clear_count_flags_and_mission_clear():
    from er_save_manager.games.AC6.save import AC6Save

    entry = _fixture_entry(0)
    save = AC6Save.__new__(AC6Save)
    save._game = entry
    save._find = entry.find
    save.set_clear_count(2)
    save.set_flag(3150, True)
    again = AC6Save.__new__(AC6Save)
    again._find = decrypt_entry(0, encrypt_entry(entry)).find
    assert again.clear_count == 2 and again.get_flag(3150)
    # A first clear adds a sorted row and keeps the training list after it
    tail = bytes(entry.find("GameDataMan/MissionAchieve").data[4:])
    save.set_mission_rank(2060, 4)
    save.set_mission_rank(2050, 0xFF)
    data = bytes(entry.find("GameDataMan/MissionAchieve").data)
    assert list(save.mission_ranks().items()) == [(2050, 0xFF), (2060, 4)]
    assert data.endswith(tail) and len(data) == 4 + 2 * 5 + len(tail)
    with pytest.raises(ValueError):
        again.get_flag(again.flag_count())
