"""
Dark Souls II: Scholar of the First Sin save file parser.

File layout (DS2SOFS0000.sl2, PC):
  BND4 container, identical shell to DS3/ER saves.
  PS4 userdata folders hold the same entries one per file (DS2PSContainer).

  [0x0000:0x0004]  Magic "BND4"
  [0x000C:0x0010]  Entry count u32 LE (23 in a full 10-slot save)
  [0x0040:0x0040+N*32]  Entry table, 32 bytes per entry

Entry table row (32 bytes at ENTRIES_START + index * ENTRY_STRIDE):
  +0x08  u32  Total entry size in file (checksum + IV + ciphertext)
  +0x10  u32  Absolute data offset in file

Per-entry blob at data_offset:
  [0x00:0x10]  MD5 checksum of (IV + ciphertext)
  [0x10:0x20]  AES-CBC IV (16 bytes)
  [0x20:end]   AES-128-CBC ciphertext

Decrypted plaintext layout (differs from DS3, which uses plain PKCS7):
  [0x00:0x04]  u32 LE length N of the actual game data
  [0x04:0x04+N]  game data
  [0x04+N:]    padding to the next 16-byte boundary, pad byte value == pad_len,
               omitted entirely when already aligned (pad_len == 0)

AES-128-CBC key (all DS2 SOTFS PC saves):
  59 9F 9B 69 96 40 A5 52 36 EE 2D 70 83 5E C7 44

Entry map (23 total):
  0        Global slot-occupancy summary (name + flag per character slot)
           +0x39: owner Steam64 as 16 lowercase hex digits + NUL (the save
           folder name); the game rejects the file under another account.
  1-10     Per-character profile slot: name, stats, souls, HP, NG+, inventory
  11-20    Per-character large slot (~501KB), one per character slot.
           Holds per-character data (differs between characters starting at
           offset 0x732, identical padding after ~0x5A87F). Mostly unmapped.
           Bonfire states, the last rested bonfire, NPC flags, NPC kill
           records and boss records are located through the bonfire id array
           (see Bonfires);
           everything else is preserved as-is on save.
  21       Single ~2MB entry: zlib-compressed (8-byte size header, then a
           standard zlib stream) nested BND4 archive of ~170 real entries.
           This is the game's static param/regulation data (EnemyParam,
           ItemParam, WeaponParam, SpEffectParam, RegulationEnglish.fmg,
           etc), embedded for version checking. NOT per-character save
           state; not useful for event flags or world state.
  22       Single ~13KB entry: same per-slot name cache as entry 0 (see
           CHARACTER_SELECT_ENTRY below). Rest of the entry unmapped.

Entry 21 is re-encrypted unchanged on save, and entry 22 only gets its name
cache updated. Entries 11-20 are only changed by bonfire and NPC edits.

Key source: DS2 SOTFS PC AES key from the souls_givifier project (jtesta).
Profile slot field offsets
(name/stats/souls/hp/ng/inventory) from the Dark-Souls-2-Save-Editor-PS4-PC
project
"""

from __future__ import annotations

import math
import struct
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import Enum
from functools import cached_property
from pathlib import Path

from er_save_manager import aes_cbc
from er_save_manager.games import ps_userdata
from er_save_manager.games.DS2.bonfire_database import BONFIRE_OBJECTS, BONFIRES
from er_save_manager.games.DS2.boss_arenas import ARENA_GENERATORS
from er_save_manager.games.DS2.boss_database import BOSS_NAMES
from er_save_manager.games.DS2.invader_database import INVADERS, Invader
from er_save_manager.games.DS2.item_database import (
    SEAMLESS_ITEMS,
    SEAMLESS_MAX_STACK,
)
from er_save_manager.games.DS2.npc_database import NPCS, NpcEntry
from er_save_manager.games.DS2.npc_generators import GENERATOR_ROWS
from er_save_manager.games.DS2.regulation import BossFight, ClassBase, Regulation
from er_save_manager.own_writes import atomic_write

DS2_KEY = bytes.fromhex("599f9b699640a55236ee2d70835ec744")

_BND4_MAGIC = b"BND4"
_ENTRIES_START = 0x40
_ENTRY_STRIDE = 32
_MD5_SIZE = 16
_IV_SIZE = 16
_HEADER_SIZE = _MD5_SIZE + _IV_SIZE

TOTAL_ENTRIES = 23
OCCUPANCY_ENTRY = 0
PROFILE_ENTRY_START = 1
CHARACTER_SLOTS = 10
BIG_ENTRY_START = PROFILE_ENTRY_START + CHARACTER_SLOTS  # 11-20, one per slot

# Profile slot field offsets, relative to the start of a decrypted profile
# entry's game data (entries 1-10).
# UTF-16 name with NUL terminator in 64 bytes, so at most 31 characters. The
# same 64 bytes are reserved in both load screen caches. The game crashes on
# a 32-character name, which leaves no terminator before the next field.
NAME_OFFSET = 960
NAME_SIZE = 64
# Appearance block: colors, FaceGen coefficients, body type and part ids
# (field layout in appearance.py).
APPEARANCE_OFFSET = 0xE8
APPEARANCE_SIZE = 0xA4
# Name length the vanilla character creation menu allows, and the field
# limit, which Seamless Co-op saves can use.
NAME_MAX_CHARS = 14
NAME_MAX_CHARS_SEAMLESS = NAME_SIZE // 2 - 1
SOULS_OFFSET = 60
# Largest value the u32 souls field holds; the game's own cap is unknown.
SOULS_MAX = 0xFFFFFFFF
# Attributes and level are u16.
_STAT_FIELD_MAX = 0xFFFF
HP_OFFSET = 72
# Stored 1-based: 1 is the first playthrough, 2 is NG+1, and so on.
# Character.new_game_plus exposes the 0-based cycle.
NG_OFFSET = 1028
NG_PLUS_MAX = 7

# Souls gained in total and in the current cycle, both u32. The game adds
# every soul gained to both; the cycle count restarts on NG+. Online
# matchmaking uses the total.
SOUL_MEMORY_OFFSET = 0x40
SOUL_MEMORY_CYCLE_OFFSET = 0x44

# Starting class, a u32 holding PlayerStatusParam row id / 10 - 1. An
# unedited character's attributes are at or above that row's. Bandit and
# Deprived are unconfirmed. Created-but-unused slots hold Deprived. The load screen caches in entries 0
# and 22 keep a u16 copy (see _CACHE_CLASS_FROM_NAME).
STARTING_CLASS_OFFSET = 0x400
STARTING_CLASSES = {
    1: "Warrior",
    2: "Knight",
    4: "Bandit",
    6: "Cleric",
    7: "Sorcerer",
    8: "Explorer",
    9: "Swordsman",
    10: "Deprived",
}

# Load position: u32 map id (AA << 24 | BB << 16), f32 x, y, z, f32 angle in
# radians (facing sin(angle) in x, cos(angle) in z). The game loads the
# character into this map at this point. Two u32 follow that change with the
# position (unknown meaning); set_position leaves them.
POSITION_OFFSET = 0x183C
# Second copy of the position: f32 x, y, z, f32 1.0, then the facing as
# f32 sin(angle), 0, cos(angle); a u32 copy of the map id follows.
_BODY_POSITION_OFFSET = 0x39C
_BODY_FACING_OFFSET = 0x3AC
_BODY_MAP_OFFSET = 0x3BC
# Arriving at a bonfire places the character this far from the bonfire object,
# on the side opposite the object's facing, turned toward it.
_BONFIRE_ARRIVAL_DISTANCE = 1.1

# Remaining torch time in seconds, a float32.
TORCH_TIME_OFFSET = 0x11E94

# Profile order of the attributes matches the game's class param rows:
# vigor, endurance, vitality, attunement, strength, dexterity,
# intelligence, faith, adaptability.
STAT_OFFSETS = {
    "level": 0x38,
    "vigor": 0x20,
    "attunement": 0x26,
    "endurance": 0x22,
    "vitality": 0x24,
    "strength": 0x28,
    "dexterity": 0x2A,
    "intelligence": 0x2C,
    "faith": 0x2E,
    "adaptability": 0x30,
}

LEVEL_STAT_KEYS = [k for k in STAT_OFFSETS if k != "level"]


INVENTORY_START = 0x1E2C
INVENTORY_END = 0x10E1C
INVENTORY_SLOT_SIZE = 16

# Equipment block in the profile entry: a u32 header, then equipped items by
# item id (u32 each, 0xFFFFFFFF for an empty slot). Which carried entry a slot
# uses is in the index table at EQUIPMENT_INDEX_OFFSET:
#   +0x04  6 weapon slots, left and right hand alternating; 3400000 is the
#          unarmed placeholder
#   +0x1C  4 armor slots (head, chest, hands, legs) holding the armor param
#          id, which is the inventory item id minus 10000000
#   +0x2C  2 u32 of unknown use, normally 0
#   +0x34  4 ammo slots: arrows 1, arrows 2, bolts 1, bolts 2
#   +0x44  4 ring slots
#   +0x54  10 belt item slots
# The attuned spells follow the block (outside the load screen's copy) as 14
# slots packed from the first, one per spell whatever its slot cost (the
# 3-slot Affinity takes a single slot).
EQUIPMENT_OFFSET = 0x188
EQUIPMENT_HEADER = 0x1E
_EQUIP_WEAPONS = (0x04, 6)
_EQUIP_ARMOR = (0x1C, 4)
_EQUIP_AMMO = (0x34, 4)
_EQUIP_RINGS = (0x44, 4)
_EQUIP_BELT = (0x54, 10)
_EQUIP_SPELLS = (0x7C, 14)
_UNARMED_ID = 3400000
_ARMOR_ID_OFFSET = 10000000
_EMPTY_EQUIP = 0xFFFFFFFF
# Armor param ids of the bare head, chest, hands and legs, held by an armor
# slot with nothing equipped.
_BARE_ARMOR_IDS = (11001100, 11001101, 11001102, 11001103)

# Which carried entry each equipment slot uses: u16 inventory positions
# (index into the list at INVENTORY_START), 0xFFFF for an empty slot. Weapons
# are ordered right then left hand per set (R1, L1, R2, L2, R3, L3), the
# reverse pairing of the id block, then 4 armor, 4 ring, 4 ammo, 10 belt and
# 14 spell slots.
EQUIPMENT_INDEX_OFFSET = 0x11E30
_INDEX_WEAPONS = 0
_INDEX_ARMOR = 6
_INDEX_RINGS = 10
_INDEX_AMMO = 14
_INDEX_BELT = 18
_INDEX_SPELLS = 28

# 4 x u16 quantity of the entry in each ammo slot, in the id block's ammo
# order, 0 for an empty slot. The game writes it when ammo is equipped.
_AMMO_QUANTITY_OFFSET = 0x25C
# Ammo item ids: arrows and greatarrows below this, bolts from it on.
_FIRST_BOLT_ID = 60910000
# Ammo slots that hold bolts, by position in the id block.
AMMO_BOLT_SLOTS = frozenset({2, 3})

# u8 index of the selected attuned spell, 0xFF with none selected. The game
# sets it to 0 when the first spell is attuned.
_SELECTED_SPELL_OFFSET = 0x10E2D
_NO_SELECTED_SPELL = 0xFF

# Equippable items that add attunement slots, by item id: Black Witch Hat and
# Southern Ritual Band, +1 and +2. Their effect is a SpEffect, which the
# embedded params do not include, so the counts are soulsplanner.com's.
_ATTUNEMENT_SLOT_ITEMS = {21501100: 1, 40350000: 1, 40350001: 2, 40350002: 3}
_EMPTY_INDEX = 0xFFFF

# Entry 22 keeps a copy of every slot's equipment block for the load screen,
# at this offset plus _OCC_STRIDE per slot. It matches the profile's block
# unless the slot's copy was never written.
_SELECT_EQUIPMENT_OFFSET = 0xD0
_EQUIPMENT_BLOCK_SIZE = 0x7C

# Passed to Character.equip for a slot to leave unchanged.
KEEP_SLOT = object()

# Stack limit used for items the regulation does not know.
_DEFAULT_MAX_STACK = 99
_SEAMLESS_IDS = frozenset(
    int.from_bytes(bytes.fromhex(h), "little") for h in SEAMLESS_ITEMS.values()
)

# Categories stored in the key item list instead of the main inventory.
KEY_LIST_CATEGORIES = frozenset({"keys", "gestures"})

# Categories where an item can be owned only once.
UNIQUE_CATEGORIES = frozenset({"gestures", "seamless"})

# Non-stackable categories where quantity means separate inventory entries.
MULTI_COPY_CATEGORIES = frozenset({"weapons"})

# Categories whose items carry an upgrade level in their inventory entry.
UPGRADABLE_CATEGORIES = frozenset({"weapons", "armors"})
_UPGRADE_MASK = 0xFF
_INFUSION_SHIFT = 8

# Bit of an inventory entry's unk_1 that marks it as stored in the item box.
# Box items share the main inventory list with carried ones. The game moves
# an entry by emptying its slot and writing it, flag set and quantity kept,
# into the slot after the last used entry; freed slots are not reused.
# Carried entries hold 0 here.
ITEM_BOX_FLAG = 0x100

KEY_ITEMS_START = 0x10E30
KEY_ITEMS_END = 0x11DF0

# Bonfire state in a slot's large entry. An array of ascending u16 ids, one per
# bonfire in BONFIRES, is followed by two byte arrays in the same order:
# - lit state, _BONFIRE_ID_CAPACITY ids (0x200 bytes) after the id array:
#   0 unlit, 1 lit
# - Bonfire Ascetics burned there, _BONFIRE_ID_CAPACITY bytes after the lit
#   array. The game shows intensity as this count + 1 + the NG+ cycle, up to
#   BONFIRE_MAX_INTENSITY.
# Burning an Ascetic also sets an 8-byte value per bonfire, starting
# _BONFIRE_ASCETIC_MARK_AFTER_IDS bytes after the id array, to -5. Its meaning
# is unknown and the shown intensity does not depend on it, so it is left
# untouched.
# Saves hold up to three copies of the three arrays, and a slot can lack the
# extra ones. The copies hold the same values, so every copy found is updated.
_BONFIRE_ID_CAPACITY = 256
# A lit byte above this marks a copy as unreadable. The game writes only 0 and
# 1; older editor versions stored levels up to 8 there.
_BONFIRE_PLAUSIBLE_LEVEL = 99
_BONFIRE_ASCETIC_MARK_AFTER_IDS = 0x400
# Highest intensity the game shows. Difficulty stops rising at 8.
BONFIRE_MAX_INTENSITY = 8

# Two more structures sit at fixed distances from the first bonfire id array in
# the same entry, so they are found through it.
# - The last rested bonfire, _LAST_RESTED_AFTER_IDS bytes after the id array:
#   u32 map id (AA << 24 | BB << 16), u32 bonfire id, u32 state. A rest writes
#   the bonfire's map and id with state 0; a character that never rested (or
#   just started a new cycle) holds m10_02, bonfire 0, state 2. Death and the
#   Homeward Bone return the character to this bonfire.
# - The NPC flag object starts _NPC_FLAGS_BEFORE_IDS bytes before the id array.
#   Its global event flags hold the NPC states, see npc_database.
_LAST_RESTED_AFTER_IDS = 0xC00
_NPC_FLAGS_BEFORE_IDS = 0x15A0
# Bytes besides his generator kill count that Lenigrast's kill writes, as
# (offset from the first bonfire id array, length in bytes). They are zero
# while he was never killed.
_LENIGRAST_KILL_RECORDS: tuple[tuple[int, int], ...] = (
    (-0x27440, 4),
    (-0x27040, 2),
    (-0x2703D, 1),
    (-0x5B8, 2),
    (0x5A94, 2),
    (0x119C, 6),
    (0x11A4, 4),
)
# Event data, found through the first bonfire id array like the structures
# above. Flags are one bit each, most significant bit first.
# - Global event flags _GLOBAL_FLAG_FIRST to _GLOBAL_FLAG_LAST start
#   _GLOBAL_FLAGS_IN_OBJECT bytes into the NPC flag object.
# - Map event flags A BB LLLLLL (map mA0_BB, local flag L) have one block of
#   _MAP_FLAG_BLOCK_SIZE bytes per map for local flags 0 to 199. The blocks
#   follow the order of the per-map records, the first one starting
#   _MAP_FLAGS_BEFORE_IDS bytes before the id array.
# - Global event values are u32 counters indexed by id, starting
#   _EVENT_VALUES_BEFORE_IDS bytes before the id array.
# No other flag ids are stored: map flags with a local id from 200 up (chests,
# NPC ghost flags) and the 7 and 8 digit ids are not saved; chests and levers
# keep their state in the per-map object records instead.
# The first _GLOBAL_FLAG_COPY_BYTES bytes of the global flags, the map flag
# blocks and the values have a second copy _EVENT_COPY_DISTANCE bytes further
# on. Other data follows the copied global flags. The game updates the copied
# global flags and values together with the first copy. A map block's copy is
# either equal to the block or all zero; the game updates an equal copy with
# the block and leaves a zero copy until it copies the whole block (a warp
# does), so a map flag is written to the copy only while the copy is equal.
_GLOBAL_FLAG_FIRST = 100000
_GLOBAL_FLAG_LAST = 119999
_GLOBAL_FLAG_COPY_BYTES = 428
_GLOBAL_FLAGS_IN_OBJECT = 8
_MAP_FLAGS_BEFORE_IDS = 0xBD0
_MAP_FLAG_BLOCK_SIZE = 25
_EVENT_VALUES_BEFORE_IDS = 0x7B4
_EVENT_COPY_DISTANCE = 0x604C
# Per-map records, one per map in a fixed order, each starting with a u32 map
# id (area << 24 | block << 16). The first starts _MAP_RECORDS_BEFORE_IDS bytes
# before the first bonfire id array.
# Each record holds, after a 16-byte header (u32 map id, u32 generator count),
# a list of _MAP_GENERATOR_CAPACITY u16 generator ids and then one u8 kill
# count per row of the map's GeneratorParam, in row order. The id list holds
# the GeneratorParam row ids in that order, so kill count i belongs to id i.
# A Bonfire Ascetic resets the map's kill counts.
_MAP_RECORDS_BEFORE_IDS = 0x282A8
_MAP_RECORD_SIZE = 0xB10
_MAP_GENERATOR_COUNT_IN_RECORD = 4
_MAP_RECORD_HEADER = 0x10
_MAP_GENERATOR_CAPACITY = 256
_MAP_KILL_COUNTS_IN_RECORD = _MAP_RECORD_HEADER + 2 * _MAP_GENERATOR_CAPACITY
# After the kill counts, one u32 id and one u32 state per generator row. Rows
# of never-killed invaders hold 0 in the id; some killed ones hold the
# generator's GeneratorRegistParam id and a state.
_MAP_ENEMY_IDS_IN_RECORD = _MAP_KILL_COUNTS_IN_RECORD + _MAP_GENERATOR_CAPACITY
_MAP_ENEMY_STATES_IN_RECORD = _MAP_ENEMY_IDS_IN_RECORD + 4 * _MAP_GENERATOR_CAPACITY
# Map object and treasure state, found through the first bonfire id array.
# - One block of _OBJECT_BLOCK_SIZE bytes per map, the blocks back to back in
#   first-visit order somewhere after the id array (the start moves with the
#   data before it, so the chain is found by scanning): u32 map id, u32 object
#   count, _OBJECT_BLOCK_CAPACITY x (u32 instance id, u32 state, low byte
#   used), _OBJECT_BLOCK_CAPACITY x u32 treasure instance id, as many u32
#   treasure states. Every map's objects are filled in; the treasure lists of
#   maps the character never entered hold uninitialized memory.
# - The live object list of the maps loaded at save time, _LIVE_OBJECTS_AFTER_IDS
#   bytes after the id array: u32 map count, then per map u32 map id, u32
#   record count and 16-byte records whose second u32 holds the state in byte
#   2 and whose fourth holds instance id * 4 below bit 29.
# - The live treasure list, _LIVE_TREASURE_IDS_AFTER_IDS bytes after the id
#   array: _LIVE_TREASURE_CAPACITY u32 instance ids, then as many u32 states.
# The game reads every copy, so writes go to all of them.
# Treasure state: bits 0-9 one bit per item of the lot, bits 10-19 the items
# still lying there, bit 20 set once the treasure is placed, bit 24 once taken.
# Instance ids are AA BB LLLL for map mAA_BB.
_OBJECT_BLOCK_SIZE = 0xC08
_OBJECT_BLOCK_CAPACITY = 192
_LIVE_OBJECTS_AFTER_IDS = 0xC50
_LIVE_OBJECT_RECORD_SIZE = 16
_LIVE_TREASURE_IDS_AFTER_IDS = 0x4C64
_LIVE_TREASURE_CAPACITY = 1024
_TREASURE_PLACED = 0x100000
_TREASURE_TAKEN = 0x1000000
_TREASURE_ITEMS_MASK = 0x3FF
_TREASURE_PRESENT_SHIFT = 10
# Door object states. Doors whose open state is not in world_flags.json are
# not edited.
DOOR_CLOSED_STATE = 10
CHEST_CLOSED_STATE = 20
CHEST_OPEN_STATE = 80

# Highest defeat count the editor writes. The game stores a u32 and adds one
# per win.
BOSS_MAX_DEFEATS = 999

# The byte after Lenigrast's last entry goes from 0 to 3 on his kill, but
# holds other values in slots without that kill, so it is cleared only
# together with a present record.
_LENIGRAST_RECORD_TAIL = 0x11A8

# Occupancy entry (entry 0) layout: fixed stride per character slot.
_OCC_STRIDE = 496
_OCC_FLAG_OFFSET = 892
_OCC_NAME_OFFSET = 1286
_OCC_NAME_SIZE = NAME_SIZE

CHARACTER_SELECT_ENTRY = 22
_SELECT_NAME_OFFSET = 442
_SELECT_NAME_SIZE = NAME_SIZE
# Per-slot load screen record in entries 0 and 22: u16 level at name + 0x4A,
# u16 starting class at name + 0x4C, a copy of the profile's.
_CACHE_LEVEL_FROM_NAME = 0x4A
# u32 play time in seconds at name + 0x42; the profile holds no copy.
_CACHE_PLAYTIME_FROM_NAME = 0x42
_CACHE_CLASS_FROM_NAME = 0x4C
# The records also hold a copy of the profile's appearance block.
_CACHE_APPEARANCE_FROM_NAME = -0x18A
# Rebuilding a whole record (a slot the game never created holds zeros).
# Offsets from the record start (name - 0x18A); "profile" means a copy of
# the slot's profile entry bytes.
#   +0x000 profile 0xE8-0x18C (appearance block)
#   +0x0A4 entry 22: profile 0x18C-0x23C (equipment, attuned spells);
#          entry 0: _RECORD_BARE_EQUIPMENT
#   +0x154 profile 0x23C-0x25C
#   +0x174 9 x u16 attributes, profile 0x20-0x32
#   +0x186 u16 1, +0x188 u16 6
#   name + 0x46 u32 map as decimal AABBCCDD of the profile's load map id
#   name + 0x4E u8 profile 0xBD, + 0x4F u8 13, + 0x50 u8 profile 0xE6,
#   + 0x51 u8 2, + 0x5A u32 0x000F01C0
# Name, level, class and play time are written by their own syncs.
_RECORD_SIZE = _OCC_STRIDE
_RECORD_PROFILE_COPIES = (
    (0x000, APPEARANCE_OFFSET, APPEARANCE_SIZE),
    (0x154, 0x23C, 0x20),
    (0x174, 0x20, 0x12),
)
_RECORD_EQUIPMENT = 0x0A4
_RECORD_EQUIPMENT_PROFILE = (0x18C, 0x23C)
# Entry 0's record keeps bare equipment instead: six weapon slots of
# fists (3400000), the four bare armor pieces (11001100-11001103), two
# zero u32, then 0xFF to the end of the block.
_RECORD_BARE_EQUIPMENT = (
    struct.pack("<6I", *(3400000,) * 6)
    + struct.pack("<4I", 11001100, 11001101, 11001102, 11001103)
    + bytes(8)
).ljust(0x154 - _RECORD_EQUIPMENT, b"\xff")
_RECORD_CONSTANTS = ((0x186, struct.pack("<HH", 1, 6)),)
_RECORD_MAP_FROM_NAME = 0x46

_RECORD_NAME_CONSTANTS = (
    (0x4F, b"\x0d"),
    (0x51, b"\x02"),
    (0x5A, struct.pack("<I", 0x000F01C0)),
)
_RECORD_NAME_PROFILE_BYTES = ((0x4E, 0xBD), (0x50, 0xE6))


def _record_map_value(map_id: int) -> int:
    """Map id mAA_BB_CC_DD as the load screen records store it: the decimal
    number AABBCCDD."""
    return sum(
        ((map_id >> shift) & 0xFF) * scale
        for shift, scale in ((24, 1000000), (16, 10000), (8, 100), (0, 1))
    )


# Claim keys (ui.pending.claim) of the stored values that staged edits write,
# one spelling per value for every page. An event flag is its flag id, which
# names the bit in both copies of a global flag; the other values are tuples.
LAST_RESTED_KEY = ("last rested",)
# Both position copies in the profile entry.
POSITION_KEY = ("position",)


def bonfire_key(bonfire_id: int) -> tuple:
    """Lit byte and Ascetic count of a bonfire, in every copy."""
    return ("bonfire", bonfire_id)


def event_value_key(value_id: int) -> tuple:
    """Global event value, both copies."""
    return ("event value", value_id)


def generator_row_key(map_id: int, row: int) -> tuple:
    """Kill count, enemy id and state of one generator row in a map record."""
    return ("generator row", map_id, row)


def object_key(instance_id: int) -> tuple:
    """Map object state, in the blocks and the live list."""
    return ("object", instance_id)


def treasure_key(instance_id: int) -> tuple:
    """Treasure state, in the blocks and the live list."""
    return ("treasure", instance_id)


def bytes_key(offset: int, length: int) -> tuple:
    """Bytes of the slot's large entry outside the structures above."""
    return ("bytes", offset, length)


def _map_records(data: bytes | bytearray, anchor: int) -> list[tuple[int, int]]:
    """(map id, record offset) of every per-map record, in save order."""
    records = []
    offset = anchor - _MAP_RECORDS_BEFORE_IDS
    while offset >= 0 and offset + 4 <= len(data):
        map_id = struct.unpack_from("<I", data, offset)[0]
        if map_id & 0xFFFF or not map_id:
            break
        records.append((map_id, offset))
        offset += _MAP_RECORD_SIZE
    return records


class Bonfires:
    """View over the bonfire lit states and intensities in one slot's large
    entry. cycle is the character's 0-based NG+ cycle, which the game adds to
    every bonfire's intensity.

    The id arrays are found by their content rather than by a fixed offset. A
    copy whose lit bytes are implausible is ignored, so unreadable slot data
    yields no blocks.
    """

    def __init__(
        self,
        data: bytearray,
        cycle: int = 0,
        bonfire_maps: dict[int, int] | None = None,
    ) -> None:
        self._data = data
        self._cycle = max(0, cycle)
        self._bonfire_maps = bonfire_maps or {}
        self._ids = list(BONFIRES)
        pattern = struct.pack(f"<{len(self._ids)}H", *self._ids)
        self._id_offsets: list[int] = []
        self._lit_offsets: list[int] = []
        content = bytes(data)
        start = 0
        while (found := content.find(pattern, start)) != -1:
            lit = found + _BONFIRE_ID_CAPACITY * 2
            end = lit + _BONFIRE_ID_CAPACITY + len(self._ids)
            if (
                end <= len(data)
                and max(data[lit : lit + len(self._ids)]) <= _BONFIRE_PLAUSIBLE_LEVEL
            ):
                self._id_offsets.append(found)
                self._lit_offsets.append(lit)
            start = found + len(pattern)

    @property
    def found(self) -> bool:
        return bool(self._lit_offsets)

    @property
    def anchor(self) -> int:
        """Offset of the first bonfire id array, the reference point for the
        other structures stored beside it."""
        return self._id_offsets[0]

    def lit(self) -> dict[int, bool]:
        """Bonfire id to lit state, read from the first copy."""
        base = self._lit_offsets[0]
        return {
            bonfire_id: bool(self._data[base + index])
            for index, bonfire_id in enumerate(self._ids)
        }

    @property
    def min_intensity(self) -> int:
        """Intensity of a bonfire without Bonfire Ascetics in this cycle."""
        return min(self._cycle + 1, BONFIRE_MAX_INTENSITY)

    def intensities(self) -> dict[int, int]:
        """Bonfire id to the intensity the game shows, read from the first
        copy."""
        base = self._lit_offsets[0] + _BONFIRE_ID_CAPACITY
        return {
            bonfire_id: min(
                self._data[base + index] + self.min_intensity, BONFIRE_MAX_INTENSITY
            )
            for index, bonfire_id in enumerate(self._ids)
        }

    @property
    def last_rested(self) -> int | None:
        """Id of the bonfire the character last rested at, or None when the
        stored value is not a known bonfire."""
        offset = self.anchor + _LAST_RESTED_AFTER_IDS
        if offset + 12 > len(self._data):
            return None
        value = struct.unpack_from("<I", self._data, offset + 4)[0]
        return value if value in BONFIRES else None

    def can_set_last_rested(self, bonfire_id: int) -> bool:
        """Whether the bonfire's map is known, which set_last_rested needs."""
        return (
            bonfire_id in BONFIRES
            and bonfire_id in self._bonfire_maps
            and self.anchor + _LAST_RESTED_AFTER_IDS + 12 <= len(self._data)
        )

    def set_last_rested(self, bonfire_id: int) -> bool:
        """Make a bonfire the last rested one, as resting there does, and light
        it in every copy. The character's current position is not changed.
        Return whether anything changed. Raises ValueError for a bonfire whose
        map is unknown."""
        if not self.can_set_last_rested(bonfire_id):
            raise ValueError(f"Map of bonfire {bonfire_id} is unknown")
        offset = self.anchor + _LAST_RESTED_AFTER_IDS
        record = struct.pack("<3I", self._bonfire_maps[bonfire_id], bonfire_id, 0)
        changed = self._data[offset : offset + 12] != record
        self._data[offset : offset + 12] = record
        changed |= self.set_lit([bonfire_id], True) > 0
        return changed

    def set_lit(self, bonfire_ids: Iterable[int], lit: bool) -> int:
        """Light or unlight bonfires in every copy and return how many changed
        in the first copy. Intensities are kept. Unlighting never touches the
        last rested bonfire, since the game loads the character there."""
        wanted = {b for b in bonfire_ids if b in BONFIRES}
        if not lit:
            wanted.discard(self.last_rested)
        changed = 0
        for copy, base in enumerate(self._lit_offsets):
            for index, bonfire_id in enumerate(self._ids):
                if bonfire_id not in wanted:
                    continue
                current = self._data[base + index]
                if lit and current == 0:
                    self._data[base + index] = 1
                elif not lit and current != 0:
                    self._data[base + index] = 0
                else:
                    continue
                if copy == 0:
                    changed += 1
        return changed

    def set_intensity(self, bonfire_ids: Iterable[int], intensity: int) -> int:
        """Set the intensity of bonfires in every copy and return how many
        changed in the first copy. Unlit bonfires are lit, and a lit byte above
        1 left by older editor versions is reset to 1. Raises ValueError
        outside min_intensity to BONFIRE_MAX_INTENSITY."""
        if not self.min_intensity <= intensity <= BONFIRE_MAX_INTENSITY:
            raise ValueError(
                f"Bonfire intensity must be {self.min_intensity} to "
                f"{BONFIRE_MAX_INTENSITY} in this cycle"
            )
        ascetics_wanted = intensity - self.min_intensity
        wanted = {b for b in bonfire_ids if b in BONFIRES}
        changed = 0
        for copy, base in enumerate(self._lit_offsets):
            for index, bonfire_id in enumerate(self._ids):
                if bonfire_id not in wanted:
                    continue
                lit = base + index
                ascetics = lit + _BONFIRE_ID_CAPACITY
                if self._data[lit] == 1 and self._data[ascetics] == ascetics_wanted:
                    continue
                self._data[lit] = 1
                self._data[ascetics] = ascetics_wanted
                if copy == 0:
                    changed += 1
        return changed


@dataclass
class NpcState:
    entry: NpcEntry
    hostile: bool
    dead: bool


@dataclass(frozen=True)
class InvaderState:
    invader: Invader
    # None when the map record does not list the generators yet (map not
    # reached).
    killed: bool | None


class NpcStates:
    """View over the NPC states in one slot's large entry.

    An NPC counts as hostile while any flag of their hostile block is set, and
    as dead while any flag of their death block is set or one of their
    generators has a kill count. With a kill count left over they stay dead in
    game even with their flags clear. Reviving clears both flag blocks and
    the kill counts, which is the state before the kill. Calming clears the
    hostile block only. Only the first copy of the global flags is used: the
    second copy does not mirror this flag range.
    """

    def __init__(
        self, data: bytearray, anchor: int, map_records: dict[int, int]
    ) -> None:
        self._data = data
        self._anchor = anchor
        self._map_records = map_records

    def _flag_span(self, flag: int) -> tuple[int, int]:
        index = flag - _GLOBAL_FLAG_FIRST
        offset = (
            self._anchor - _NPC_FLAGS_BEFORE_IDS + _GLOBAL_FLAGS_IN_OBJECT + index // 8
        )
        return offset, 0x80 >> (index % 8)

    def _any_flag(self, flags: Iterable[int]) -> bool:
        return any(self._data[o] & m for o, m in map(self._flag_span, flags))

    def _clear_flags(self, flags: Iterable[int]) -> bool:
        touched = False
        for offset, mask in map(self._flag_span, flags):
            if self._data[offset] & mask:
                self._data[offset] &= ~mask & 0xFF
                touched = True
        return touched

    def _kill_rows(self, entry: NpcEntry) -> list[tuple[int, int]]:
        """(map id, row) of the entry's generators in the maps with a record."""
        return [
            (map_id, row)
            for generator in entry.generators
            for map_id, row in GENERATOR_ROWS.get(generator, ())
            if map_id in self._map_records
        ]

    def _kill_count_offsets(self, entry: NpcEntry) -> list[int]:
        return [
            self._map_records[map_id] + _MAP_KILL_COUNTS_IN_RECORD + row
            for map_id, row in self._kill_rows(entry)
        ]

    def _extra_record_spans(self, entry: NpcEntry) -> list[tuple[int, int]]:
        if entry.name != "Blacksmith Lenigrast":
            return []
        return [
            (self._anchor + offset, length)
            for offset, length in _LENIGRAST_KILL_RECORDS
            if self._anchor + offset >= 0
            and self._anchor + offset + length <= len(self._data)
        ]

    def _killed(self, entry: NpcEntry) -> bool:
        return any(self._data[o] for o in self._kill_count_offsets(entry)) or any(
            any(self._data[o : o + n]) for o, n in self._extra_record_spans(entry)
        )

    def _clear_kills(self, entry: NpcEntry) -> bool:
        touched = False
        for offset in self._kill_count_offsets(entry):
            if self._data[offset]:
                self._data[offset] = 0
                touched = True
        spans = self._extra_record_spans(entry)
        if any(any(self._data[o : o + n]) for o, n in spans):
            for offset, length in spans:
                self._data[offset : offset + length] = bytes(length)
            tail = self._anchor + _LENIGRAST_RECORD_TAIL
            if tail < len(self._data):
                self._data[tail] = 0
            touched = True
        return touched

    def claim_keys(self, entry: NpcEntry, calm: bool = False) -> set:
        """Claim keys of what revive (or calm) writes for the entry."""
        keys: set = set(entry.hostile_flags)
        if calm:
            return keys
        keys.update(entry.death_flags)
        keys.update(generator_row_key(m, r) for m, r in self._kill_rows(entry))
        spans = self._extra_record_spans(entry)
        keys.update(bytes_key(o, n) for o, n in spans)
        tail = self._anchor + _LENIGRAST_RECORD_TAIL
        if spans and tail < len(self._data):
            keys.add(bytes_key(tail, 1))
        return keys

    def invader_claim_keys(self, invader: Invader) -> set:
        """Claim keys of what reset_invaders writes for the invader."""
        rows = self._generator_rows(invader.map_id, invader.generators) or []
        return set(invader.flags) | {
            generator_row_key(invader.map_id, row) for _record, row in rows
        }

    def states(self) -> list[NpcState]:
        return [
            NpcState(
                entry,
                self._any_flag(entry.hostile_flags),
                self._any_flag(entry.death_flags) or self._killed(entry),
            )
            for entry in NPCS
        ]

    def revive(self, names: Iterable[str]) -> int:
        """Clear the hostile and death flags and the kill counts of the named
        NPCs and return how many changed."""
        wanted = set(names)
        changed = 0
        for entry in NPCS:
            if entry.name not in wanted:
                continue
            touched = self._clear_flags(entry.hostile_flags)
            touched |= self._clear_flags(entry.death_flags)
            touched |= self._clear_kills(entry)
            changed += touched
        return changed

    def _generator_rows(
        self, map_id: int, generators: Iterable[int]
    ) -> list[tuple[int, int]] | None:
        """(record offset, row index) of each generator the map's record
        lists, or None when the record lists none of them."""
        record = self._map_records.get(map_id)
        if record is None:
            return None
        count = struct.unpack_from(
            "<I", self._data, record + _MAP_GENERATOR_COUNT_IN_RECORD
        )[0]
        listed = struct.unpack_from(
            f"<{min(count, _MAP_GENERATOR_CAPACITY)}H",
            self._data,
            record + _MAP_RECORD_HEADER,
        )
        rows = [(record, listed.index(g)) for g in generators if g in listed]
        return rows or None

    def invader_states(self) -> list[InvaderState]:
        states = []
        for invader in INVADERS:
            rows = self._generator_rows(invader.map_id, invader.generators)
            killed = None
            if rows is not None:
                killed = any(
                    self._data[record + _MAP_KILL_COUNTS_IN_RECORD + row]
                    for record, row in rows
                ) or self._any_flag(invader.flags)
            states.append(InvaderState(invader, killed))
        return states

    def reset_invaders(self, invaders: Iterable[Invader]) -> int:
        """Clear the kill counts, enemy records and death flags of the given
        invaders, which is their state before the first invasion, and return
        how many changed."""
        changed = 0
        for invader in invaders:
            touched = self._clear_flags(invader.flags)
            for record, row in (
                self._generator_rows(invader.map_id, invader.generators) or []
            ):
                kill = record + _MAP_KILL_COUNTS_IN_RECORD + row
                enemy = record + _MAP_ENEMY_IDS_IN_RECORD + 4 * row
                state = record + _MAP_ENEMY_STATES_IN_RECORD + 4 * row
                if self._data[kill]:
                    self._data[kill] = 0
                    self._data[enemy : enemy + 4] = bytes(4)
                    self._data[state : state + 4] = bytes(4)
                    touched = True
            changed += touched
        return changed

    def calm(self, names: Iterable[str]) -> int:
        """Clear the hostile flags of the named NPCs and return how many
        changed."""
        wanted = set(names)
        return sum(
            self._clear_flags(entry.hostile_flags)
            for entry in NPCS
            if entry.name in wanted
        )


def _map_flag_span(anchor: int, maps: list[int], flag: int) -> tuple[int, int] | None:
    """Byte offset and mask of a map event flag, or None when its map has no
    record or the local id is outside the map's block."""
    area = flag // 100_000_000 * 10
    block = flag // 1_000_000 % 100
    local = flag % 1_000_000
    map_id = area << 24 | block << 16
    if map_id not in maps or local >= _MAP_FLAG_BLOCK_SIZE * 8:
        return None
    offset = (
        anchor
        - _MAP_FLAGS_BEFORE_IDS
        + maps.index(map_id) * _MAP_FLAG_BLOCK_SIZE
        + local // 8
    )
    return offset, 0x80 >> (local % 8)


class EventFlags:
    """Event flags of one slot: the global flags 100000-119999 and the map
    flags A BB LLLLLL with a local id below 200. Reads the first copy of a
    flag and writes both copies where the second one holds it."""

    def __init__(self, data: bytearray, anchor: int, maps: list[int]) -> None:
        self._data = data
        self._anchor = anchor
        self._first = anchor - _NPC_FLAGS_BEFORE_IDS + _GLOBAL_FLAGS_IN_OBJECT
        self._maps = maps

    def _spans(self, flag_id: int) -> list[tuple[int, int]]:
        if _GLOBAL_FLAG_FIRST <= flag_id <= _GLOBAL_FLAG_LAST:
            index = flag_id - _GLOBAL_FLAG_FIRST
            spans = [(self._first + index // 8, 0x80 >> (index % 8))]
            if index // 8 < _GLOBAL_FLAG_COPY_BYTES:
                spans.append((spans[0][0] + _EVENT_COPY_DISTANCE, spans[0][1]))
        elif (span := _map_flag_span(self._anchor, self._maps, flag_id)) is not None:
            spans = [span]
            blocks = self._anchor - _MAP_FLAGS_BEFORE_IDS
            block = span[0] - (span[0] - blocks) % _MAP_FLAG_BLOCK_SIZE
            copy = block + _EVENT_COPY_DISTANCE
            if copy + _MAP_FLAG_BLOCK_SIZE <= len(self._data) and (
                self._data[block : block + _MAP_FLAG_BLOCK_SIZE]
                == self._data[copy : copy + _MAP_FLAG_BLOCK_SIZE]
            ):
                spans.append((span[0] + _EVENT_COPY_DISTANCE, span[1]))
        else:
            raise ValueError(f"Flag {flag_id} is not stored in the save")
        if any(not 0 <= o < len(self._data) for o, _ in spans):
            raise ValueError(f"Flag {flag_id} is outside the slot data")
        return spans

    def is_stored(self, flag_id: int) -> bool:
        """Whether the slot holds this flag id."""
        try:
            self._spans(flag_id)
        except ValueError:
            return False
        return True

    def get_flag(self, flag_id: int) -> bool:
        """Raises ValueError for an id the slot does not hold."""
        offset, mask = self._spans(flag_id)[0]
        return bool(self._data[offset] & mask)

    def set_flag(self, flag_id: int, value: bool) -> None:
        """Raises ValueError for an id the slot does not hold."""
        for o, mask in self._spans(flag_id):
            if value:
                self._data[o] |= mask
            else:
                self._data[o] &= ~mask & 0xFF


@dataclass(frozen=True)
class Treasure:
    """An item pickup or chest content placed in a visited map."""

    map_id: int
    instance_id: int
    taken: bool


class WorldObjects:
    """Map object and treasure states of one slot. Reads the per-map blocks and
    writes them together with the live lists."""

    def __init__(self, data: bytearray, anchor: int, maps: Iterable[int]) -> None:
        self._data = data
        self._anchor = anchor
        self._maps = set(maps)
        self._blocks = self._find_blocks()
        # Instance id -> state of its first block entry; built on the first
        # object_state call, dropped on every write
        self._states: dict[int, int] | None = None

    def _u32(self, offset: int) -> int:
        return struct.unpack_from("<I", self._data, offset)[0]

    def _put(self, offset: int, value: int) -> None:
        struct.pack_into("<I", self._data, offset, value)
        self._states = None

    def _find_blocks(self) -> list[tuple[int, int]]:
        """(map id, offset) of each block in the chain after the id array."""
        end = len(self._data) - 3 * _OBJECT_BLOCK_SIZE
        for start in range(self._anchor, end, 4):
            if all(
                self._u32(start + k * _OBJECT_BLOCK_SIZE) in self._maps
                for k in range(3)
            ):
                break
        else:
            return []
        blocks = []
        offset = start
        while (
            offset + _OBJECT_BLOCK_SIZE <= len(self._data)
            and (map_id := self._u32(offset)) in self._maps
        ):
            if self._u32(offset + 4) <= _OBJECT_BLOCK_CAPACITY:
                blocks.append((map_id, offset))
            offset += _OBJECT_BLOCK_SIZE
        return blocks

    @staticmethod
    def _in_map(instance_id: int, map_id: int) -> bool:
        return instance_id // 10_000 == (map_id >> 24) * 100 + (map_id >> 16 & 0xFF)

    @staticmethod
    def _treasure_form(state: int) -> bool | None:
        """True for a taken treasure, False for one still there, None for a
        value that is not a treasure state."""
        mask = state & _TREASURE_ITEMS_MASK
        if not mask:
            return None
        if state == _TREASURE_PLACED | mask | mask << _TREASURE_PRESENT_SHIFT:
            return False
        if state == _TREASURE_TAKEN | _TREASURE_PLACED | mask:
            return True
        return None

    def _block_objects(self) -> Iterator[tuple[int, int, int]]:
        """(state offset, instance id, state) of every object in the blocks."""
        for map_id, offset in self._blocks:
            for k in range(self._u32(offset + 4)):
                entry = offset + 8 + 8 * k
                instance_id = self._u32(entry)
                if self._in_map(instance_id, map_id):
                    yield entry + 4, instance_id, self._u32(entry + 4) & 0xFF

    def _block_treasures(self) -> Iterator[tuple[int, int, int, int]]:
        """(state offset, map id, instance id, state) of every treasure in the
        blocks."""
        for map_id, offset in self._blocks:
            ids = offset + 8 + 8 * _OBJECT_BLOCK_CAPACITY
            states = ids + 4 * _OBJECT_BLOCK_CAPACITY
            for k in range(_OBJECT_BLOCK_CAPACITY):
                instance_id = self._u32(ids + 4 * k)
                state = self._u32(states + 4 * k)
                if self._in_map(instance_id, map_id) and (
                    self._treasure_form(state) is not None
                ):
                    yield states + 4 * k, map_id, instance_id, state

    def _live_objects(self) -> Iterator[tuple[int, int, int]]:
        """(record state offset, instance id, state) of the live object list."""
        offset = self._anchor + _LIVE_OBJECTS_AFTER_IDS
        if offset + 4 > len(self._data):
            return
        count = self._u32(offset)
        offset += 4
        for _ in range(count):
            if offset + 8 > len(self._data):
                return
            map_id, records = self._u32(offset), self._u32(offset + 4)
            offset += 8
            end = offset + records * _LIVE_OBJECT_RECORD_SIZE
            if map_id not in self._maps or end > len(self._data):
                return
            for record in range(offset, end, _LIVE_OBJECT_RECORD_SIZE):
                instance_id = (self._u32(record + 12) & 0x1FFFFFFF) >> 2
                yield record + 4, instance_id, self._u32(record + 4) >> 16 & 0xFF
            offset = end

    def _live_treasures(self) -> Iterator[tuple[int, int, int]]:
        """(state offset, instance id, state) of the live treasure list."""
        ids = self._anchor + _LIVE_TREASURE_IDS_AFTER_IDS
        states = ids + 4 * _LIVE_TREASURE_CAPACITY
        if states + 4 * _LIVE_TREASURE_CAPACITY > len(self._data):
            return
        for k in range(_LIVE_TREASURE_CAPACITY):
            state = self._u32(states + 4 * k)
            if self._treasure_form(state) is not None:
                yield states + 4 * k, self._u32(ids + 4 * k), state

    def treasures(self) -> list[Treasure]:
        """Every treasure of the visited maps, in block order."""
        seen: set[int] = set()
        out = []
        for _offset, map_id, instance_id, state in self._block_treasures():
            if instance_id not in seen:
                seen.add(instance_id)
                out.append(
                    Treasure(map_id, instance_id, bool(self._treasure_form(state)))
                )
        return out

    def respawn(self, instance_ids: Iterable[int]) -> int:
        """Put taken treasures back and close their chests. Returns how many
        treasures came back."""
        wanted = set(instance_ids)
        back: set[int] = set()
        for offset, _map_id, instance_id, state in list(self._block_treasures()):
            if instance_id in wanted and self._treasure_form(state):
                self._put(offset, self._respawned(state))
                back.add(instance_id)
        for offset, instance_id, state in list(self._live_treasures()):
            if instance_id in back and self._treasure_form(state):
                self._put(offset, self._respawned(state))
        for instance_id in back:
            if self.object_state(instance_id) == CHEST_OPEN_STATE:
                self.set_object_state(instance_id, CHEST_CLOSED_STATE)
        return len(back)

    @staticmethod
    def _respawned(state: int) -> int:
        mask = state & _TREASURE_ITEMS_MASK
        return _TREASURE_PLACED | mask | mask << _TREASURE_PRESENT_SHIFT

    def object_state(self, instance_id: int) -> int | None:
        """State of a map object, or None when no visited map holds it."""
        if self._states is None:
            self._states = {}
            for _offset, found, state in self._block_objects():
                self._states.setdefault(found, state)
        return self._states.get(instance_id)

    def set_object_state(self, instance_id: int, state: int) -> bool:
        """Write a map object's state to every copy. Returns False when no
        visited map holds the object."""
        found = False
        for offset, other, _state in list(self._block_objects()):
            if other == instance_id:
                self._put(offset, self._u32(offset) & ~0xFF | state)
                found = True
        if not found:
            return False
        for offset, other, _state in list(self._live_objects()):
            if other == instance_id:
                self._put(offset, self._u32(offset) & ~0xFF0000 | state << 16)
        return True


class BossStatus(Enum):
    """Where a boss stands. The values double as display labels."""

    NOT_DEFEATED = "Not defeated"
    DEFEATED = "Defeated"
    RESPAWNED = "Respawned"
    INVALID = "Invalid"


@dataclass
class BossState:
    fight: BossFight
    name: str
    defeats: int
    # The map's defeated flag, which keeps the boss out of its arena.
    gone_from_arena: bool
    status: BossStatus
    # Why the stored records disagree, set only for BossStatus.INVALID.
    problem: str | None = None


class BossStates:
    """View over the boss records in one slot's large entry.

    A win stores three records, all named by the fight's BossBattleParam row:
    the defeat count (a global event value, in both copies), the "ever
    defeated" global flag (in both copies) and the map's defeated flag, which
    keeps the boss out of its arena. A Bonfire Ascetic clears the map flag and
    leaves the other two, so the boss returns. Records that contradict each
    other are invalid; a kill credited only partly, as can happen in another
    player's world, leaves the defeat count at 0, which blocks the Bonfire
    Ascetic at the boss's bonfire.

    The map record also holds a kill count for the boss and each enemy of its
    fight (boss_arenas). They are 0 while the boss is in its arena, since a
    Bonfire Ascetic resets them, and a win sets them. A count left set with the
    boss in its arena is invalid: a spawn-once enemy stays away while its health
    stays in the fight's health bar, and a boss whose generator starts on a flag
    set during the fight (Burnt Ivory King) never appears.
    """

    def __init__(
        self,
        data: bytearray,
        anchor: int,
        fights: Iterable[BossFight],
        maps: list[int],
        map_records: dict[int, int] | None = None,
    ) -> None:
        self._data = data
        self._anchor = anchor
        self._maps = maps
        self._map_records = map_records or {}
        self._fights = [f for f in fights if self._in_range(f)]

    def _global_flag_spans(self, flag: int) -> list[tuple[int, int]]:
        index = flag - _GLOBAL_FLAG_FIRST
        first = (
            self._anchor - _NPC_FLAGS_BEFORE_IDS + _GLOBAL_FLAGS_IN_OBJECT + index // 8
        )
        mask = 0x80 >> (index % 8)
        return [(first, mask), (first + _EVENT_COPY_DISTANCE, mask)]

    def _value_offsets(self, value_id: int) -> list[int]:
        first = self._anchor - _EVENT_VALUES_BEFORE_IDS + 4 * value_id
        return [first, first + _EVENT_COPY_DISTANCE]

    def _map_flag_span(self, flag: int) -> tuple[int, int] | None:
        return _map_flag_span(self._anchor, self._maps, flag)

    def _in_range(self, fight: BossFight) -> bool:
        if fight.once_killed_flag < _GLOBAL_FLAG_FIRST or fight.defeat_value <= 0:
            return False
        spans = self._global_flag_spans(fight.once_killed_flag)
        offsets = [o for o, _ in spans]
        offsets += [o + 3 for o in self._value_offsets(fight.defeat_value)]
        if (span := self._map_flag_span(fight.killed_flag)) is not None:
            offsets.append(span[0])
        return all(0 <= o < len(self._data) for o in offsets)

    def _arena_generator_rows(self, fight: BossFight) -> tuple[int, list[int]]:
        """Map id and the record rows of the fight's boss and enemies that the
        map's record lists."""
        flag = fight.killed_flag
        map_id = flag // 100_000_000 * 10 << 24 | flag // 1_000_000 % 100 << 16
        generators = ARENA_GENERATORS.get(fight.row_id)
        record = self._map_records.get(map_id)
        if not generators or record is None:
            return map_id, []
        count = struct.unpack_from(
            "<I", self._data, record + _MAP_GENERATOR_COUNT_IN_RECORD
        )[0]
        listed = struct.unpack_from(
            f"<{min(count, _MAP_GENERATOR_CAPACITY)}H",
            self._data,
            record + _MAP_RECORD_HEADER,
        )
        return map_id, [listed.index(g) for g in generators if g in listed]

    def _arena_rows(self, fight: BossFight) -> list[tuple[int, int, int]]:
        """(kill count, enemy record, record state) offsets of the fight's boss
        and enemies that its map's record lists."""
        map_id, rows = self._arena_generator_rows(fight)
        if not rows:
            return []
        record = self._map_records[map_id]
        return [
            (
                record + _MAP_KILL_COUNTS_IN_RECORD + row,
                record + _MAP_ENEMY_IDS_IN_RECORD + 4 * row,
                record + _MAP_ENEMY_STATES_IN_RECORD + 4 * row,
            )
            for row in rows
        ]

    def claim_keys(self, row_ids: Iterable[int]) -> set:
        """Claim keys of every record of the selected bosses: the defeat
        count, both defeated flags and the arena's generator rows."""
        keys: set = set()
        for fight in self._selected(row_ids):
            map_id, rows = self._arena_generator_rows(fight)
            keys.update((fight.once_killed_flag, fight.killed_flag))
            keys.add(event_value_key(fight.defeat_value))
            keys.update(generator_row_key(map_id, row) for row in rows)
        return keys

    def _arena_kills(self, fight: BossFight) -> int:
        """How many of the fight's boss and enemies are marked killed, or keep
        a drop record without a kill count. Such a record left from a
        Seamless Co-op fight keeps those enemies from spawning, and the boss
        bar stops short of 0."""
        return sum(
            1
            for kill, enemy, _state in self._arena_rows(fight)
            if self._data[kill] or any(self._data[enemy : enemy + 4])
        )

    def _clear_arena_kills(self, fight: BossFight) -> bool:
        """Clear the kill counts and drop records of the fight's boss and
        enemies."""
        touched = False
        for kill, enemy, state in self._arena_rows(fight):
            if self._data[kill] or any(self._data[enemy : enemy + 4]):
                self._data[kill] = 0
                self._data[enemy : enemy + 4] = bytes(4)
                self._data[state : state + 4] = bytes(4)
                touched = True
        return touched

    def _read(self, fight: BossFight) -> tuple[list[int], list[bool], bool | None]:
        counts = [
            struct.unpack_from("<I", self._data, o)[0]
            for o in self._value_offsets(fight.defeat_value)
        ]
        flags = [
            bool(self._data[o] & m)
            for o, m in self._global_flag_spans(fight.once_killed_flag)
        ]
        span = self._map_flag_span(fight.killed_flag)
        in_map = None if span is None else bool(self._data[span[0]] & span[1])
        return counts, flags, in_map

    def states(self) -> list[BossState]:
        result = []
        for fight in self._fights:
            name = BOSS_NAMES.get(fight.row_id, f"Boss {fight.row_id}")
            counts, flags, in_map = self._read(fight)
            defeats = max(counts)
            problem = None
            if counts[0] != counts[1]:
                problem = "Defeat count copies differ"
            elif flags[0] != flags[1]:
                problem = "Defeated flag copies differ"
            elif defeats and not flags[0]:
                problem = "Defeat count set, defeated flag clear"
            elif not defeats and flags[0]:
                problem = "Defeated flag set, defeat count 0"
            elif not defeats and in_map:
                problem = "Gone from its arena, defeat count 0"
            elif not in_map and (killed := self._arena_kills(fight)):
                problem = (
                    "1 arena enemy marked killed"
                    if killed == 1
                    else f"{killed} arena enemies marked killed"
                )
            if problem is not None:
                status = BossStatus.INVALID
            elif not defeats:
                status = BossStatus.NOT_DEFEATED
            elif in_map is False:
                status = BossStatus.RESPAWNED
            else:
                status = BossStatus.DEFEATED
            result.append(
                BossState(fight, name, defeats, bool(in_map), status, problem)
            )
        return result

    def _selected(self, row_ids: Iterable[int]) -> list[BossFight]:
        wanted = set(row_ids)
        return [f for f in self._fights if f.row_id in wanted]

    def repair(self, row_ids: Iterable[int]) -> int:
        """Complete the records of the selected bosses with any record of a
        win, the way a full kill writes them: defeat count at least 1 and the
        defeated flag set, in both copies. The map flag is kept, so a boss
        still in its arena stays there. For a boss in its arena, the kill
        counts of the fight's boss and enemies are cleared so they spawn again.
        Return how many bosses changed."""
        changed = 0
        for fight in self._selected(row_ids):
            counts, flags, in_map = self._read(fight)
            touched = not in_map and self._clear_arena_kills(fight)
            if not (any(counts) or any(flags) or in_map):
                changed += touched
                continue
            defeats = max(max(counts), 1)
            for offset, count in zip(
                self._value_offsets(fight.defeat_value), counts, strict=True
            ):
                if count != defeats:
                    struct.pack_into("<I", self._data, offset, defeats)
                    touched = True
            for offset, mask in self._global_flag_spans(fight.once_killed_flag):
                if not self._data[offset] & mask:
                    self._data[offset] |= mask
                    touched = True
            changed += touched
        return changed

    def respawn(self, row_ids: Iterable[int]) -> int:
        """Return the selected bosses to their arenas by clearing the map's
        defeated flag and the kill counts of the fight's boss and enemies, as a
        Bonfire Ascetic does. The defeat count and the defeated flag are
        kept. Return how many bosses changed."""
        changed = 0
        for fight in self._selected(row_ids):
            span = self._map_flag_span(fight.killed_flag)
            if span is None or not self._data[span[0]] & span[1]:
                continue
            self._data[span[0]] &= ~span[1] & 0xFF
            self._clear_arena_kills(fight)
            changed += 1
        return changed

    def kill(self, row_ids: Iterable[int]) -> int:
        """Record a win over the selected bosses still in their arenas, as the
        game does on a kill: defeat count plus one and the defeated flag in
        both copies, the map's defeated flag, which keeps the boss out of its
        arena, and a kill count on the fight's boss and enemies, without which
        the boss model still spawns. Rewards and other effects of the fight
        are not given. Return how many bosses changed."""
        changed = 0
        for fight in self._selected(row_ids):
            span = self._map_flag_span(fight.killed_flag)
            if span is None or self._data[span[0]] & span[1]:
                continue
            counts, _flags, _in_map = self._read(fight)
            defeats = min(max(counts) + 1, BOSS_MAX_DEFEATS)
            for offset in self._value_offsets(fight.defeat_value):
                struct.pack_into("<I", self._data, offset, defeats)
            for offset, mask in self._global_flag_spans(fight.once_killed_flag):
                self._data[offset] |= mask
            self._data[span[0]] |= span[1]
            for kill, _enemy, _state in self._arena_rows(fight):
                self._data[kill] = self._data[kill] or 1
            changed += 1
        return changed

    def set_defeats(self, row_ids: Iterable[int], defeats: int) -> int:
        """Set the defeat count of the selected bosses in both copies and set
        their defeated flag, which every counted defeat has. The map flag is
        kept, so a boss in its arena stays there. Return how many bosses
        changed. Raises ValueError outside 1 to BOSS_MAX_DEFEATS, since a count
        of 0 with the defeated flag set is an invalid state."""
        if not 1 <= defeats <= BOSS_MAX_DEFEATS:
            raise ValueError(f"Defeat count must be 1 to {BOSS_MAX_DEFEATS}")
        changed = 0
        for fight in self._selected(row_ids):
            touched = False
            for offset in self._value_offsets(fight.defeat_value):
                if struct.unpack_from("<I", self._data, offset)[0] != defeats:
                    struct.pack_into("<I", self._data, offset, defeats)
                    touched = True
            for offset, mask in self._global_flag_spans(fight.once_killed_flag):
                if not self._data[offset] & mask:
                    self._data[offset] |= mask
                    touched = True
            changed += touched
        return changed


class SlotState(Enum):
    """What a character slot holds. The values double as display labels."""

    NEVER_CREATED = "never created in-game"
    PRE_CREATION = "pre-character creation"
    CHARACTER = "character"


def _make_padding(data_len: int) -> bytes:
    """Padding so 4 + data_len + len(padding) lands on a 16-byte boundary."""
    pad_len = (16 - ((data_len + 4) % 16)) % 16
    if pad_len == 0:
        return b""
    return bytes([pad_len] * pad_len)


def _decrypt(iv: bytes, ciphertext: bytes) -> bytearray:
    plain = aes_cbc.decrypt(DS2_KEY, iv, ciphertext)
    if len(plain) < 4:
        raise ValueError("Decrypted DS2 entry shorter than its length prefix")
    data_len = struct.unpack_from("<I", plain, 0)[0]
    if data_len > len(plain) - 4:
        raise ValueError(
            f"DS2 entry length prefix {data_len} exceeds available plaintext "
            f"({len(plain) - 4} bytes)"
        )
    return bytearray(plain[4 : 4 + data_len])


def _encrypt(iv: bytes, data: bytearray) -> bytes:
    plain = struct.pack("<I", len(data)) + bytes(data) + _make_padding(len(data))
    return aes_cbc.encrypt(DS2_KEY, iv, plain)


def _md5(data: bytes) -> bytes:
    import hashlib

    return hashlib.md5(data).digest()


def _read_entry_header(raw: bytes, index: int) -> tuple[int, int]:
    pos = _ENTRIES_START + index * _ENTRY_STRIDE
    size = struct.unpack_from("<I", raw, pos + 8)[0]
    data_offset = struct.unpack_from("<I", raw, pos + 16)[0]
    return size, data_offset


@dataclass
class _Entry:
    index: int
    size: int
    offset: int
    iv: bytes = field(repr=False)
    ciphertext: bytes = field(repr=False)
    _plaintext: bytearray | None = field(default=None, repr=False)
    # False when the stored MD5 does not match IV + ciphertext.
    md5_ok: bool = True
    # Plaintext as decrypted, kept for damaged entries only, to tell an
    # untouched damaged entry from one an operation replaced.
    _loaded: bytes | None = field(default=None, repr=False)


class DS2Container:
    """
    BND4 container for a DS2 SOTFS PC save file.
    """

    def __init__(self, raw: bytearray, entries: list[_Entry]) -> None:
        self._raw = raw
        self._entries = entries

    @classmethod
    def from_file(cls, path: str | Path) -> DS2Container:
        raw = bytearray(Path(path).read_bytes())
        if raw[:4] != _BND4_MAGIC:
            raise ValueError("Not a BND4 file")

        entry_count = struct.unpack_from("<I", raw, 0x0C)[0]
        if entry_count < TOTAL_ENTRIES:
            raise ValueError(
                f"Expected at least {TOTAL_ENTRIES} entries, found {entry_count}"
            )
        table_end = _ENTRIES_START + entry_count * _ENTRY_STRIDE
        if table_end > len(raw):
            raise ValueError(
                f"The file is cut off: its entry table ends at {table_end:#x}, "
                f"the file is {len(raw):#x} bytes."
            )

        entries = []
        for i in range(entry_count):
            size, offset = _read_entry_header(raw, i)
            if offset + size > len(raw):
                raise ValueError(
                    f"The file is cut off: entry {i} ends at {offset + size:#x}, "
                    f"the file is {len(raw):#x} bytes."
                )
            if size < _HEADER_SIZE + 16 or (size - _HEADER_SIZE) % 16:
                raise ValueError(
                    f"Entry {i} is damaged: its size {size:#x} is not a "
                    "checksum, IV and whole cipher blocks."
                )
            blob = bytes(raw[offset : offset + size])
            iv = blob[_MD5_SIZE : _MD5_SIZE + _IV_SIZE]
            ciphertext = blob[_HEADER_SIZE:]
            md5_ok = _md5(blob[_MD5_SIZE:]) == blob[:_MD5_SIZE]
            entries.append(_Entry(i, size, offset, iv, ciphertext, md5_ok=md5_ok))

        return cls(raw, entries)

    def damaged_entries(self) -> list[int]:
        """Entries whose stored MD5 does not match their IV and ciphertext."""
        return [e.index for e in self._entries if not e.md5_ok]

    def is_untouched_damaged(self, index: int) -> bool:
        """True for a damaged entry whose data no operation has replaced.

        save_to_file keeps such an entry's original bytes, so a write never
        gives damaged data a valid checksum.
        """
        entry = self._entries[index]
        if entry.md5_ok:
            return False
        return entry._plaintext is None or bytes(entry._plaintext) == entry._loaded

    def get_entry(self, index: int) -> bytearray:
        entry = self._entries[index]
        if entry._plaintext is None:
            try:
                entry._plaintext = _decrypt(entry.iv, entry.ciphertext)
            except ValueError as exc:
                if entry.md5_ok:
                    raise
                raise ValueError(
                    f"Entry {index} is damaged: its checksum does not match "
                    f"and it cannot be decrypted ({exc})."
                ) from None
            if not entry.md5_ok:
                entry._loaded = bytes(entry._plaintext)
        return entry._plaintext

    def set_entry(self, index: int, data: bytearray) -> None:
        self._entries[index]._plaintext = data

    def save_to_file(self, path: str | Path) -> None:
        out = bytearray(self._raw)
        for entry in self._entries:
            if entry._plaintext is None or self.is_untouched_damaged(entry.index):
                continue
            ciphertext = _encrypt(entry.iv, entry._plaintext)
            new_md5 = _md5(entry.iv + ciphertext)
            blob = new_md5 + entry.iv + ciphertext
            if len(blob) != entry.size:
                raise RuntimeError(
                    f"Entry {entry.index}: re-encrypted size {len(blob)} != "
                    f"original {entry.size}. Plaintext length must not change."
                )
            out[entry.offset : entry.offset + entry.size] = blob

        atomic_write(path, out, loaded=True)


# Entry 0 starts with a section [u32 id][u32 version][u32 size] whose data
# begins at +0x20. On PC it is 0x32C bytes; the PS4 version keeps only its
# first bytes (0x14) and drops the rest, which includes the owner SteamID.
# Every later section is the same on both platforms.
_SUMMARY_SECTION_SIZE_OFFSET = 0x08
_SUMMARY_SECTION_DATA = 0x20
_PC_SUMMARY_SECTION_SIZE = 0x32C


class DS2PSContainer:
    """
    PS4 userdata folder of a DS2 SOTFS save: userdata0000-0022, one file per
    PC entry, each the decrypted entry data without its length prefix.

    Entries are served in the PC layout, so DS2Save works on them unchanged:
    entry 0's first section is widened to its PC size with zero bytes on load
    and cut back on save. Only files whose content changed are written.
    """

    is_ps = True

    def __init__(self, files: list[Path], entries: list[bytearray]) -> None:
        self._files = files
        self._written = [bytes(e) for e in entries]
        self._ps_summary_size = struct.unpack_from(
            "<I", entries[OCCUPANCY_ENTRY], _SUMMARY_SECTION_SIZE_OFFSET
        )[0]
        entries[OCCUPANCY_ENTRY] = self._summary_to_pc(entries[OCCUPANCY_ENTRY])
        self._entries = entries

    @classmethod
    def from_file(cls, path: str | Path) -> DS2PSContainer:
        files = ps_userdata.require_folder(path, "dark_souls_2")
        entries = [bytearray(f.read_bytes()) for f in files]
        size = struct.unpack_from(
            "<I", entries[OCCUPANCY_ENTRY], _SUMMARY_SECTION_SIZE_OFFSET
        )[0]
        if size > _PC_SUMMARY_SECTION_SIZE:
            raise ValueError(
                f"{files[OCCUPANCY_ENTRY].name}: unexpected first section size "
                f"{size:#x}."
            )
        return cls(files, entries)

    def _summary_to_pc(self, data: bytes) -> bytearray:
        cut = _SUMMARY_SECTION_DATA + self._ps_summary_size
        out = bytearray(data[:cut])
        out += bytes(_PC_SUMMARY_SECTION_SIZE - self._ps_summary_size)
        out += data[cut:]
        struct.pack_into(
            "<I", out, _SUMMARY_SECTION_SIZE_OFFSET, _PC_SUMMARY_SECTION_SIZE
        )
        return out

    def _summary_to_ps(self, data: bytes) -> bytes:
        out = bytearray(data[: _SUMMARY_SECTION_DATA + self._ps_summary_size])
        out += data[_SUMMARY_SECTION_DATA + _PC_SUMMARY_SECTION_SIZE :]
        struct.pack_into("<I", out, _SUMMARY_SECTION_SIZE_OFFSET, self._ps_summary_size)
        return bytes(out)

    def damaged_entries(self) -> list[int]:
        """PS4 userdata files carry no checksum."""
        return []

    def is_untouched_damaged(self, index: int) -> bool:
        return False

    def get_entry(self, index: int) -> bytearray:
        return self._entries[index]

    def set_entry(self, index: int, data: bytearray) -> None:
        self._entries[index] = data

    def save_to_file(self, path: str | Path) -> None:
        """Write every changed entry to its userdata file."""
        for i, file in enumerate(self._files):
            data = self._entries[i]
            data = self._summary_to_ps(data) if i == OCCUPANCY_ENTRY else bytes(data)
            if data == self._written[i]:
                continue
            if len(data) != len(self._written[i]):
                raise RuntimeError(
                    f"{file.name}: entry size changed. Entry data must not "
                    "change in length."
                )
            atomic_write(file, data)
            self._written[i] = data


@dataclass
class InventoryItem:
    offset: int
    item_id: int
    unk_1: int
    quantity: int
    unk_2: int

    @classmethod
    def from_bytes(cls, data: bytes, offset: int) -> InventoryItem:
        item_id, unk_1, quantity, unk_2 = struct.unpack_from("<IIII", data, offset)
        return cls(offset, item_id, unk_1, quantity, unk_2)

    def to_bytes(self) -> bytes:
        return struct.pack("<IIII", self.item_id, self.unk_1, self.quantity, self.unk_2)

    @property
    def in_box(self) -> bool:
        return bool(self.unk_1 & ITEM_BOX_FLAG)

    @in_box.setter
    def in_box(self, stored: bool) -> None:
        if stored:
            self.unk_1 |= ITEM_BOX_FLAG
        else:
            self.unk_1 &= ~ITEM_BOX_FLAG

    # unk_2 packs two bytes for equipment. The low byte is the upgrade level of
    # weapons and armor. The next byte is the weapon infusion index (see
    # regulation.INFUSION_NAMES). Each setter keeps the other bytes.
    @property
    def upgrade(self) -> int:
        return self.unk_2 & _UPGRADE_MASK

    @upgrade.setter
    def upgrade(self, level: int) -> None:
        self.unk_2 = (self.unk_2 & ~_UPGRADE_MASK) | (int(level) & _UPGRADE_MASK)

    @property
    def infusion(self) -> int:
        return (self.unk_2 >> _INFUSION_SHIFT) & 0xFF

    @infusion.setter
    def infusion(self, index: int) -> None:
        self.unk_2 = (self.unk_2 & ~(0xFF << _INFUSION_SHIFT)) | (
            (int(index) & 0xFF) << _INFUSION_SHIFT
        )


@dataclass
class BulkAddResult:
    """Outcome counts of Character.add_items_bulk."""

    added: int = 0
    updated: int = 0  # existing stacks that were added onto
    at_max: int = 0  # existing stacks already at their limit, left unchanged
    skipped_owned: int = 0  # non-stackable items already owned
    clamped: int = 0  # items whose requested upgrade exceeded their cap
    infusion_fallback: int = 0  # weapons added plain, infusion not allowed
    no_space: int = 0  # entries dropped because no empty slot was left


def parse_inventory(data: bytes, start: int, end: int) -> list[InventoryItem]:
    items = []
    offset = start
    while offset < end:
        items.append(InventoryItem.from_bytes(data, offset))
        offset += INVENTORY_SLOT_SIZE
    return items


def _decode_name(raw: bytes) -> str:
    """Name stored as NUL-terminated UTF-16. Bytes after the terminator are
    ignored, since they can hold leftovers."""
    return raw.decode("utf-16-le", errors="ignore").split("\x00", 1)[0]


def _is_valid_name(name: str) -> bool:
    """Whether a decoded name is a real one rather than uninitialized data.

    The game allows punctuation and non-Latin letters in names, so any
    printable text counts. Never-created slots hold a default profile whose
    name starts with a control character, which fails this check.
    """
    return bool(name.strip()) and name.isprintable() and "\ufffd" not in name


class Character:
    """View over one decrypted profile slot entry (entries 1-10)."""

    def __init__(
        self,
        data: bytearray,
        regulation_source: Callable[[], Regulation] | None = None,
    ) -> None:
        self._data = data
        self._regulation_source = regulation_source

    @property
    def appearance_block(self) -> bytes:
        return bytes(
            self._data[APPEARANCE_OFFSET : APPEARANCE_OFFSET + APPEARANCE_SIZE]
        )

    @appearance_block.setter
    def appearance_block(self, value: bytes) -> None:
        if len(value) != APPEARANCE_SIZE:
            raise ValueError(f"Appearance block must be {APPEARANCE_SIZE} bytes")
        self._data[APPEARANCE_OFFSET : APPEARANCE_OFFSET + APPEARANCE_SIZE] = value

    @property
    def name(self) -> str:
        return _decode_name(bytes(self._data[NAME_OFFSET : NAME_OFFSET + NAME_SIZE]))

    @name.setter
    def name(self, value: str) -> None:
        """Raises ValueError for a name longer than NAME_MAX_CHARS_SEAMLESS
        UTF-16 code units, which would leave no terminator."""
        encoded = value.encode("utf-16-le")
        if len(encoded) > NAME_SIZE - 2:
            raise ValueError(
                f"Name is {len(encoded) // 2} UTF-16 code units, the field holds "
                f"{NAME_MAX_CHARS_SEAMLESS}."
            )
        self._data[NAME_OFFSET : NAME_OFFSET + NAME_SIZE] = encoded.ljust(
            NAME_SIZE, b"\x00"
        )

    @property
    def souls(self) -> int:
        return struct.unpack_from("<I", self._data, SOULS_OFFSET)[0]

    @souls.setter
    def souls(self, value: int) -> None:
        """Raises ValueError outside 0..SOULS_MAX."""
        value = int(value)
        if not 0 <= value <= SOULS_MAX:
            raise ValueError(f"Souls must be 0-{SOULS_MAX:,}, got {value:,}.")
        struct.pack_into("<I", self._data, SOULS_OFFSET, value)

    @property
    def soul_memory(self) -> int:
        return struct.unpack_from("<I", self._data, SOUL_MEMORY_OFFSET)[0]

    @property
    def soul_memory_cycle(self) -> int:
        return struct.unpack_from("<I", self._data, SOUL_MEMORY_CYCLE_OFFSET)[0]

    @property
    def starting_class(self) -> int:
        return struct.unpack_from("<I", self._data, STARTING_CLASS_OFFSET)[0]

    @starting_class.setter
    def starting_class(self, value: int) -> None:
        if value not in STARTING_CLASSES:
            raise ValueError(f"unknown starting class {value}")
        struct.pack_into("<I", self._data, STARTING_CLASS_OFFSET, value)

    @property
    def starting_class_name(self) -> str | None:
        return STARTING_CLASSES.get(self.starting_class)

    def class_base(self, class_id: int | None = None) -> ClassBase | None:
        """Starting level and attributes of a class, the character's own by
        default. None when the class or the regulation is unknown."""
        if class_id is None:
            class_id = self.starting_class
        if class_id not in STARTING_CLASSES:
            return None
        regulation = self._regulation()
        if regulation is None:
            return None
        return regulation.class_base((class_id + 1) * 10)

    def stats_below_class(
        self, stats: dict[str, int], class_id: int | None = None
    ) -> list[str]:
        """Attributes in stats lower than a class (the character's own by
        default) starts with, which no unedited character can have. Empty when
        the class is unknown."""
        base = self.class_base(class_id)
        if base is None:
            return []
        return [name for name, value in stats.items() if value < base.stats[name]]

    def expected_level(self, stats: dict[str, int]) -> int | None:
        """Level the attributes add up to from the class's start, or None when
        the class is unknown."""
        base = self.class_base()
        if base is None:
            return None
        return base.level + sum(stats[name] - base.stats[name] for name in base.stats)

    def required_soul_memory(self) -> int | None:
        """Least soul memory an unedited character with this level and souls
        held can have: the cost of every level-up since the class's start plus
        the souls held. None when the class or level costs are unknown."""
        base = self.class_base()
        regulation = self._regulation()
        if base is None or regulation is None:
            return None
        spent = regulation.level_up_souls(base.level, self.get_stat("level"))
        if spent is None:
            return None
        return spent + self.souls

    def sync_soul_memory(self) -> int:
        """Raise soul memory to required_soul_memory, adding the same amount
        to the cycle count as gaining those souls in game would. Never lowers
        either. Returns the amount added, 0 when unchanged or unknown."""
        required = self.required_soul_memory()
        if required is None or required <= self.soul_memory:
            return 0
        added = min(required, 0xFFFFFFFF) - self.soul_memory
        cycle = min(self.soul_memory_cycle + added, 0xFFFFFFFF)
        struct.pack_into("<I", self._data, SOUL_MEMORY_OFFSET, self.soul_memory + added)
        struct.pack_into("<I", self._data, SOUL_MEMORY_CYCLE_OFFSET, cycle)
        return added

    def missing_cycle_soul_memory(self) -> int:
        """Souls the cycle count lacks on a first playthrough, where it
        should equal the total. Older Seamless Co-op versions only added to
        the total, so the cycle count gates content (Shrine of Winter) as if
        those souls were never gained. 0 on NG+, where the cycle's share of
        the total is unknown."""
        if self.new_game_plus != 0:
            return 0
        return max(0, self.soul_memory - self.soul_memory_cycle)

    def fix_cycle_soul_memory(self) -> int:
        """Raise the cycle count to the total on a first playthrough.
        Returns the amount added."""
        missing = self.missing_cycle_soul_memory()
        if missing:
            struct.pack_into(
                "<I", self._data, SOUL_MEMORY_CYCLE_OFFSET, self.soul_memory
            )
        return missing

    @property
    def hp(self) -> int:
        return struct.unpack_from("<I", self._data, HP_OFFSET)[0]

    @hp.setter
    def hp(self, value: int) -> None:
        struct.pack_into(
            "<I", self._data, HP_OFFSET, max(0, min(int(value), 0xFFFFFFFF))
        )

    def set_attributes(self, values: dict[str, int]) -> None:
        """Write attributes and scale the stored current HP by the change in
        base max HP. The game derives max HP from the attributes on load but
        keeps the stored current HP, so scaling keeps the bar's filled share.
        Current HP is kept when the regulation lacks an attribute level or the
        stored value is 0 or negative as s32."""
        regulation = self._regulation()
        old_base = new_base = None
        if regulation is not None:
            old_base = regulation.base_max_hp(
                {name: self.get_stat(name) for name in LEVEL_STAT_KEYS}
            )
        for name, value in values.items():
            self.set_stat(name, value)
        if regulation is not None:
            new_base = regulation.base_max_hp(
                {name: self.get_stat(name) for name in LEVEL_STAT_KEYS}
            )
        hp = self.hp
        if old_base and new_base and new_base != old_base and 0 < hp < 0x80000000:
            self.hp = hp * new_base // old_base

    @property
    def location(self) -> tuple[int, float, float, float, float]:
        """(map id, x, y, z, angle) the game loads the character at."""
        return struct.unpack_from("<I4f", self._data, POSITION_OFFSET)

    def set_position(
        self, x: float, y: float, z: float, angle: float, map_id: int | None = None
    ) -> None:
        """Place the character in both position copies, in map_id or, when it
        is None, in its current map."""
        if map_id is not None:
            struct.pack_into("<I", self._data, POSITION_OFFSET, map_id)
            struct.pack_into("<I", self._data, _BODY_MAP_OFFSET, map_id)
        struct.pack_into("<4f", self._data, POSITION_OFFSET + 4, x, y, z, angle)
        struct.pack_into("<3f", self._data, _BODY_POSITION_OFFSET, x, y, z)
        struct.pack_into(
            "<3f",
            self._data,
            _BODY_FACING_OFFSET,
            math.sin(angle),
            0.0,
            math.cos(angle),
        )

    @property
    def torch_seconds(self) -> float:
        return struct.unpack_from("<f", self._data, TORCH_TIME_OFFSET)[0]

    @torch_seconds.setter
    def torch_seconds(self, value: float) -> None:
        struct.pack_into("<f", self._data, TORCH_TIME_OFFSET, max(0.0, float(value)))

    @property
    def new_game_plus(self) -> int:
        stored = struct.unpack_from("<H", self._data, NG_OFFSET)[0]
        return max(0, stored - 1)

    @new_game_plus.setter
    def new_game_plus(self, value: int) -> None:
        stored = int(value) + 1
        struct.pack_into("<H", self._data, NG_OFFSET, max(1, min(stored, 0xFFFF)))

    def get_stat(self, stat_name: str) -> int:
        off = STAT_OFFSETS[stat_name]
        return struct.unpack_from("<H", self._data, off)[0]

    def set_stat(self, stat_name: str, value: int) -> None:
        """Raises ValueError for a value the u16 field cannot hold."""
        value = int(value)
        if not 0 <= value <= _STAT_FIELD_MAX:
            raise ValueError(f"{stat_name} must be 0-{_STAT_FIELD_MAX}, got {value}.")
        struct.pack_into("<H", self._data, STAT_OFFSETS[stat_name], value)

    def inventory(self) -> list[InventoryItem]:
        return parse_inventory(self._data, INVENTORY_START, INVENTORY_END)

    def key_items(self) -> list[InventoryItem]:
        return parse_inventory(self._data, KEY_ITEMS_START, KEY_ITEMS_END)

    def equipped_item_ids(self) -> set[int]:
        """Inventory item ids the character has equipped (weapons, armor,
        ammo, rings, belt items and attuned spells). Empty when the
        equipment block does not start with its known header, so an unknown
        layout never blocks edits it cannot judge. The block names items by id only, so every carried
        copy of an equipped id counts as possibly equipped."""
        if (
            struct.unpack_from("<I", self._data, EQUIPMENT_OFFSET)[0]
            != EQUIPMENT_HEADER
        ):
            return set()
        ids: set[int] = set()
        for (rel, count), id_offset in (
            (_EQUIP_WEAPONS, 0),
            (_EQUIP_ARMOR, _ARMOR_ID_OFFSET),
            (_EQUIP_AMMO, 0),
            (_EQUIP_RINGS, 0),
            (_EQUIP_BELT, 0),
            (_EQUIP_SPELLS, 0),
        ):
            for k in range(count):
                value = struct.unpack_from(
                    "<I", self._data, EQUIPMENT_OFFSET + rel + 4 * k
                )[0]
                if value not in (_EMPTY_EQUIP, 0, _UNARMED_ID):
                    ids.add(value + id_offset)
        return ids

    def has_equipment_block(self) -> bool:
        return (
            struct.unpack_from("<I", self._data, EQUIPMENT_OFFSET)[0]
            == EQUIPMENT_HEADER
        )

    def attunement_slots(self, equipped_ids: set[int] | None = None) -> int | None:
        """Attunement slots from the attunement stat and the equipped items
        that add some, or the given equipped item ids instead. None when the
        regulation cannot be read."""
        regulation = self._regulation()
        if regulation is None:
            return None
        slots = regulation.attunement_slots(self.get_stat("attunement"))
        if slots is None:
            return None
        if equipped_ids is None:
            equipped_ids = self.equipped_item_ids()
        return slots + sum(
            _ATTUNEMENT_SLOT_ITEMS.get(item_id, 0) for item_id in equipped_ids
        )

    def spell_slots(self, item_id: int) -> int | None:
        """Attunement slots a spell takes, or None when unknown."""
        regulation = self._regulation()
        return regulation.spell_slots(item_id) if regulation else None

    def attuned_spells(self) -> list[InventoryItem]:
        """Carried spell entries in attunement order. Raises ValueError for an
        unknown equipment block layout."""
        if not self.has_equipment_block():
            raise ValueError("equipment block not found")
        inventory = {item.offset: item for item in self.inventory()}
        spells = []
        for k in range(_EQUIP_SPELLS[1]):
            position = struct.unpack_from(
                "<H", self._data, EQUIPMENT_INDEX_OFFSET + 2 * (_INDEX_SPELLS + k)
            )[0]
            if position == _EMPTY_INDEX:
                continue
            item = inventory.get(INVENTORY_START + position * INVENTORY_SLOT_SIZE)
            if item is not None:
                spells.append(item)
        return spells

    def equipped_entries(self) -> dict[str, list[InventoryItem | None]]:
        """Carried entry of every weapon, armor, ring, ammo and belt slot by group,
        in equip()'s order; None for an empty slot or a position that holds
        no entry. Raises ValueError for an unknown equipment block layout."""
        if not self.has_equipment_block():
            raise ValueError("equipment block not found")
        inventory = {item.offset: item for item in self.inventory()}

        def entry(index: int) -> InventoryItem | None:
            position = struct.unpack_from(
                "<H", self._data, EQUIPMENT_INDEX_OFFSET + 2 * index
            )[0]
            if position == _EMPTY_INDEX:
                return None
            return inventory.get(INVENTORY_START + position * INVENTORY_SLOT_SIZE)

        return {
            # Id block L1, R1, ... and index R1, L1, ...: swap within each set.
            "weapons": [
                entry(_INDEX_WEAPONS + (k ^ 1)) for k in range(_EQUIP_WEAPONS[1])
            ],
            "armor": [entry(_INDEX_ARMOR + k) for k in range(_EQUIP_ARMOR[1])],
            "rings": [entry(_INDEX_RINGS + k) for k in range(_EQUIP_RINGS[1])],
            "ammo": [entry(_INDEX_AMMO + k) for k in range(_EQUIP_AMMO[1])],
            "belt": [entry(_INDEX_BELT + k) for k in range(_EQUIP_BELT[1])],
        }

    def equipped_ammo_ids(self) -> list[int | None]:
        """Item ids in the 4 ammo slots of the id block, None when empty."""
        ids = struct.unpack_from(
            f"<{_EQUIP_AMMO[1]}I", self._data, EQUIPMENT_OFFSET + _EQUIP_AMMO[0]
        )
        return [None if v in (_EMPTY_EQUIP, 0) else v for v in ids]

    @staticmethod
    def is_bolt(item_id: int) -> bool:
        return item_id >= _FIRST_BOLT_ID

    def attune(self, spells: list[InventoryItem]) -> None:
        """Replace the attuned spells with the given carried entries, in
        order, packed from the first slot as the game keeps them. Raises
        ValueError for more spells than slots, an entry that is not a known
        spell, one listed twice, or a total slot cost above attunement_slots
        when that is known."""
        if len(spells) > _EQUIP_SPELLS[1]:
            raise ValueError(f"At most {_EQUIP_SPELLS[1]} spells can be attuned")
        if len({item.offset for item in spells}) != len(spells):
            raise ValueError("A spell entry is listed twice")
        cost = 0
        for item in spells:
            slots = self.spell_slots(item.item_id)
            if not slots:
                raise ValueError(f"Item {item.item_id} is not a known spell")
            cost += slots
        available = self.attunement_slots()
        if available is not None and cost > available:
            raise ValueError(
                f"The spells take {cost} attunement slots, the character has "
                f"{available}"
            )
        slots: list[InventoryItem | object | None] = list(spells)
        for k in range(len(spells), _EQUIP_SPELLS[1]):
            # Empty slots hold 0 or 0xFFFFFFFF; one already empty keeps its
            # value.
            spell_id = struct.unpack_from(
                "<I", self._data, EQUIPMENT_OFFSET + _EQUIP_SPELLS[0] + 4 * k
            )[0]
            position = struct.unpack_from(
                "<H", self._data, EQUIPMENT_INDEX_OFFSET + 2 * (_INDEX_SPELLS + k)
            )[0]
            empty = position == _EMPTY_INDEX and spell_id in (0, _EMPTY_EQUIP)
            slots.append(KEEP_SLOT if empty else None)
        self.equip(spells=slots)

    def equip(
        self,
        weapons: list[InventoryItem | object | None] = (),
        armor: list[InventoryItem | object | None] = (),
        rings: list[InventoryItem | object | None] = (),
        belt: list[InventoryItem | object | None] = (),
        spells: list[InventoryItem | object | None] = (),
        ammo: list[InventoryItem | object | None] = (),
    ) -> None:
        """Equip carried inventory entries; None empties a slot and KEEP_SLOT
        leaves it as it is, as do slots past the end of a list. weapons is
        in the id block's order (L1, R1, L2, R2, L3, R3), armor is head,
        chest, hands, legs, ammo is arrows 1, arrows 2, bolts 1, bolts 2.
        spells is the attunement list, which the game keeps packed from the
        first slot. Raises ValueError for an unknown block layout or an
        entry that is not carried."""
        if not self.has_equipment_block():
            raise ValueError("equipment block not found")
        for entry in (*weapons, *armor, *rings, *belt, *spells, *ammo):
            if isinstance(entry, InventoryItem) and (
                entry.in_box or not INVENTORY_START <= entry.offset < INVENTORY_END
            ):
                raise ValueError(f"item {entry.item_id} is not carried")

        def write(block_rel, index, k, entry, item_id_for_empty, id_offset=0):
            if entry is KEEP_SLOT:
                return
            struct.pack_into(
                "<I",
                self._data,
                EQUIPMENT_OFFSET + block_rel + 4 * k,
                item_id_for_empty if entry is None else entry.item_id - id_offset,
            )
            position = (
                _EMPTY_INDEX
                if entry is None
                else (entry.offset - INVENTORY_START) // INVENTORY_SLOT_SIZE
            )
            struct.pack_into(
                "<H", self._data, EQUIPMENT_INDEX_OFFSET + 2 * index, position
            )

        for k, entry in enumerate(weapons[: _EQUIP_WEAPONS[1]]):
            # Block L1, R1, ... and index R1, L1, ...: swap within each set.
            write(_EQUIP_WEAPONS[0], _INDEX_WEAPONS + (k ^ 1), k, entry, _UNARMED_ID)
        for k, entry in enumerate(armor[: _EQUIP_ARMOR[1]]):
            write(
                _EQUIP_ARMOR[0],
                _INDEX_ARMOR + k,
                k,
                entry,
                _BARE_ARMOR_IDS[k],
                _ARMOR_ID_OFFSET,
            )
        for k, entry in enumerate(rings[: _EQUIP_RINGS[1]]):
            write(_EQUIP_RINGS[0], _INDEX_RINGS + k, k, entry, _EMPTY_EQUIP)
        for k, entry in enumerate(belt[: _EQUIP_BELT[1]]):
            write(_EQUIP_BELT[0], _INDEX_BELT + k, k, entry, _EMPTY_EQUIP)
        for k, entry in enumerate(ammo[: _EQUIP_AMMO[1]]):
            write(_EQUIP_AMMO[0], _INDEX_AMMO + k, k, entry, _EMPTY_EQUIP)
            if entry is not KEEP_SLOT:
                struct.pack_into(
                    "<H",
                    self._data,
                    _AMMO_QUANTITY_OFFSET + 2 * k,
                    0 if entry is None else min(entry.quantity, 0xFFFF),
                )
        for k, entry in enumerate(spells[: _EQUIP_SPELLS[1]]):
            write(_EQUIP_SPELLS[0], _INDEX_SPELLS + k, k, entry, _EMPTY_EQUIP)
        first_spell = struct.unpack_from(
            "<I", self._data, EQUIPMENT_OFFSET + _EQUIP_SPELLS[0]
        )[0]
        if (
            first_spell not in (_EMPTY_EQUIP, 0)
            and self._data[_SELECTED_SPELL_OFFSET] == _NO_SELECTED_SPELL
        ):
            self._data[_SELECTED_SPELL_OFFSET] = 0

    def equipment_block(self) -> bytes:
        return bytes(
            self._data[EQUIPMENT_OFFSET : EQUIPMENT_OFFSET + _EQUIPMENT_BLOCK_SIZE]
        )

    def write_inventory_slot(self, item: InventoryItem) -> None:
        self._data[item.offset : item.offset + INVENTORY_SLOT_SIZE] = item.to_bytes()

    def raw(self) -> bytearray:
        return self._data

    STACKABLE_CATEGORIES = {"goods", "bolts", "spells", "upgrade"}

    # Fallback durability (float bit pattern) for new weapons, armor and rings
    # when the regulation does not know the item and no owned item can be used
    # as a reference. Low enough that they never exceed an item's max.
    _DEFAULT_DURABILITY = {
        "weapons": 0x41F00000,  # 30.0
        "armors": 0x420C0000,  # 35.0
        "rings": 0x428C0000,  # 70.0
    }

    def _regulation(self) -> Regulation | None:
        """The save's regulation, or None when absent or unreadable."""
        if self._regulation_source is None:
            return None
        try:
            return self._regulation_source()
        except ValueError:
            return None

    def max_stack(self, item_id: int) -> int:
        """Largest stack of an item. Falls back to 99 when the regulation does
        not know the item."""
        if item_id in _SEAMLESS_IDS:
            return SEAMLESS_MAX_STACK
        regulation = self._regulation()
        held = regulation.max_held(item_id) if regulation else None
        return held if held else _DEFAULT_MAX_STACK

    def max_upgrade(self, item_id: int, category: str) -> int:
        """Highest upgrade level, or 0 when unknown or the regulation cannot
        be read."""
        regulation = self._regulation()
        return regulation.max_upgrade(item_id, category) if regulation else 0

    def allowed_infusions(self, item_id: int) -> tuple[int, ...]:
        """Infusion indices a weapon can take. Only 0 (plain) when the item
        cannot be infused or the regulation cannot be read."""
        regulation = self._regulation()
        return regulation.allowed_infusions(item_id) if regulation else (0,)

    def _effective_infusion(self, item_id: int, infusion: int) -> int:
        """The requested infusion when the weapon allows it, else 0."""
        return infusion if infusion in self.allowed_infusions(item_id) else 0

    def _region(self, category: str) -> tuple[int, int]:
        if category in KEY_LIST_CATEGORIES:
            return KEY_ITEMS_START, KEY_ITEMS_END
        return INVENTORY_START, INVENTORY_END

    def _find_empty_slot(self, start: int, end: int) -> InventoryItem | None:
        for item in parse_inventory(self._data, start, end):
            if item.item_id == 0:
                return item
        return None

    def _slot_after_last_used(self) -> InventoryItem | None:
        """The empty slot right after the last used entry of the main list, or
        None when the last slot is used."""
        last = None
        for item in parse_inventory(self._data, INVENTORY_START, INVENTORY_END):
            if item.item_id:
                last = item.offset
        offset = INVENTORY_START if last is None else last + INVENTORY_SLOT_SIZE
        if offset >= INVENTORY_END:
            return None
        return InventoryItem.from_bytes(self._data, offset)

    def free_slots(self, category: str) -> int:
        """Number of empty slots in the list a category is stored in."""
        start, end = self._region(category)
        return sum(
            1
            for offset in range(start, end, INVENTORY_SLOT_SIZE)
            if struct.unpack_from("<I", self._data, offset)[0] == 0
        )

    def _find_item(
        self, item_id: int, start: int, end: int, in_box: bool | None = None
    ) -> InventoryItem | None:
        """First entry of an item, limited to box or carried entries when
        in_box is given."""
        for item in parse_inventory(self._data, start, end):
            if item.item_id == item_id and in_box in (None, item.in_box):
                return item
        return None

    def owns(self, item_id: int, include_box: bool = False) -> bool:
        """Whether the character carries the item. Copies in the item box
        count only with include_box."""
        return (
            self._find_item(
                item_id,
                INVENTORY_START,
                INVENTORY_END,
                in_box=None if include_box else False,
            )
            or self._find_item(item_id, KEY_ITEMS_START, KEY_ITEMS_END)
        ) is not None

    def add_item(
        self,
        item_id: int,
        category: str,
        quantity: int = 1,
        stack: bool = True,
        upgrade: int = 0,
        infusion: int = 0,
        in_box: bool = False,
    ) -> bool:
        """Add an item to inventory, or to the item box with in_box (the key
        item list for the categories in KEY_LIST_CATEGORIES, which ignore
        in_box).

        For stackable categories, adds to an existing stack in the same
        location unless stack=False forces a new slot. Returns False if there
        is no empty slot available or the item is in a unique category and
        already owned. The resulting quantity is capped at the item's stack
        limit, the same in the item box as carried, and
        upgrade at its maximum level. A weapon infusion the weapon does not
        allow is written as 0. Adds one entry, see add_copies for several.

        Spells are the exception: quantity and stack are ignored, a new entry
        is always written with a full set of uses, and an existing copy of
        the same spell never blocks or absorbs it, matching how a spell is
        actually learned in game and how owning several copies works.
        """
        # A unique item stored in the item box still counts, or adding one
        # would make a second copy.
        if category in UNIQUE_CATEGORIES and self.owns(item_id, include_box=True):
            return False
        start, end = self._region(category)
        box = in_box and category not in KEY_LIST_CATEGORIES

        if category == "spells":
            # A spell is always learned with a full set of uses, and owning a
            # second copy of the same spell is normal, each with its own use
            # count, so this never merges into an existing entry.
            empty = self._find_empty_slot(start, end)
            if empty is None:
                return False
            new_item = InventoryItem(
                empty.offset, item_id, 0, self.max_stack(item_id), 0
            )
            new_item.in_box = box
            self.write_inventory_slot(new_item)
            return True

        stackable = category in self.STACKABLE_CATEGORIES

        if stackable and stack:
            existing = self._find_item(item_id, start, end, in_box=box)
            if existing is not None:
                existing.quantity = min(
                    existing.quantity + int(quantity), self.max_stack(item_id)
                )
                self.write_inventory_slot(existing)
                return True

        empty = self._find_empty_slot(start, end)
        if empty is None:
            return False

        if stackable:
            new_item = InventoryItem(
                empty.offset, item_id, 0, min(int(quantity), self.max_stack(item_id)), 0
            )
        elif category in self._DEFAULT_DURABILITY:
            # unk_1 and unk_2 are 0 in game-written entries.
            level = 0
            if category in UPGRADABLE_CATEGORIES:
                level = min(int(upgrade), self.max_upgrade(item_id, category))
            new_item = InventoryItem(
                empty.offset,
                item_id,
                0,
                self._durability_for(item_id, category),
                level,
            )
            if category == "weapons":
                new_item.infusion = self._effective_infusion(item_id, int(infusion))
        else:
            new_item = InventoryItem(empty.offset, item_id, 0, 1, 0)

        new_item.in_box = box
        self.write_inventory_slot(new_item)
        return True

    def _durability_lookup(self, category: str) -> Callable[[int], int]:
        """Return a function mapping an item id to the durability bit pattern
        for a new copy of it.

        Uses the maximum durability from the regulation. Items the regulation
        does not know use the highest durability of an owned copy of the same
        item (an unused copy holds its max), then the lowest durability among
        owned items of the category so the value never exceeds the item's max,
        then _DEFAULT_DURABILITY. The inventory is scanned once, so the result
        reflects the state at call time.
        """
        from er_save_manager.games.DS2.item_database import build_item_db

        def as_float(bits: int) -> float:
            return struct.unpack("<f", struct.pack("<I", bits))[0]

        db = build_item_db()
        best_by_item: dict[int, int] = {}
        same_category: list[int] = []
        for item in parse_inventory(self._data, INVENTORY_START, INVENTORY_END):
            if item.item_id == 0:
                continue
            info = db.get(item.item_id)
            if not info or info[1] != category:
                continue
            same_category.append(item.quantity)
            best = best_by_item.get(item.item_id)
            if best is None or as_float(item.quantity) > as_float(best):
                best_by_item[item.item_id] = item.quantity

        fallback = (
            min(same_category, key=as_float)
            if same_category
            else self._DEFAULT_DURABILITY[category]
        )
        regulation = self._regulation()

        def lookup(item_id: int) -> int:
            maximum = regulation.durability(item_id) if regulation else None
            if maximum is not None:
                return struct.unpack("<I", struct.pack("<f", maximum))[0]
            return best_by_item.get(item_id, fallback)

        return lookup

    def _durability_for(self, item_id: int, category: str) -> int:
        return self._durability_lookup(category)(item_id)

    def _write_entries(
        self,
        item_id: int,
        count: int,
        level: int,
        infusion: int,
        empty: Iterator[InventoryItem],
        durability: Callable[[int], int],
        in_box: bool = False,
    ) -> list[InventoryItem]:
        """Write up to count equipment entries into the empty slots and return
        the entries written, fewer than count when the slots run out."""
        written: list[InventoryItem] = []
        for _ in range(count):
            slot = next(empty, None)
            if slot is None:
                break
            entry = InventoryItem(slot.offset, item_id, 0, durability(item_id), level)
            entry.infusion = infusion
            entry.in_box = in_box
            self.write_inventory_slot(entry)
            written.append(entry)
        return written

    def add_copies(
        self,
        item_id: int,
        category: str,
        count: int,
        upgrade: int = 0,
        infusion: int = 0,
        in_box: bool = False,
    ) -> int:
        """Add count separate entries of one weapon, armor piece or ring, to
        the item box with in_box, with a single inventory scan. Upgrade is clamped to the item's maximum and a
        weapon infusion it does not allow is written as 0. Returns how many
        entries were written, fewer than count when the inventory is full."""
        if category not in self._DEFAULT_DURABILITY:
            raise ValueError(f"{category} has no equipment entries")
        start, end = self._region(category)
        empty = iter(
            [s for s in parse_inventory(self._data, start, end) if s.item_id == 0]
        )
        level = 0
        if category in UPGRADABLE_CATEGORIES:
            level = min(int(upgrade), self.max_upgrade(item_id, category))
        effective = (
            self._effective_infusion(item_id, int(infusion))
            if category == "weapons"
            else 0
        )
        return len(
            self._write_entries(
                item_id,
                max(0, int(count)),
                level,
                effective,
                empty,
                self._durability_lookup(category),
                in_box,
            )
        )

    def add_items_bulk(
        self,
        item_ids: Iterable[int],
        category: str,
        quantity: int = 1,
        upgrade: int = 0,
        infusion: int = 0,
        in_box: bool = False,
    ) -> BulkAddResult:
        """Add many items of one category with a single inventory scan, to the
        item box with in_box (ignored for the key item list).

        Stackable items already in that location get quantity added to their
        stack, matching add_item, capped per item at its stack limit. Owned
        and copy counts only look at that location, except for unique
        categories, where a copy anywhere counts. For
        weapons, quantity is the number of copies wanted of each exact variant
        (same item, upgrade and infusion) and only the missing copies are
        added. Other items already owned are skipped. Upgrade is clamped per
        item to its maximum level. A weapon that does not allow the infusion is
        added plain.

        Spells ignore quantity entirely: one new, fully-charged entry is
        added per id, regardless of copies already owned, matching add_item.
        """
        result = BulkAddResult()
        start, end = self._region(category)
        slots = parse_inventory(self._data, start, end)

        owned: dict[int, InventoryItem] = {}
        variants: Counter[tuple[int, int, int]] = Counter()
        unique = category in UNIQUE_CATEGORIES
        box = in_box and category not in KEY_LIST_CATEGORIES
        for slot in slots:
            if slot.item_id and (unique or slot.in_box == box):
                owned.setdefault(slot.item_id, slot)
                variants[(slot.item_id, slot.upgrade, slot.infusion)] += 1
        empty = iter([slot for slot in slots if slot.item_id == 0])

        is_spell = category == "spells"
        stackable = category in self.STACKABLE_CATEGORIES and not is_spell
        upgradable = category in UPGRADABLE_CATEGORIES
        multi_copy = category in MULTI_COPY_CATEGORIES
        durability = (
            self._durability_lookup(category)
            if category in self._DEFAULT_DURABILITY
            else None
        )

        for item_id in item_ids:
            if is_spell:
                # Same reasoning as add_item: always a new, fully-charged
                # entry, never merged into one already owned.
                slot = next(empty, None)
                if slot is None:
                    result.no_space += 1
                    continue
                new_item = InventoryItem(
                    slot.offset, item_id, 0, self.max_stack(item_id), 0
                )
                new_item.in_box = box
                self.write_inventory_slot(new_item)
                result.added += 1
                continue

            existing = owned.get(item_id)
            if existing is not None and stackable:
                limit = self.max_stack(item_id)
                if existing.quantity >= limit:
                    result.at_max += 1
                    continue
                existing.quantity = min(existing.quantity + int(quantity), limit)
                self.write_inventory_slot(existing)
                result.updated += 1
                continue
            if existing is not None and not multi_copy:
                result.skipped_owned += 1
                continue

            level = 0
            if upgradable:
                level = min(int(upgrade), self.max_upgrade(item_id, category))
            effective = (
                self._effective_infusion(item_id, int(infusion)) if multi_copy else 0
            )

            wanted = 1
            if multi_copy:
                wanted = max(0, int(quantity)) - variants[(item_id, level, effective)]
                if wanted <= 0:
                    result.skipped_owned += 1
                    continue

            if stackable:
                slot = next(empty, None)
                if slot is None:
                    result.no_space += 1
                    continue
                new_item = InventoryItem(
                    slot.offset,
                    item_id,
                    0,
                    min(int(quantity), self.max_stack(item_id)),
                    0,
                )
                new_item.in_box = box
                self.write_inventory_slot(new_item)
                owned[item_id] = new_item
                result.added += 1
                continue

            if durability is None:
                slot = next(empty, None)
                if slot is None:
                    result.no_space += 1
                    continue
                new_item = InventoryItem(slot.offset, item_id, 0, 1, 0)
                new_item.in_box = box
                self.write_inventory_slot(new_item)
                owned[item_id] = new_item
                result.added += 1
                continue

            written = self._write_entries(
                item_id, wanted, level, effective, empty, durability, box
            )
            result.added += len(written)
            result.no_space += wanted - len(written)
            if written:
                variants[(item_id, level, effective)] += len(written)
                owned.setdefault(item_id, written[0])
                if upgradable and level < int(upgrade):
                    result.clamped += 1
                if multi_copy and effective != int(infusion):
                    result.infusion_fallback += 1
        return result

    def delete_entry(self, item: InventoryItem) -> bool:
        """Zero the exact inventory slot of an entry, as opposed to delete_item
        which removes the first slot holding the item id. Returns False if the
        slot no longer holds that item."""
        current = InventoryItem.from_bytes(self._data, item.offset)
        if current.item_id != item.item_id:
            return False
        self._data[item.offset : item.offset + INVENTORY_SLOT_SIZE] = bytes(
            INVENTORY_SLOT_SIZE
        )
        return True

    def move_entry(
        self, item: InventoryItem, to_box: bool, stackable: bool
    ) -> InventoryItem:
        """Move an entry between the carried inventory and the item box the
        way the game does: write it with the box flag changed into the slot
        after the last used entry (the first free slot when the list is full
        at the end), then empty its old slot. Returns the moved entry.

        Raises ValueError with the reason when the entry changed since it was
        read, is in the key item list, is already there, has a stack of the
        same item waiting at the destination (how the game merges those is
        not known), would carry more than the stack limit, or no slot is free.
        """
        current = InventoryItem.from_bytes(self._data, item.offset)
        if current.item_id != item.item_id or current.item_id == 0:
            raise ValueError("The entry changed, reload and try again")
        if not INVENTORY_START <= item.offset < INVENTORY_END:
            raise ValueError("Key items cannot be stored in the item box")
        if current.in_box == to_box:
            raise ValueError(
                "Already in the item box" if to_box else "Already in the inventory"
            )
        if stackable:
            if self._find_item(
                current.item_id, INVENTORY_START, INVENTORY_END, in_box=to_box
            ):
                where = "item box" if to_box else "inventory"
                raise ValueError(f"The {where} already has a stack of this item")
            limit = self.max_stack(current.item_id)
            if not to_box and current.quantity > limit:
                raise ValueError(f"Stack is above the carry limit of {limit}")
        empty = self._slot_after_last_used() or self._find_empty_slot(
            INVENTORY_START, INVENTORY_END
        )
        if empty is None:
            raise ValueError("No free inventory slot")

        moved = InventoryItem(
            empty.offset,
            current.item_id,
            current.unk_1,
            current.quantity,
            current.unk_2,
        )
        moved.in_box = to_box
        self.write_inventory_slot(moved)
        self._data[item.offset : item.offset + INVENTORY_SLOT_SIZE] = bytes(
            INVENTORY_SLOT_SIZE
        )
        return moved


class DS2Save:
    """Top-level DS2 SOTFS save: container plus the 10 character slots."""

    def __init__(self, container: DS2Container | DS2PSContainer) -> None:
        self.container = container
        self.characters = [
            Character(
                container.get_entry(PROFILE_ENTRY_START + i),
                regulation_source=lambda: self.regulation,
            )
            for i in range(CHARACTER_SLOTS)
        ]

    @cached_property
    def regulation(self) -> Regulation:
        """Param data embedded in the save, parsed on first use."""
        return Regulation.from_container(self.container)

    @classmethod
    def from_file(cls, path: str | Path) -> DS2Save:
        """Open a PC .sl2/.co2 or any userdata file of a PS4 save folder."""
        if ps_userdata.is_ps_userdata(path, "dark_souls_2"):
            return cls(DS2PSContainer.from_file(path))
        return cls(DS2Container.from_file(path))

    @property
    def is_ps(self) -> bool:
        return getattr(self.container, "is_ps", False)

    def damaged_slots(self) -> list[int]:
        """Slots whose profile or per-character entry fails its MD5 check and
        has not been replaced since loading. Their bytes are written back
        unchanged, so edits to them would be lost; the editors lock them."""
        return [
            i
            for i in range(CHARACTER_SLOTS)
            if self.container.is_untouched_damaged(PROFILE_ENTRY_START + i)
            or self.container.is_untouched_damaged(BIG_ENTRY_START + i)
        ]

    def damaged_shared_entries(self) -> list[int]:
        """Damaged entries that belong to no single slot (load screen
        records, regulation data)."""
        slot_entries = range(PROFILE_ENTRY_START, BIG_ENTRY_START + CHARACTER_SLOTS)
        return [i for i in self.container.damaged_entries() if i not in slot_entries]

    def slot_lock_reason(self, slot_index: int) -> str | None:
        """Why a slot cannot be edited, or None."""
        if slot_index in self.damaged_slots():
            return (
                f"Slot {slot_index + 1} is damaged: its data does not match its "
                "checksum. It is locked for edits. Restore a backup, or "
                "overwrite or delete the slot in Character Management."
            )
        return None

    def slot_occupancy(self) -> dict[int, str]:
        """Character name per occupied slot, read from the entry 0 summary.

        The per-slot flag byte is set once a slot has ever been formatted,
        including slots left as an unnamed level 1 character, so occupancy
        is decided by a non-empty name instead.
        """
        occ_data = self.container.get_entry(OCCUPANCY_ENTRY)
        result: dict[int, str] = {}
        for i in range(CHARACTER_SLOTS):
            name_off = _OCC_NAME_OFFSET + _OCC_STRIDE * i
            if name_off + _OCC_NAME_SIZE > len(occ_data):
                continue
            name = _decode_name(bytes(occ_data[name_off : name_off + _OCC_NAME_SIZE]))
            if _is_valid_name(name):
                result[i] = name
        return result

    def slot_display_name(self, slot_index: int) -> str:
        """Best available name for a slot, or "" if none is trustworthy.

        The profile name is used when it passes _is_valid_name. Otherwise the
        entry 0 cache is used, since slot_occupancy() already filters it. A
        profile name that fails validation is treated as uninitialized data
        and is never returned, so callers do not display garbage characters.
        """
        profile_name = self.characters[slot_index].name
        if _is_valid_name(profile_name):
            return profile_name
        return self.slot_occupancy().get(slot_index, "")

    def slot_play_seconds(self, slot_index: int) -> int | None:
        """Play time from the entry 0 load screen record, None if out of range."""
        data = self.container.get_entry(OCCUPANCY_ENTRY)
        off = _OCC_NAME_OFFSET + _OCC_STRIDE * slot_index + _CACHE_PLAYTIME_FROM_NAME
        if off + 4 > len(data):
            return None
        return struct.unpack_from("<I", data, off)[0]

    def play_time_caches(self, slot_index: int) -> tuple[int, int]:
        """Play time of a slot's load screen records in entries 0 and 22."""
        return tuple(
            struct.unpack_from(
                "<I",
                self.container.get_entry(entry),
                name_offset + _OCC_STRIDE * slot_index + _CACHE_PLAYTIME_FROM_NAME,
            )[0]
            for entry, name_offset in (
                (OCCUPANCY_ENTRY, _OCC_NAME_OFFSET),
                (CHARACTER_SELECT_ENTRY, _SELECT_NAME_OFFSET),
            )
        )

    def set_play_time_caches(self, slot_index: int, values: tuple[int, int]) -> None:
        for (entry, name_offset), value in zip(
            (
                (OCCUPANCY_ENTRY, _OCC_NAME_OFFSET),
                (CHARACTER_SELECT_ENTRY, _SELECT_NAME_OFFSET),
            ),
            values,
            strict=True,
        ):
            off = name_offset + _OCC_STRIDE * slot_index + _CACHE_PLAYTIME_FROM_NAME
            struct.pack_into("<I", self.container.get_entry(entry), off, value)

    def _record_offsets(self, slot_index: int) -> tuple[tuple[int, int], ...]:
        """(entry, offset of the slot's record) in entries 0 and 22."""
        start = _OCC_NAME_OFFSET + _CACHE_APPEARANCE_FROM_NAME
        select_start = _SELECT_NAME_OFFSET + _CACHE_APPEARANCE_FROM_NAME
        return (
            (OCCUPANCY_ENTRY, start + _OCC_STRIDE * slot_index),
            (CHARACTER_SELECT_ENTRY, select_start + _OCC_STRIDE * slot_index),
        )

    def load_screen_records(self, slot_index: int) -> tuple[bytes, bytes]:
        """The slot's load screen records in entries 0 and 22."""
        return tuple(
            bytes(self.container.get_entry(entry)[off : off + _RECORD_SIZE])
            for entry, off in self._record_offsets(slot_index)
        )

    def set_load_screen_records(
        self, slot_index: int, records: tuple[bytes, bytes]
    ) -> None:
        for (entry, off), record in zip(
            self._record_offsets(slot_index), records, strict=True
        ):
            self.container.get_entry(entry)[off : off + _RECORD_SIZE] = record

    def rebuild_load_screen_records(self, slot_index: int) -> None:
        """Write the slot's load screen records from its profile, as character
        creation and the next save fill them. Play time is 0."""
        profile = bytes(self.characters[slot_index].raw())
        map_value = _record_map_value(
            struct.unpack_from("<I", profile, POSITION_OFFSET)[0]
        )
        name = -_CACHE_APPEARANCE_FROM_NAME  # name offset in the record
        for entry, off in self._record_offsets(slot_index):
            record = bytearray(_RECORD_SIZE)
            for at, src, size in _RECORD_PROFILE_COPIES:
                record[at : at + size] = profile[src : src + size]
            if entry == OCCUPANCY_ENTRY:
                equipment = _RECORD_BARE_EQUIPMENT
            else:
                equipment = profile[slice(*_RECORD_EQUIPMENT_PROFILE)]
            record[_RECORD_EQUIPMENT : _RECORD_EQUIPMENT + len(equipment)] = equipment
            for at, value in _RECORD_CONSTANTS:
                record[at : at + len(value)] = value
            struct.pack_into("<I", record, name + _RECORD_MAP_FROM_NAME, map_value)
            for at, value in _RECORD_NAME_CONSTANTS:
                record[name + at : name + at + len(value)] = value
            for at, src in _RECORD_NAME_PROFILE_BYTES:
                record[name + at] = profile[src]
            self.container.get_entry(entry)[off : off + _RECORD_SIZE] = record
        self.sync_name_caches()
        self.sync_level_caches()
        self.sync_class_cache(slot_index)

    def sync_record_map(self, slot_index: int) -> None:
        """Copy the slot's load map to its load screen records, which name the
        place the load screen shows."""
        value = _record_map_value(self.characters[slot_index].location[0])
        at = -_CACHE_APPEARANCE_FROM_NAME + _RECORD_MAP_FROM_NAME
        for entry, off in self._record_offsets(slot_index):
            data = self.container.get_entry(entry)
            if off + _RECORD_SIZE <= len(data) and data[off]:
                struct.pack_into("<I", data, off + at, value)

    def sync_name_caches(self) -> None:
        occ_data = self.container.get_entry(OCCUPANCY_ENTRY)
        select_data = self.container.get_entry(CHARACTER_SELECT_ENTRY)

        damaged = self.damaged_slots()
        for i, character in enumerate(self.characters):
            name = character.name
            if i in damaged or not _is_valid_name(name):
                continue
            encoded = name.encode("utf-16-le")[: _OCC_NAME_SIZE - 2].ljust(
                _OCC_NAME_SIZE, b"\x00"
            )

            occ_off = _OCC_NAME_OFFSET + _OCC_STRIDE * i
            if occ_off + _OCC_NAME_SIZE <= len(occ_data):
                occ_data[occ_off : occ_off + _OCC_NAME_SIZE] = encoded

            select_off = _SELECT_NAME_OFFSET + _OCC_STRIDE * i
            if select_off + _SELECT_NAME_SIZE <= len(select_data):
                select_data[select_off : select_off + _SELECT_NAME_SIZE] = encoded

    def sync_level_caches(self) -> None:
        """Copy every named character's level to the load screen records in
        entries 0 and 22."""
        for entry, name_offset in (
            (OCCUPANCY_ENTRY, _OCC_NAME_OFFSET),
            (CHARACTER_SELECT_ENTRY, _SELECT_NAME_OFFSET),
        ):
            data = self.container.get_entry(entry)
            damaged = self.damaged_slots()
            for i, character in enumerate(self.characters):
                if i in damaged or not _is_valid_name(character.name):
                    continue
                off = name_offset + _CACHE_LEVEL_FROM_NAME + _OCC_STRIDE * i
                if off + 2 <= len(data):
                    struct.pack_into("<H", data, off, character.get_stat("level"))

    def sync_equipment_cache(self, slot_index: int) -> None:
        """Copy a slot's equipment block to the load screen's copy in entry
        22, as the game does when it saves."""
        character = self.characters[slot_index]
        if not character.has_equipment_block():
            return
        select_data = self.container.get_entry(CHARACTER_SELECT_ENTRY)
        off = _SELECT_EQUIPMENT_OFFSET + _OCC_STRIDE * slot_index
        if off + _EQUIPMENT_BLOCK_SIZE <= len(select_data):
            select_data[off : off + _EQUIPMENT_BLOCK_SIZE] = character.equipment_block()

    def sync_appearance_cache(self, slot_index: int) -> None:
        """Copy a slot's appearance block to the load screen records in
        entries 0 and 22."""
        block = self.characters[slot_index].appearance_block
        for entry, name_offset in (
            (OCCUPANCY_ENTRY, _OCC_NAME_OFFSET),
            (CHARACTER_SELECT_ENTRY, _SELECT_NAME_OFFSET),
        ):
            data = self.container.get_entry(entry)
            off = name_offset + _CACHE_APPEARANCE_FROM_NAME + _OCC_STRIDE * slot_index
            if off + APPEARANCE_SIZE <= len(data):
                data[off : off + APPEARANCE_SIZE] = block

    def sync_class_cache(self, slot_index: int) -> None:
        """Copy a slot's starting class to the load screen records in
        entries 0 and 22."""
        value = struct.pack("<H", self.characters[slot_index].starting_class)
        for entry, name_offset in (
            (OCCUPANCY_ENTRY, _OCC_NAME_OFFSET),
            (CHARACTER_SELECT_ENTRY, _SELECT_NAME_OFFSET),
        ):
            data = self.container.get_entry(entry)
            off = name_offset + _CACHE_CLASS_FROM_NAME + _OCC_STRIDE * slot_index
            if off + 2 <= len(data):
                data[off : off + 2] = value

    def clear_name_cache(self, slot_index: int) -> None:
        """Zero the entry 0 / entry 22 cached name for one slot. Needed
        when deleting a slot, since sync_name_caches() only ever writes
        valid-looking names and will not overwrite a stale cached name
        with an empty one on its own.
        """
        occ_data = self.container.get_entry(OCCUPANCY_ENTRY)
        select_data = self.container.get_entry(CHARACTER_SELECT_ENTRY)

        occ_off = _OCC_NAME_OFFSET + _OCC_STRIDE * slot_index
        occ_data[occ_off : occ_off + _OCC_NAME_SIZE] = bytes(_OCC_NAME_SIZE)

        select_off = _SELECT_NAME_OFFSET + _OCC_STRIDE * slot_index
        select_data[select_off : select_off + _SELECT_NAME_SIZE] = bytes(
            _SELECT_NAME_SIZE
        )

    def is_slot_initialized(self, slot_index: int) -> bool:
        """Whether the slot's entry 0 record byte is set. The byte is 0 in
        slots that were never entered, but it is not a dedicated flag: named
        characters hold values such as 76, 102 and 240 there. Only use it for
        slots without a name, see slot_state."""
        occ_data = self.container.get_entry(OCCUPANCY_ENTRY)
        flag_off = _OCC_FLAG_OFFSET + _OCC_STRIDE * slot_index
        if flag_off >= len(occ_data):
            return False
        return occ_data[flag_off] != 0

    def bonfires(self, slot_index: int) -> Bonfires | None:
        """The slot's bonfire states, or None when the slot holds none."""
        view = Bonfires(
            self.container.get_entry(BIG_ENTRY_START + slot_index),
            self.characters[slot_index].new_game_plus,
            self.regulation.bonfire_maps(),
        )
        return view if view.found else None

    def bonfire_arrival(
        self, bonfire_id: int
    ) -> tuple[int, float, float, float, float] | None:
        """(map id, x, y, z, angle) where arriving at the bonfire places the
        character, or None when its map or object is unknown."""
        map_id = self.regulation.bonfire_maps().get(bonfire_id)
        if map_id is None or bonfire_id not in BONFIRE_OBJECTS:
            return None
        x, y, z, rotation = BONFIRE_OBJECTS[bonfire_id]
        angle = math.radians(rotation)
        return (
            map_id,
            x - _BONFIRE_ARRIVAL_DISTANCE * math.sin(angle),
            y,
            z - _BONFIRE_ARRIVAL_DISTANCE * math.cos(angle),
            angle,
        )

    def can_teleport(self, slot_index: int, bonfire_id: int) -> bool:
        """Whether the bonfire's arrival point is known and it can be made the
        last rested one."""
        bonfires = self.bonfires(slot_index)
        return (
            self.bonfire_arrival(bonfire_id) is not None
            and bonfires is not None
            and bonfires.can_set_last_rested(bonfire_id)
        )

    def at_bonfire(self, slot_index: int, bonfire_id: int) -> bool:
        """Whether the character stands at the bonfire's arrival point with
        it as the last rested bonfire."""
        arrival = self.bonfire_arrival(bonfire_id)
        bonfires = self.bonfires(slot_index)
        if arrival is None or bonfires is None:
            return False
        location = self.characters[slot_index].location
        return (
            bonfires.last_rested == bonfire_id
            and location[0] == arrival[0]
            and all(
                abs(a - b) < 1e-3
                for a, b in zip(location[1:], arrival[1:], strict=True)
            )
        )

    def teleport_to_bonfire(self, slot_index: int, bonfire_id: int) -> None:
        """Place the character at a bonfire, in any map, as arriving there
        does, and make it the last rested bonfire (set_last_rested). The
        large entry's records of the previously loaded map are left as they
        are. Raises ValueError for a bonfire with an unknown map or object."""
        if not self.can_teleport(slot_index, bonfire_id):
            raise ValueError(f"Bonfire {bonfire_id} has no known arrival point")
        map_id, x, y, z, angle = self.bonfire_arrival(bonfire_id)
        self.bonfires(slot_index).set_last_rested(bonfire_id)
        self.characters[slot_index].set_position(x, y, z, angle, map_id)
        self.sync_record_map(slot_index)

    def npcs(self, slot_index: int) -> NpcStates | None:
        """The slot's NPC states, or None when the slot holds no bonfire data to
        locate them from."""
        data = self.container.get_entry(BIG_ENTRY_START + slot_index)
        view = Bonfires(data)
        if not view.found:
            return None
        last = max(e.death_flags[-1] for e in NPCS) - _GLOBAL_FLAG_FIRST
        first = view.anchor - _NPC_FLAGS_BEFORE_IDS
        if first < 0 or first + _GLOBAL_FLAGS_IN_OBJECT + last // 8 >= len(data):
            return None
        records = {
            map_id: offset
            for map_id, offset in _map_records(data, view.anchor)
            if offset + _MAP_RECORD_SIZE <= len(data)
        }
        return NpcStates(data, view.anchor, records)

    def event_flags(self, slot_index: int) -> EventFlags | None:
        """The slot's event flags, or None when the slot holds no bonfire data
        to locate them from."""
        data = self.container.get_entry(BIG_ENTRY_START + slot_index)
        view = Bonfires(data)
        if not view.found or view.anchor < _NPC_FLAGS_BEFORE_IDS:
            return None
        maps = [map_id for map_id, _ in _map_records(data, view.anchor)]
        return EventFlags(data, view.anchor, maps)

    def world_objects(self, slot_index: int) -> WorldObjects | None:
        """The slot's map object and treasure states, or None when the slot
        holds no bonfire data to locate them from."""
        data = self.container.get_entry(BIG_ENTRY_START + slot_index)
        view = Bonfires(data)
        if not view.found:
            return None
        maps = [map_id for map_id, _ in _map_records(data, view.anchor)]
        return WorldObjects(data, view.anchor, maps)

    @contextmanager
    def scratch_slot(self, slot_index: int) -> Iterator[None]:
        """Within the block, views of the slot's large entry read and change a
        copy of it; the entry is put back at exit."""
        index = BIG_ENTRY_START + slot_index
        entry = self.container.get_entry(index)
        self.container.set_entry(index, bytearray(entry))
        try:
            yield
        finally:
            self.container.set_entry(index, entry)

    def bosses(self, slot_index: int) -> BossStates | None:
        """The slot's boss records, or None when the slot holds no bonfire data
        to locate them from or the regulation has no boss fights."""
        data = self.container.get_entry(BIG_ENTRY_START + slot_index)
        view = Bonfires(data)
        if not view.found:
            return None
        try:
            fights = self.regulation.boss_fights()
        except ValueError:
            return None
        if not fights:
            return None
        records = _map_records(data, view.anchor)
        maps = [map_id for map_id, _ in records]
        in_data = {
            map_id: offset
            for map_id, offset in records
            if offset + _MAP_RECORD_SIZE <= len(data)
        }
        return BossStates(data, view.anchor, fights, maps, in_data)

    def slot_state(self, slot_index: int) -> SlotState:
        """Classify a slot.

        A slot with a name always holds a character. The character is named
        in the tutorial, so a slot that has been entered exists before it has
        a name. For unnamed slots the entry 0 record byte tells the two cases
        apart (see is_slot_initialized), since the profile of an unnamed slot
        is the same default character in both.
        """
        if self.slot_display_name(slot_index):
            return SlotState.CHARACTER
        if not self.is_slot_initialized(slot_index):
            return SlotState.NEVER_CREATED
        return SlotState.PRE_CREATION

    def save_to_file(self, path: str | Path) -> None:
        for i, character in enumerate(self.characters):
            self.container.set_entry(PROFILE_ENTRY_START + i, character.raw())
        self.sync_name_caches()
        self.sync_level_caches()
        self.container.save_to_file(path)
