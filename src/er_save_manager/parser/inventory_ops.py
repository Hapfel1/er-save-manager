"""
Inventory operations for Elden Ring save files.

Supported categories and their storage mechanism:

  0x00000000  Weapons       gaitem prefix 0x8, size 21 (has gem_gaitem_handle)
  0x10000000  Armor         gaitem prefix 0x9, size 16
  0x20000000  Talismans     A0 direct handle, no gaitem entry
  0x40000000  Goods/Spells  B0 direct handle, no gaitem entry
  0x80000000  Gems/AoW      gaitem prefix 0xC, size 8 - gaitem entry only, no inventory entry

All public functions mutate the Save object in place. The caller must call
save.recalculate_checksums() and save.to_file() after all operations.
"""

from __future__ import annotations

import bisect
import ctypes
from collections import Counter
from contextlib import contextmanager
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from er_save_manager.parser.save import Save

_CAT_WEAPON = 0x00000000
_CAT_ARMOR = 0x10000000
_CAT_TALISMAN = 0x20000000
_CAT_GOODS = 0x40000000
_CAT_GEM = 0x80000000

_PREFIX_WEAPON = 0x80000000  # gaitem handle prefix, size 21
_PREFIX_ARMOR = 0x90000000  # gaitem handle prefix, size 16
_PREFIX_TALISMAN = 0xA0000000  # direct handle, no gaitem entry
_PREFIX_DIRECT = 0xB0000000  # goods and spells direct handle
_PREFIX_GEM = 0xC0000000  # gaitem handle prefix, size 8

SLOT_DATA_SIZE = 0x280000

# Upgrade caps by reinforcement type
UPGRADE_CAP_STANDARD = 25
UPGRADE_CAP_SOMBER = 10
UPGRADE_CAP_ASH = 10


# ---- category helpers -------------------------------------------------------


def _category(full_item_id: int) -> int:
    return full_item_id & 0xF0000000


def _needs_gaitem(full_item_id: int) -> bool:
    return _category(full_item_id) in (_CAT_WEAPON, _CAT_ARMOR, _CAT_GEM)


# Goods base IDs (without 0x40000000) that go in key_items, not common_items.
# Sourced from KeyItems.csv plus cookbooks/whetblades which appear in separate CSVs.
_KEY_ITEM_BASE_IDS: frozenset[int] = frozenset(
    [
        # Multiplayer items
        100,  # Tarnished's Furled Finger
        101,  # Duelist's Furled Finger
        102,  # Bloody Finger
        103,  # Finger Severer
        104,  # White Cipher Ring
        105,  # Blue Cipher Ring
        106,  # Tarnished's Wizened Finger
        107,  # Phantom Bloody Finger
        108,  # Taunter's Tongue
        109,  # Small Golden Effigy
        110,  # Small Red Effigy
        111,  # Festering Bloody Finger
        112,  # Recusant Finger
        113,  # Phantom Bloody Finger
        114,  # Phantom Recusant Finger
        115,  # Memory of Grace
        130,  # Spectral Steed Whistle
        2009600,  # Spectral Steed Regalia: Tree Sentinel
        2009610,  # Spectral Steed Regalia: Carian Silver
        2009620,  # Spectral Steed Regalia: Funeral Night
        135,  # Phantom Great Rune
        # Great Runes (powered)
        191,  # Godrick's Great Rune
        192,  # Radahn's Great Rune
        193,  # Morgott's Great Rune
        194,  # Rykard's Great Rune
        195,  # Mohg's Great Rune
        196,  # Malenia's Great Rune
        # Other key items
        2090,  # Deathroot
        8000,  # Stonesword Key
        8010,  # Rusty Key
        8102,  # Lucent Baldachin's Blessing
        8105,  # Dectus Medallion (Left)
        8106,  # Dectus Medallion (Right)
        8107,  # Rold Medallion
        8109,  # Academy Glintstone Key
        8111,  # Carian Inverted Statue
        8121,  # Dark Moon Ring
        8126,  # Fingerprint Grape
        8127,  # Letter from Volcano Manor
        8128,  # Tonic of Forgetfulness
        8129,  # Serpent's Amnion
        8130,  # Rya's Necklace
        8131,  # Irina's Letter
        8132,  # Letter from Volcano Manor
        8133,  # Red Letter
        8134,  # Drawing-Room Key
        8136,  # Rya's Necklace
        8137,  # Volcano Manor Invitation
        8142,  # Amber Starlight
        8143,  # Seluvis's Introduction
        8144,  # Sellen's Primal Glintstone
        8146,  # Miniature Ranni
        # Great Runes (unpowered)
        8148,  # Godrick's Great Rune (Unpowered)
        8149,  # Radahn's Great Rune (Unpowered)
        8150,  # Morgott's Great Rune (Unpowered)
        8151,  # Rykard's Great Rune (Unpowered)
        8152,  # Mohg's Great Rune (Unpowered)
        8153,  # Malenia's Great Rune (Unpowered)
        # Quest items continued
        8154,  # Lord of Blood's Favor
        8155,  # Lord of Blood's Favor (Soaked)
        8156,  # Burial Crow's Letter
        8158,  # Spirit Calling Bell
        8159,  # Fingerslayer Blade
        8161,  # Sewing Needle
        8162,  # Gold Sewing Needle
        8163,  # Tailoring Tools
        8164,  # Seluvis's Potion
        8166,  # Amber Draught
        8167,  # Letter to Patches
        8168,  # Dancer's Castanets
        8169,  # Sellian Sealbreaker
        8171,  # Chrysalids' Memento
        8172,  # Black Knifeprint
        8173,  # Letter to Bernahl
        8174,  # Academy Glintstone Key (Spare)
        8175,  # Haligtree Secret Medallion (Left)
        8176,  # Haligtree Secret Medallion (Right)
        8181,  # Burial Crow's Letter
        8182,  # Mending Rune of Perfect Order
        8183,  # Mending Rune of the Death-Prince
        8184,  # Mending Rune of the Fell Curse
        8185,  # Larval Tear
        8186,  # Imbued Sword Key
        8187,  # Miniature Ranni (Lifeless)
        8188,  # Golden Tailoring Tools
        8189,  # Iji's Confession
        8190,  # Knifeprint Clue
        8191,  # Cursemark of Death
        8192,  # Asimi's Husk
        8193,  # Seedbed Curse
        8194,  # The Stormhawk King
        8196,  # Unalloyed Gold Needle
        8197,  # Sewer-Gaol Key
        8198,  # Meeting Place Map
        8199,  # Discarded Palace Key
        # Crafting
        8500,  # Crafting Kit
        # Whetstone / whetblades
        8590,  # Whetstone Knife
        8970,  # Iron Whetblade
        8971,  # Red-Hot Whetblade
        8972,  # Sanctified Whetblade
        8973,  # Glintstone Whetblade
        8974,  # Black Whetblade
        8975,  # Unalloyed Gold Needle (Snapped)
        8976,  # Unalloyed Gold Needle (Repaired)
        8977,  # Valkyrie's Prosthesis
        8978,  # Sellia's Secret
        8979,  # Beast Eye
        8980,  # Weathered Dagger
        # Great Rune of the Unborn
        10080,
        10060,  # Dragon Heart
        10070,  # Lost Ashes of War
        # Containers and upgrades
        10030,  # Memory Stone
        10040,  # Talisman Pouch
        9500,  # Cracked Pot
        9501,  # Ritual Pot
        9510,  # Perfume Bottle
        2009500,  # Hefty Cracked Pot
        # Vanilla cookbooks
        9300,
        9301,
        9302,
        9303,
        9305,
        9306,
        9307,
        9308,
        9309,
        9310,
        9311,
        9312,
        9313,
        9320,
        9321,
        9322,
        9323,
        9325,
        9326,
        9327,
        9328,
        9329,
        9330,
        9331,
        9340,
        9341,
        9342,
        9343,
        9344,
        9345,
        9346,
        9347,
        9348,
        9360,
        9361,
        9363,
        9364,
        9365,
        9380,
        9383,
        9384,
        9385,
        9386,
        9387,
        9388,
        9389,
        9390,
        9391,
        9392,
        9400,
        9401,
        9402,
        9403,
        9420,
        9421,
        9422,
        9423,
        9440,
        9441,
        # DLC key items
        2008000,  # Miquella's Great Rune
        2008003,  # Igon's Furled Finger
        2008004,  # Well Depths Key
        2008005,  # Gaol Upper Level Key
        2008006,  # Gaol Lower Level Key
        2008007,  # Cross Map
        2008008,  # Hole-Laden Necklace
        2008011,  # Heart of Bayle
        2008012,  # New Cross Map
        2008013,  # Storeroom Key
        2008014,  # Secret Rite Scroll
        2008019,  # Black Syrup
        2008021,  # Messmer's Kindling
        2008023,  # Keep Wall Key
        2008033,  # Larval Tear (Spirit)
        2008036,  # Prayer Room Key
        # Crystal Tears
        11000,  # Crimsonspill Crystal Tear
        11001,  # Greenspill Crystal Tear
        11002,  # Crimson Crystal Tear
        11003,  # Crimson Crystal Tear
        11004,  # Cerulean Crystal Tear
        11005,  # Cerulean Crystal Tear
        11006,  # Speckled Hardtear
        11007,  # Crimson Bubbletear
        11008,  # Opaline Bubbletear
        11009,  # Crimsonburst Crystal Tear
        11010,  # Greenburst Crystal Tear
        11011,  # Opaline Hardtear
        11012,  # Winged Crystal Tear
        11013,  # Thorny Cracked Tear
        11014,  # Spiked Cracked Tear
        11015,  # Windy Crystal Tear
        11016,  # Ruptured Crystal Tear
        11017,  # Ruptured Crystal Tear
        11018,  # Leaden Hardtear
        11019,  # Twiggy Cracked Tear
        11020,  # Crimsonwhorl Bubbletear
        11021,  # Strength-knot Crystal Tear
        11022,  # Dexterity-knot Crystal Tear
        11023,  # Intelligence-knot Crystal Tear
        11024,  # Faith-knot Crystal Tear
        11025,  # Cerulean Hidden Tear
        11026,  # Stonebarb Cracked Tear
        11027,  # Purifying Crystal Tear
        11028,  # Flame-Shrouding Cracked Tear
        11029,  # Magic-Shrouding Cracked Tear
        11030,  # Lightning-Shrouding Cracked Tear
        11031,  # Holy-Shrouding Cracked Tear
        # DLC Crystal Tears
        2011000,  # Viridian Hidden Tear
        2011010,  # Crimsonburst Dried Tear
        2011020,  # Crimson-Sapping Cracked Tear
        2011030,  # Cerulean-Sapping Cracked Tear
        2011040,  # Oil-Soaked Tear
        2011050,  # Bloodsucking Cracked Tear
        2011060,  # Glovewort Crystal Tear
        2011070,  # Deflecting Hardtear
        # Maps
        8600,  # Map: Limgrave
        8601,  # Map: Weeping Peninsula
        8602,  # Map: Limgrave
        8603,  # Map: Liurnia
        8604,  # Map: Liurnia
        8605,  # Map: Liurnia
        8606,  # Map: Altus Plateau
        8607,  # Map: Leyndell
        8608,  # Map: Mt. Gelmir
        8609,  # Map: Caelid
        8610,  # Map: Dragonbarrow
        8611,  # Map: Mountaintops of the Giants
        8612,  # Map: Mountaintops of the Giants
        8613,  # Map: Ainsel River
        8614,  # Map: Lake of Rot
        8615,  # Map: Siofra River
        8616,  # Map: Mohgwyn Palace
        8617,  # Map: Deeproot Depths
        8618,  # Map: Consecrated Snowfield
        # DLC Maps
        2008600,  # Map: Gravesite Plain
        2008601,  # Map: Scadu Altus
        2008602,  # Map: Southern Shore
        2008603,  # Map: Rauh Ruins
        2008604,  # Map: Abyss
        # Convergence Maps (separate IDs from base game)
        8620,  # Map: Limgrave
        8621,  # Map: Caelid
        8622,  # Map: Liurnia
        8623,  # Map: Altus Plateau
        8624,  # Map: Mountaintops of the Giants
        8625,  # Map: Consecrated Snowfield
        8626,  # Map: Farum Azula
        8627,  # Map: Underground
        8628,  # Map: Realm of Shadow
        8660,  # Map: Mirage Riddle
        # Bell Bearings and Spellbooks (MerchantItems)
        8850,  # Conspectus Scroll
        8851,  # Royal House Scroll
        8855,  # Fire Monks' Prayerbook
        8856,  # Giant's Prayerbook
        8857,  # Godskin Prayerbook
        8858,  # Two Fingers' Prayerbook
        8859,  # Assassin's Prayerbook
        8860,  # Erdtree Prayerbook
        8861,  # Erdtree Codex
        8862,  # Golden Order Principia
        8863,  # Golden Order Principles
        8864,  # Dragon Cult Prayerbook
        8865,  # Ancient Dragon Prayerbook
        8866,  # Academy Scroll
        8910,  # Pidia's Bell Bearing
        8911,  # Seluvis's Bell Bearing
        8912,  # Patches' Bell Bearing
        8913,  # Sellen's Bell Bearing
        8915,  # D's Bell Bearing
        8916,  # Bernahl's Bell Bearing
        8917,  # Miriel's Bell Bearing
        8918,  # Gostoc's Bell Bearing
        8919,  # Thops's Bell Bearing
        8920,  # Kale's Bell Bearing
        8921,  # Nomadic Merchant's Bell Bearing [1]
        8922,  # Nomadic Merchant's Bell Bearing [2]
        8923,  # Nomadic Merchant's Bell Bearing [3]
        8924,  # Nomadic Merchant's Bell Bearing [4]
        8925,  # Nomadic Merchant's Bell Bearing [5]
        8926,  # Isolated Merchant's Bell Bearing [1]
        8927,  # Isolated Merchant's Bell Bearing [2]
        8928,  # Nomadic Merchant's Bell Bearing [6]
        8929,  # Hermit Merchant's Bell Bearing [1]
        8930,  # Nomadic Merchant's Bell Bearing [7]
        8931,  # Nomadic Merchant's Bell Bearing [8]
        8932,  # Nomadic Merchant's Bell Bearing [9]
        8933,  # Nomadic Merchant's Bell Bearing [10]
        8934,  # Nomadic Merchant's Bell Bearing [11]
        8935,  # Isolated Merchant's Bell Bearing [3]
        8936,  # Hermit Merchant's Bell Bearing [2]
        8937,  # Abandoned Merchant's Bell Bearing
        8938,  # Hermit Merchant's Bell Bearing [3]
        8939,  # Imprisoned Merchant's Bell Bearing
        8940,  # Iji's Bell Bearing
        8941,  # Rogier's Bell Bearing
        8942,  # Blackguard's Bell Bearing
        8943,  # Corhyn's Bell Bearing
        8944,  # Gowry's Bell Bearing
        8945,  # Bone Peddler's Bell Bearing
        8946,  # Meat Peddler's Bell Bearing
        8947,  # Medicine Peddler's Bell Bearing
        8948,  # Gravity Stone Peddler's Bell Bearing
        8951,  # Smithing-Stone Miner's Bell Bearing [1]
        8952,  # Smithing-Stone Miner's Bell Bearing [2]
        8953,  # Smithing-Stone Miner's Bell Bearing [3]
        8954,  # Smithing-Stone Miner's Bell Bearing [4]
        8955,  # Somberstone Miner's Bell Bearing [1]
        8956,  # Somberstone Miner's Bell Bearing [2]
        8957,  # Somberstone Miner's Bell Bearing [3]
        8958,  # Somberstone Miner's Bell Bearing [4]
        8959,  # Somberstone Miner's Bell Bearing [5]
        8960,  # Glovewort Picker's Bell Bearing [1]
        8961,  # Glovewort Picker's Bell Bearing [2]
        8962,  # Glovewort Picker's Bell Bearing [3]
        8963,  # Ghost-Glovewort Picker's Bell Bearing [1]
        8964,  # Ghost-Glovewort Picker's Bell Bearing [2]
        8965,  # Ghost-Glovewort Picker's Bell Bearing [3]
        # DLC Bell Bearings
        2008900,  # Moore's Bell Bearing
        2008901,  # Ymir's Bell Bearing
        2008902,  # Herbalist's Bell Bearing
        2008903,  # Mushroom-Seller's Bell Bearing [1]
        2008904,  # Mushroom-Seller's Bell Bearing [2]
        2008905,  # Greasemonger's Bell Bearing
        2008906,  # Moldmonger's Bell Bearing
        2008907,  # Igon's Bell Bearing
        2008908,  # Spellmachinist's Bell Bearing
        2008909,  # String-Seller's Bell Bearing
        # Convergence Crystal Tears
        11032,  # Stone-Shrouding Cracked Tear
        11033,  # Arcane-Knot Crystal Tear
        11034,  # Knight's Crystal Tear
        11035,  # Battlemage's Crystal Tear
        11036,  # Templar's Crystal Tear
        11037,  # Barbarian's Crystal Tear
        11038,  # Assassin's Crystal Tear
        11039,  # Inquisitor's Crystal Tear
        11040,  # Rogue's Crystal Tear
        11041,  # Zealot's Crystal Tear
        11042,  # Witch's Crystal Tear
        11043,  # Cultist's Crystal Tear
        11050,  # Waterblade Cracked Tear
        11051,  # Stonetalon Cracked Tear
        11052,  # Windbarb Cracked Tear
        11053,  # Shadowblade Cracked Tear
        11054,  # Stoneblade Cracked Tear
        11055,  # Stonehoof Cracked Tear
        11056,  # Ceruleanburst Crystal Tear
        11057,  # Ceruleanspill Crystal Tear
        # Convergence Bell Bearings
        8981,  # Shadow Stone Miner's Bell Bearing [1]
        8982,  # Shadow Stone Miner's Bell Bearing [2]
        8983,  # Shadow Stone Miner's Bell Bearing [3]
        8984,  # Somber Shadow Stone Miner's Bell Bearing [1]
        8985,  # Somber Shadow Stone Miner's Bell Bearing [2]
        8986,  # Somber Shadow Stone Miner's Bell Bearing [3]
        # Convergence Steeds
        2500,  # Funeral Steed
        2501,  # Frenzied Mule
        2502,  # Carian Knight Steed
        2503,  # Erdtree Steed
        # Convergence Keystones
        8060,  # Keystone 1
        8061,  # Keystone 2
        8062,  # Keystone 3
        8063,  # Keystone 4
        8064,  # Keystone 5
        # Convergence Perfumer items and Putrid Key
        8138,  # Putrid Key
        8510,  # Perfumer Hammer Shell
        8511,  # Perfumer's Fire Core
        8512,  # Perfumer's Frost Core
        8513,  # Perfumer's Lightning Core
        8514,  # Perfumer's Frenzy Core
        # DLC cookbooks
        2009301,
        2009302,
        2009303,
        2009304,
        2009305,
        2009306,
        2009307,
        2009308,
        2009309,
        2009310,
        2009311,
        2009312,
        2009313,
        2009314,
        2009315,
        2009316,
        2009317,
        2009318,
        2009319,
        2009320,
        2009321,
        2009322,
        2009323,
        2009324,
        2009325,
        2009326,
        2009327,
        2009328,
        2009329,
        2009330,
        2009331,
        2009332,
        2009333,
        2009334,
        2009335,
        2009336,
        2009337,
        2009338,
        2009339,
        2009340,
        2009341,
        2009342,
        2009343,
        2009344,
        2009345,
    ]
)


def _is_key_item(full_item_id: int) -> bool:
    """Return True if this goods item belongs in key_items rather than common_items."""
    if _category(full_item_id) != _CAT_GOODS:
        return False
    return (full_item_id & 0x0FFFFFFF) in _KEY_ITEM_BASE_IDS


def _gaitem_prefix(full_item_id: int) -> int:
    cat = _category(full_item_id)
    if cat == _CAT_WEAPON:
        return _PREFIX_WEAPON
    if cat == _CAT_ARMOR:
        return _PREFIX_ARMOR
    if cat == _CAT_GEM:
        return _PREFIX_GEM
    raise ValueError(f"no gaitem prefix for item 0x{full_item_id:08X}")


def _direct_handle(full_item_id: int) -> int:
    """Direct inventory handle for goods, spells, and talismans."""
    base = full_item_id & 0x00FFFFFF
    if _category(full_item_id) == _CAT_TALISMAN:
        return (_PREFIX_TALISMAN | base) & 0xFFFFFFFF
    return (_PREFIX_DIRECT | base) & 0xFFFFFFFF


def validate_upgrade(
    upgrade: int, reinforcement: str = "standard", convergence: bool = False
) -> int:
    """
    Clamp and validate upgrade level for the given reinforcement type.

    Args:
        upgrade: Requested upgrade level.
        reinforcement: "standard" (max 25), "somber" (max 10), or "ash" (max 10).
        convergence: When True, standard and somber caps are both 15.

    Returns:
        Clamped upgrade level.

    Raises:
        ValueError: Unknown reinforcement type.
    """
    caps = {
        "standard": UPGRADE_CAP_STANDARD,
        "somber": UPGRADE_CAP_SOMBER,
        "ash": UPGRADE_CAP_ASH,
    }
    if reinforcement not in caps:
        raise ValueError(f"unknown reinforcement type {reinforcement!r}")
    cap = caps[reinforcement]
    if convergence and reinforcement in ("standard", "somber"):
        cap = 15
    if upgrade < 0 or upgrade > cap:
        raise ValueError(f"{reinforcement} upgrade must be 0-{cap}, got {upgrade}")
    return upgrade


# ---- gaitem map helpers -----------------------------------------------------


def _next_gaitem_handle(slot, prefix: int) -> int:
    """
    Generate the next available gaitem handle for weapons, armor, or gems.

    Handle layout:
        bits 28-31  category (0x8 weapon, 0x9 armor, 0xC gem)
        bits 16-23  generation, 0x80-0xFF. Incremented each time the index
                    wraps; wraps from 0xFF back to 0x80. Not platform-specific.
        bits 0-15   index into the game's gaitem array, always below the map
                    entry count (0x1400) and unique across all categories.

    The game allocates sequentially and skips occupied indices. This mirrors
    that: continue after the newest handle, wrap the index at the map size,
    and take the first index no live entry uses. An index at or above the map
    size is out of bounds for the game's array and crashes the save on load.

    Raises:
        ValueError: Every index is in use.
    """
    limit = len(slot.gaitem_map)
    state = _batch_state("gaitem", slot, _gaitem_index_state)
    used, by_gen = state if state is not None else _gaitem_index_state(slot)

    if by_gen:
        # Generations live on a 0x80-0xFF ring. The newest one is the last
        # present generation before the widest run of absent ones.
        gens = sorted(by_gen)
        gaps = [
            ((gens[(i + 1) % len(gens)] - g - 1) % 0x80, g) for i, g in enumerate(gens)
        ]
        gen = max(gaps)[1]
        index = by_gen[gen]
    else:
        gen, index = 0x80, -1

    for _ in range(limit):
        index += 1
        if index >= limit:
            index = 0
            gen = 0x80 if gen == 0xFF else gen + 1
        if index not in used:
            break
    else:
        raise ValueError("gaitem handle space is full")

    category_high = {
        _PREFIX_WEAPON: 0x80,
        _PREFIX_ARMOR: 0x90,
        _PREFIX_GEM: 0xC0,
    }[prefix]
    return (category_high << 24) | (gen << 16) | index


def _gaitem_index_state(slot) -> tuple[set[int], dict[int, int]]:
    """(indices of all live handles, highest index per generation of the
    weapon, armor and gem handles) for _next_gaitem_handle."""
    limit = len(slot.gaitem_map)
    used: set[int] = set()
    by_gen: dict[int, int] = {}
    for g in slot.gaitem_map:
        if g.gaitem_handle == 0:
            continue
        index = g.gaitem_handle & 0xFFFF
        used.add(index)
        if (g.gaitem_handle & 0xF0000000) not in (
            _PREFIX_WEAPON,
            _PREFIX_ARMOR,
            _PREFIX_GEM,
        ) or index >= limit:
            continue
        gen = (g.gaitem_handle >> 16) & 0xFF
        if gen & 0x80:
            by_gen[gen] = max(by_gen.get(gen, -1), index)
    return used, by_gen


def _find_empty_gaitem_slot(slot, prefix: int) -> int:
    """
    Return index of the best empty gaitem slot for the given prefix.

    Gems go before the first weapon entry (AoW region), use the first
    available empty there to keep gems compactly packed.

    Weapons and armor go after the first weapon entry. Return the LAST
    available empty in that region so that the insert position equals the
    last-empty position. The INSERT-before + DELETE-last-empty algorithm in
    _patch_slot_with_gaitem_insert is only orphan-free when they coincide.

    Returns -1 if no suitable slot exists.
    """
    first_weapon_idx = -1
    for i, g in enumerate(slot.gaitem_map):
        if g.gaitem_handle != 0 and (g.gaitem_handle & 0xF0000000) == _PREFIX_WEAPON:
            first_weapon_idx = i
            break

    if prefix == _PREFIX_GEM:
        for i, g in enumerate(slot.gaitem_map):
            if first_weapon_idx != -1 and i >= first_weapon_idx:
                break
            if g.gaitem_handle == 0:
                return i
        return -1

    start = (first_weapon_idx + 1) if first_weapon_idx != -1 else 0
    last = _last_empty_gaitem(slot)
    return last if last >= start else -1


def _find_gaitem_by_item(slot, full_item_id: int, inventory=None):
    """
    Find a gaitem entry matching full_item_id.

    For weapons, matches on base_id (ignores upgrade suffix and infusion code).
    For gems, matches on either full_item_id or base_id.
    For armor and other types, matches on exact item_id.

    With inventory, only a gaitem present in that inventory is returned.

    Returns (gaitem_index, gaitem_entry) or (-1, None).
    """
    index = _batch_state("match", slot, _match_index)
    if index is not None:
        candidates = sorted(
            {i for key in _wanted_keys(full_item_id) for i in index.get(key, ())}
        )
    else:
        candidates = range(len(slot.gaitem_map))
    for i in candidates:
        g = slot.gaitem_map[i]
        if g.gaitem_handle == 0 or not _gaitem_matches(g, full_item_id):
            continue
        if inventory is None or _holds_handle(inventory, g.gaitem_handle):
            return i, g

    return -1, None


def owns_item(slot, full_item_id: int) -> bool:
    """Whether the character holds the item, carried or in storage. Weapons
    count as owned at any upgrade level or affinity."""
    inventories = (slot.inventory_held, slot.inventory_storage_box)
    cat = _category(full_item_id)
    if cat in (_CAT_TALISMAN, _CAT_GOODS):
        handle = _direct_handle(full_item_id)
        return any(_holds_handle(inv, handle) for inv in inventories)
    return any(_find_gaitem_by_item(slot, full_item_id, inv)[1] for inv in inventories)


def _gaitem_matches(g, full_item_id: int) -> bool:
    cat_bits = _category(full_item_id)
    base_id = full_item_id & 0x0FFFFFFF
    g_prefix = g.gaitem_handle & 0xF0000000
    if cat_bits == _CAT_WEAPON:
        return (
            g_prefix == _PREFIX_WEAPON
            and (g.item_id & 0x0FFFFFFF) // 10000 == base_id // 10000
        )
    if cat_bits == _CAT_GEM:
        return g_prefix == _PREFIX_GEM and g.item_id in (base_id, full_item_id)
    return _category(g.item_id) == cat_bits and g.item_id == full_item_id


def _match_keys(handle: int, item_id: int) -> list[tuple[str, int]]:
    """Keys under which _match_index lists a live gaitem entry."""
    keys = [("id", item_id)]
    prefix = handle & 0xF0000000
    if prefix == _PREFIX_WEAPON:
        keys.append(("w", (item_id & 0x0FFFFFFF) // 10000))
    elif prefix == _PREFIX_GEM:
        keys.append(("g", item_id))
    return keys


def _wanted_keys(full_item_id: int) -> list[tuple[str, int]]:
    """Keys of the entries _gaitem_matches can accept for full_item_id."""
    cat_bits = _category(full_item_id)
    base_id = full_item_id & 0x0FFFFFFF
    if cat_bits == _CAT_WEAPON:
        return [("w", base_id // 10000)]
    if cat_bits == _CAT_GEM:
        return [("g", base_id), ("g", full_item_id)]
    return [("id", full_item_id)]


def _match_index(slot) -> dict[tuple[str, int], list[int]]:
    """Gaitem positions by _match_keys, ascending."""
    index: dict[tuple[str, int], list[int]] = {}
    for i, g in enumerate(slot.gaitem_map):
        if g.gaitem_handle != 0:
            for key in _match_keys(g.gaitem_handle, g.item_id):
                index.setdefault(key, []).append(i)
    return index


def _holds_handle(inventory, handle: int) -> bool:
    held = _batch_state("held", inventory, _held_handles)
    if held is not None:
        return held[handle] > 0
    return (
        _find_handle_slot(inventory.common_items, handle) != -1
        or _find_handle_slot(inventory.key_items, handle) != -1
    )


def _held_handles(inventory) -> Counter:
    return Counter(
        it.gaitem_handle
        for it in (*inventory.common_items, *inventory.key_items)
        if it.gaitem_handle != 0
    )


def _gaitem_last_empty(slot, slot_data_base: int) -> int | None:
    """Return absolute buffer offset of the last empty gaitem entry, or None."""
    i = _last_empty_gaitem(slot)
    return None if i == -1 else slot_data_base + slot.gaitem_offsets[i]


def _last_empty_gaitem(slot) -> int:
    """Index of the last gaitem entry with handle 0, or -1."""
    gaitem_map = slot.gaitem_map
    for i in range(len(gaitem_map) - 1, -1, -1):
        if gaitem_map[i].gaitem_handle == 0:
            return i
    return -1


# ---- inventory helpers ------------------------------------------------------


# Acquisition indices order the in-game Recent Items tab, compared unsigned
# once the save is reloaded. Each inventory has its own index space: a new
# item gets index 2 * acquisition_index_counter (u32) and the counter grows
# by 1. Writing an index into the counter doubles every later index; once
# 2 * counter wraps past 0xFFFFFFFF, new items sort below the older ones.
# Inventories past these limits are renumbered well before that wrap.
ACQ_INDEX_LIMIT = 0x80000000
ACQ_COUNTER_LIMIT = ACQ_INDEX_LIMIT // 2


def _acq_indices(inventory) -> list[int]:
    return [
        it.acquisition_index
        for it in (*inventory.common_items, *inventory.key_items)
        if it.gaitem_handle != 0
    ]


def _acq_state(inventory) -> list[int]:
    """[highest index below ACQ_INDEX_LIMIT or 0, indices at or past it]."""
    indices = _acq_indices(inventory)
    valid = [i for i in indices if i < ACQ_INDEX_LIMIT]
    return [max(valid, default=0), len(indices) - len(valid)]


def acq_indices_overflowed(inventory) -> bool:
    """True when an index or the counter is past the range the game can continue."""
    if inventory.acquisition_index_counter >= ACQ_COUNTER_LIMIT:
        return True
    state = _batch_state("acq", inventory, _acq_state)
    if state is not None:
        return state[1] > 0
    return any(i >= ACQ_INDEX_LIMIT for i in _acq_indices(inventory))


def renumber_acq_indices(inventory) -> None:
    """
    Reassign acquisition indices 2, 4, 6... in their current unsigned order and
    reset the counter to match, the spacing game-written saves use.
    """
    items = sorted(
        (
            it
            for it in (*inventory.common_items, *inventory.key_items)
            if it.gaitem_handle != 0
        ),
        key=lambda it: it.acquisition_index,
    )
    for n, it in enumerate(items, 1):
        it.acquisition_index = 2 * n
    inventory.acquisition_index_counter = len(items) + 1
    _drop_batch_state("acq", inventory)


def _next_acq_index(inventory) -> tuple[int, int]:
    """Return (index for a new item, counter after adding it) for one inventory."""
    state = _batch_state("acq", inventory, _acq_state)
    top = (state if state is not None else _acq_state(inventory))[0]
    counter = inventory.acquisition_index_counter
    if counter >= ACQ_COUNTER_LIMIT:
        counter = (top + 1) // 2
    # Game-written saves have 2 * counter == top + 1 or top + 2. A counter
    # inflated by older editor versions is not followed past top + 2.
    index = max(top + 1, min(2 * counter, top + 2))
    return index, max(counter + 1, index // 2 + 1)


def _first_empty_inv_slot(inventory) -> int:
    """Return index of first common_items slot with gaitem_handle == 0, or -1."""
    return _first_empty(inventory.common_items)


def _first_empty_key_slot(inventory) -> int:
    """Return index of first key_items slot with gaitem_handle == 0, or -1."""
    return _first_empty(inventory.key_items)


def _first_empty(items) -> int:
    state = _batch_state("list", items, _list_state)
    if state is not None:
        return state[0]
    for i, it in enumerate(items):
        if it.gaitem_handle == 0:
            return i
    return -1


def _occupied(items) -> int:
    state = _batch_state("list", items, _list_state)
    if state is not None:
        return state[1]
    return sum(1 for it in items if it.gaitem_handle != 0)


def _list_state(items) -> list[int]:
    """[first empty index or -1, occupied entries] of an item list."""
    handles = [it.gaitem_handle for it in items]
    first = handles.index(0) if 0 in handles else -1
    return [first, len(handles) - handles.count(0)]


def _find_handle_slot(item_list, handle: int) -> int:
    """Return index of the entry with the given gaitem_handle, or -1."""
    for i, it in enumerate(item_list):
        if it.gaitem_handle == handle:
            return i
    return -1


def _select_inventory(slot, location: str):
    if location == "held":
        return slot.inventory_held
    if location == "storage":
        return slot.inventory_storage_box
    raise ValueError(f"location must be 'held' or 'storage', got {location!r}")


# ---- binary patch helpers ---------------------------------------------------


# Slots whose inventory write is held back by deferred_inventory_patch.
_deferred: dict[tuple[int, int], tuple[Save, int, object]] | None = None

# Scan results kept for the length of a deferred batch, keyed by
# (kind, id(obj)) with obj itself to rule out a reused id:
#   "list"    item list -> [first empty index, occupied entries]
#   "acq"     inventory -> [highest valid acquisition index, overflowed ones]
#   "gaitem"  slot -> (live handle indices, highest index per generation)
#   "match"   slot -> gaitem positions by item id, see _match_keys
#   "held"    inventory -> Counter of the handles in its entries
# add_item, remove_item, insert_gaitem, _remove_gaitem and
# renumber_acq_indices keep them in step with every change, so each item of
# a batch costs a few lookups instead of scans over the 5120 gaitem entries
# and 2688 + 1920 inventory entries.
_batch: dict[tuple[str, int], tuple[object, object]] = {}


def _batch_state(kind: str, obj, build):
    """The kept state of obj, built by build(obj) on first use; None outside
    a deferred batch."""
    if _deferred is None:
        return None
    key = (kind, id(obj))
    hit = _batch.get(key)
    if hit is None or hit[0] is not obj:
        hit = (obj, build(obj))
        _batch[key] = hit
    return hit[1]


def _kept_state(kind: str, obj):
    """The kept state of obj if there is one, without building it."""
    hit = _batch.get((kind, id(obj)))
    return hit[1] if hit is not None and hit[0] is obj else None


def _drop_batch_state(kind: str, obj) -> None:
    _batch.pop((kind, id(obj)), None)


def _note_entry(inventory, items, index: int, entry) -> None:
    """Update the kept state after items[index] was filled with entry (an
    empty entry when it was cleared)."""
    if _deferred is None:
        return
    state = _kept_state("list", items)
    filled = entry.gaitem_handle != 0
    if state is not None:
        if filled:
            state[1] += 1
            if state[0] == index:
                state[0] = -1
                for i in range(index + 1, len(items)):
                    if items[i].gaitem_handle == 0:
                        state[0] = i
                        break
        else:
            state[1] -= 1
            if state[0] == -1 or index < state[0]:
                state[0] = index
    held = _kept_state("held", inventory)
    if held is not None and filled:
        held[entry.gaitem_handle] += 1
    acq = _kept_state("acq", inventory)
    if acq is not None and filled:
        if entry.acquisition_index >= ACQ_INDEX_LIMIT:
            acq[1] += 1
        else:
            acq[0] = max(acq[0], entry.acquisition_index)


def _note_cleared(inventory, old_entry) -> None:
    """Update the held handles and acquisition state after old_entry left
    inventory."""
    held = _kept_state("held", inventory)
    if held is not None:
        held[old_entry.gaitem_handle] -= 1
    acq = _kept_state("acq", inventory)
    if acq is None:
        return
    if old_entry.acquisition_index >= ACQ_INDEX_LIMIT:
        acq[1] -= 1
    elif old_entry.acquisition_index == acq[0]:
        _drop_batch_state("acq", inventory)


@contextmanager
def deferred_inventory_patch():
    """
    Hold back the inventory writes of add/remove/set_quantity calls and write
    each touched slot once on exit, also when the block raises.

    Re-serializing both inventories after every single item makes a batch of
    N items cost N full inventory writes. The gaitem map is still patched per
    item, so its shifts move the stale inventory bytes along with their
    offsets, and the single write at the end lands on the current offsets.
    """
    global _deferred
    if _deferred is not None:
        yield
        return
    _deferred = {}
    try:
        yield
    finally:
        pending, _deferred = _deferred, None
        _batch.clear()
        for save, slot_idx, slot in pending.values():
            _patch_slot(save, slot_idx, slot)


def _patch_slot(save: Save, slot_idx: int, slot) -> None:
    """
    Write modified inventory bytes directly into save._raw_data.

    Serializes only the affected Inventory structs and patches their exact byte
    ranges, leaving all other slot data untouched.
    """
    from io import BytesIO

    if _deferred is not None:
        _deferred[id(save), slot_idx] = (save, slot_idx, slot)
        return

    slot_data_base = save.slot_data_offset(slot_idx)

    if slot.inventory_held_offset:
        buf = BytesIO()
        slot.inventory_held.write(buf)
        data = buf.getvalue()
        abs_off = slot_data_base + slot.inventory_held_offset
        save._raw_data[abs_off : abs_off + len(data)] = data

    if slot.inventory_storage_offset:
        buf = BytesIO()
        slot.inventory_storage_box.write(buf)
        data = buf.getvalue()
        abs_off = slot_data_base + slot.inventory_storage_offset
        save._raw_data[abs_off : abs_off + len(data)] = data


def _move_within(buf: bytearray, src: int, dst: int, size: int) -> None:
    """Copy buf[src:src + size] to dst, the ranges may overlap: one memmove
    instead of a temporary copy of a region up to the slot size."""
    if size <= 0:
        return
    if min(src, dst) < 0 or max(src, dst) + size > len(buf):
        raise ValueError("move outside the buffer")
    view = (ctypes.c_char * len(buf)).from_buffer(buf)
    try:
        ctypes.memmove(ctypes.addressof(view) + dst, ctypes.addressof(view) + src, size)
    finally:
        # The export blocks resizing buf until it is gone
        del view


def _patch_slot_with_gaitem_insert(
    save: Save,
    slot_idx: int,
    slot,
    gaitem_idx: int,
    new_gaitem_bytes: bytes,
    old_gaitem_size: int,
) -> int:
    """
    Insert/replace a gaitem entry in the binary slot data.

    Returns the net byte shift applied to everything after the gaitem region
    (inventory, event flags, etc.) so the caller can update in-memory offsets.

    delta == 0: direct overwrite. Net shift = 0.

    delta > 0 (expand, e.g. empty 8 -> armor 16 or weapon 21):
        1. INSERT new entry at entry_abs.
        2. Delete 8 bytes at last_ga_empty (shifted position after step 1).
        3. Trim (new_size - 8) bytes from slot end.
        Net shift = new_size - 8.

    delta < 0 (shrink, e.g. weapon 21 -> empty 8):
        1. INSERT small entry at entry_abs.
        2. Delete old large entry.
        3. Append abs(delta) zeros at slot end.
        Net shift = -(old_size - new_size).
    """
    slot_data_base = save.slot_data_offset(slot_idx)
    entry_abs_off = slot_data_base + slot.gaitem_offsets[gaitem_idx]
    new_size = len(new_gaitem_bytes)
    delta = new_size - old_gaitem_size

    if delta == 0:
        save._raw_data[entry_abs_off : entry_abs_off + new_size] = new_gaitem_bytes
        return 0

    if delta > 0:
        trim = delta

        # The trim removes bytes from the region after PlayerGameDataHash
        # (slot.rest). That region is stale serialization buffer the game
        # never parses (leftover asset names, repeated patterns from older
        # writes), so cutting into it is safe. Cutting past it is not.
        from io import BytesIO

        tail = BytesIO()
        slot.dlc.write(tail)
        slot.player_data_hash.write(tail)
        hash_end_abs = slot.dlc_offset + len(tail.getvalue())
        if slot_data_base + SLOT_DATA_SIZE - hash_end_abs < trim:
            raise ValueError(f"slot {slot_idx} has no room left for this item")

        last_empty_abs = _gaitem_last_empty(slot, slot_data_base)

        if last_empty_abs == entry_abs_off:
            # Insert before the last empty entry, delete that entry, trim the
            # slot end: the entry's 8 bytes become the new entry and the rest
            # of the slot moves back by trim, in one move inside the buffer.
            slot_end = slot_data_base + SLOT_DATA_SIZE
            _move_within(
                save._raw_data,
                entry_abs_off + 8,
                entry_abs_off + new_size,
                slot_end - trim - (entry_abs_off + 8),
            )
            save._raw_data[entry_abs_off : entry_abs_off + new_size] = new_gaitem_bytes
            return new_size - 8

        # Operate on a slot-local copy: the net size change within the slot
        # is zero, so writing it back as a same-length slice avoids shifting
        # every later slot in the file three times per item.
        work = save._raw_data[slot_data_base : slot_data_base + SLOT_DATA_SIZE]
        entry_rel = entry_abs_off - slot_data_base

        work[entry_rel:entry_rel] = new_gaitem_bytes

        if last_empty_abs is not None:
            shifted = last_empty_abs - slot_data_base + new_size
            del work[shifted : shifted + 8]
        else:
            inv_shifted = slot.inventory_held_offset + new_size
            del work[inv_shifted - 8 : inv_shifted]

        if trim > 0:
            current_end = SLOT_DATA_SIZE + new_size - 8
            del work[current_end - trim : current_end]

        save._raw_data[slot_data_base : slot_data_base + SLOT_DATA_SIZE] = work
        return new_size - 8

    else:
        abs_delta = -delta
        work = save._raw_data[slot_data_base : slot_data_base + SLOT_DATA_SIZE]
        entry_rel = entry_abs_off - slot_data_base
        work[entry_rel:entry_rel] = new_gaitem_bytes
        del work[entry_rel + new_size : entry_rel + new_size + old_gaitem_size]
        slot_end = SLOT_DATA_SIZE - abs_delta
        work[slot_end:slot_end] = bytes(abs_delta)
        save._raw_data[slot_data_base : slot_data_base + SLOT_DATA_SIZE] = work
        return -abs_delta


# ---- gaitem construction ----------------------------------------------------


def _make_gaitem(full_item_id: int, handle: int, upgrade: int = 0):
    """
    Create a Gaitem struct for weapons, armor, or gems.

    Weapons: item_id = base_id + upgrade (no category bits, cat = 0x00).
    Armor:   item_id = full_item_id (0x10000000 | base, fits in int32).
    Gems:    item_id = base_id only (0x80000000 bit NOT stored; derived from 0xC0 handle).
    """
    from er_save_manager.parser.er_types import Gaitem

    cat = _category(full_item_id)
    base_id = full_item_id & 0x0FFFFFFF
    g = Gaitem()
    g.gaitem_handle = handle

    if cat == _CAT_WEAPON:
        g.item_id = base_id + upgrade
    elif cat == _CAT_GEM:
        g.item_id = base_id
    else:
        g.item_id = full_item_id  # armor

    if cat in (_CAT_WEAPON, _CAT_ARMOR):
        g.unk0x10 = 0
        g.unk0x14 = 0
        if cat == _CAT_WEAPON:
            g.gem_gaitem_handle = 0
            g.unk0x1c = 0

    return g


# ---- core gaitem operations -------------------------------------------------


# Every tracked offset of a section that lies after the gaitem map. A gaitem
# resize moves all of them by the same amount; any offset missing here goes
# stale and later writes through it land misaligned.
_POST_GAITEM_OFFSETS = (
    "player_game_data_offset",
    "equipped_items_equip_index_offset",
    "active_weapon_slots_and_arm_style_offset",
    "equipped_items_item_id_offset",
    "equipped_items_gaitem_handle_offset",
    "inventory_held_offset",
    "equipped_spells_offset",
    "equipped_items_offset",
    "equipped_gestures_offset",
    "equipped_armaments_and_items_offset",
    "equipped_physics_offset",
    "face_data_offset",
    "inventory_storage_offset",
    "gestures_offset",
    "horse_offset",
    "blood_stain_offset",
    "acquired_projectiles_offset",
    "menu_profile_save_load_offset",
    "event_flags_offset",
    "coordinates_offset",
    "net_man_offset",
    "weather_offset",
    "time_offset",
    "steamid_offset",
    "dlc_offset",
    "player_data_hash_offset",
)


def _shift_slot_offsets(slot, net_shift: int) -> None:
    """Move every post-gaitem section offset by net_shift bytes."""
    if net_shift == 0:
        return
    for name in _POST_GAITEM_OFFSETS:
        setattr(slot, name, getattr(slot, name) + net_shift)


def insert_gaitem(
    save: Save,
    slot_idx: int,
    full_item_id: int,
    upgrade: int = 0,
    gem_handle: int = 0,
) -> tuple[int, int]:
    """
    Insert a gaitem entry into the slot's gaitem map without touching inventory.

    Used for AoW gems (which exist only in the gaitem map) and as the first
    step of add_item for weapons and armor.

    Args:
        save: Parsed Save instance.
        slot_idx: Character slot index 0-9.
        full_item_id: Full item id with category bits.
        upgrade: Upgrade level for weapons (0 for others).
        gem_handle: Ash of War handle to link to a weapon gaitem.

    Returns:
        (gaitem_handle, net_shift) - handle assigned to the new entry, and the
        net byte shift applied to everything after the gaitem region.

    Raises:
        ValueError: Category has no gaitem, map is full.
    """
    from io import BytesIO

    if not _needs_gaitem(full_item_id):
        raise ValueError(f"item 0x{full_item_id:08X} does not use a gaitem entry")

    slot = save.character_slots[slot_idx]
    if slot.is_empty():
        raise ValueError(f"slot {slot_idx} is empty")

    prefix = _gaitem_prefix(full_item_id)
    handle = _next_gaitem_handle(slot, prefix)

    empty_g = _find_empty_gaitem_slot(slot, prefix)
    if empty_g == -1:
        raise ValueError("gaitem map is full")

    new_gaitem = _make_gaitem(full_item_id, handle, upgrade)

    if _category(full_item_id) == _CAT_WEAPON and gem_handle:
        new_gaitem.gem_gaitem_handle = (
            gem_handle - 0x100000000 if gem_handle >= 0x80000000 else gem_handle
        )

    buf = BytesIO()
    new_gaitem.write(buf)
    new_gaitem_bytes = buf.getvalue()
    gaitem_size = len(new_gaitem_bytes)
    size_delta = gaitem_size - 8

    # Patch the binary before updating gaitem_map: the patch locates the
    # last empty entry from the map, which must still reflect the original
    # binary layout.
    net_shift = _patch_slot_with_gaitem_insert(
        save, slot_idx, slot, empty_g, new_gaitem_bytes, old_gaitem_size=8
    )
    slot.gaitem_map[empty_g] = new_gaitem

    # Offsets grow with the index: the entries after empty_g are the ones
    # behind the inserted bytes
    offsets = slot.gaitem_offsets
    for i in range(empty_g + 1, len(offsets)):
        offsets[i] += size_delta

    index = _kept_state("match", slot)
    if index is not None:
        for key in _match_keys(handle, new_gaitem.item_id):
            bisect.insort(index.setdefault(key, []), empty_g)

    state = _kept_state("gaitem", slot)
    if state is not None:
        used, by_gen = state
        index, gen = handle & 0xFFFF, (handle >> 16) & 0xFF
        used.add(index)
        by_gen[gen] = max(by_gen.get(gen, -1), index)

    _shift_slot_offsets(slot, net_shift)

    return handle, net_shift


def _remove_gaitem(save: Save, slot_idx: int, slot, gaitem_idx: int) -> int:
    """
    Remove a gaitem entry from the slot, replacing it with an empty 8-byte slot.

    Returns the net byte shift (negative = gaitem region shrank).
    """
    from io import BytesIO

    from er_save_manager.parser.er_types import Gaitem

    old_gaitem_size = slot.gaitem_map[gaitem_idx].get_size()
    gaitem_size_delta = 8 - old_gaitem_size

    # The game writes empty entries as handle 0, item id 0xFFFFFFFF.
    empty_gaitem = Gaitem(item_id=0xFFFFFFFF)
    buf = BytesIO()
    empty_gaitem.write(buf)
    empty_bytes = buf.getvalue()

    old = slot.gaitem_map[gaitem_idx]
    index = _kept_state("match", slot)
    if index is not None and old.gaitem_handle != 0:
        try:
            for key in _match_keys(old.gaitem_handle, old.item_id):
                index[key].remove(gaitem_idx)
        except (KeyError, ValueError):
            # Out of step: built again from the map on the next lookup
            _drop_batch_state("match", slot)
    slot.gaitem_map[gaitem_idx] = empty_gaitem
    # Built again on the next use; a removal can lower a generation's top
    _drop_batch_state("gaitem", slot)

    net_shift = _patch_slot_with_gaitem_insert(
        save,
        slot_idx,
        slot,
        gaitem_idx,
        empty_bytes,
        old_gaitem_size=old_gaitem_size,
    )

    if gaitem_size_delta != 0:
        for i in range(gaitem_idx + 1, len(slot.gaitem_offsets)):
            slot.gaitem_offsets[i] += gaitem_size_delta
        _shift_slot_offsets(slot, net_shift)

    return net_shift


def _update_inv_counters(
    inventory, acq_counter: int, inv_slot: int, is_key: bool
) -> None:
    """
    Update item counts and index counters after adding an inventory entry.

    Item counts are the number of occupied entries, so they never exceed the
    array capacity even when the save already had a drifted count.

    equip_index_counter is a high-water mark of entry indices. Key items use
    indices 0..len(key_items)-1, common items follow at len(key_items) + slot.
    Game-written saves never exceed len(key_items) + len(common_items) - 1
    (held 3071, storage 2047); a counter past that crashes the game on load.
    """
    inventory.common_item_count = _occupied(inventory.common_items)
    inventory.key_item_count = _occupied(inventory.key_items)
    index = inv_slot if is_key else len(inventory.key_items) + inv_slot
    top = len(inventory.key_items) + len(inventory.common_items) - 1
    inventory.equip_index_counter = min(max(inventory.equip_index_counter, index), top)
    inventory.acquisition_index_counter = acq_counter


# ---- public API -------------------------------------------------------------


def _require_gaitem_room_for_aow(slot) -> None:
    """Raise ValueError unless the gaitem map has room for an Ash of War entry
    and the weapon entry that links to it."""
    if _find_empty_gaitem_slot(slot, _PREFIX_GEM) == -1:
        raise ValueError("gaitem map has no free Ash of War entry")
    if sum(1 for g in slot.gaitem_map if g.gaitem_handle == 0) < 2:
        raise ValueError("gaitem map has no room for the weapon and its Ash of War")


def _remove_gaitem_by_handle(save: Save, slot_idx: int, handle: int) -> None:
    slot = save.character_slots[slot_idx]
    for i, g in enumerate(slot.gaitem_map):
        if g.gaitem_handle == handle:
            _remove_gaitem(save, slot_idx, slot, i)
            return


def add_item(
    save: Save,
    slot_idx: int,
    full_item_id: int,
    quantity: int,
    location: str = "held",
    upgrade: int = 0,
    gem_full_id: int = 0,
    reinforcement: str = "standard",
    convergence: bool = False,
) -> dict:
    """
    Add an item to the character's inventory.

    Args:
        save: Parsed Save instance.
        slot_idx: Character slot index 0-9.
        full_item_id: Full item id including category bits.
        quantity: Stack size (use 1 for weapons/armor/talismans/gems).
        location: "held" or "storage".
        upgrade: Upgrade level. Validated against reinforcement type.
        gem_full_id: Full id of an Ash of War to attach to a weapon. The gem
                     is added to the gaitem map only (no inventory entry).
        reinforcement: "standard", "somber", or "ash" - determines upgrade cap.
        convergence: When True, standard and somber upgrade caps are both 15.

    Returns:
        Dict with keys: gaitem_handle, full_item_id, quantity, acquisition_index,
        inventory_slot, location, new_common_item_count.

    Raises:
        ValueError: Unknown category, invalid upgrade, item already present,
                    gaitem map full, inventory full, or the Ash of War cannot
                    be added (nothing is written then).
    """
    from er_save_manager.parser.equipment import InventoryItem

    cat = _category(full_item_id)
    if cat not in (_CAT_WEAPON, _CAT_ARMOR, _CAT_TALISMAN, _CAT_GOODS, _CAT_GEM):
        raise ValueError(
            f"unknown item category 0x{cat:08X} for item 0x{full_item_id:08X}"
        )

    if cat == _CAT_WEAPON and upgrade:
        upgrade = validate_upgrade(upgrade, reinforcement, convergence)

    # Reject a full inventory before touching the gaitem map, otherwise the
    # gaitem (and AoW) entries inserted below are left with no owner.
    if _needs_gaitem(full_item_id) and not _is_key_item(full_item_id):
        pre_slot = save.character_slots[slot_idx]
        if not pre_slot.is_empty():
            candidates = [_select_inventory(pre_slot, location)]
            if location == "held":
                candidates.append(pre_slot.inventory_storage_box)
            if all(_first_empty_inv_slot(inv) == -1 for inv in candidates):
                raise ValueError(
                    "both held and storage inventories are full"
                    if location == "held"
                    else "storage inventory is full"
                )

    # AoW: insert gem into gaitem map only (no inventory entry needed).
    gem_handle = 0
    if cat == _CAT_WEAPON and gem_full_id:
        if _category(gem_full_id) != _CAT_GEM:
            raise ValueError(f"0x{gem_full_id:08X} is not an Ash of War id")
        _require_gaitem_room_for_aow(save.character_slots[slot_idx])
        gem_handle, _ = insert_gaitem(save, slot_idx, gem_full_id)

    slot = save.character_slots[slot_idx]
    if slot.is_empty():
        raise ValueError(f"slot {slot_idx} is empty")

    inventory = _select_inventory(slot, location)

    handle = None
    gaitem_slot = None

    if _needs_gaitem(full_item_id):
        try:
            handle, _ = insert_gaitem(save, slot_idx, full_item_id, upgrade, gem_handle)
        except Exception:
            if gem_handle:
                _remove_gaitem_by_handle(save, slot_idx, gem_handle)
            raise
        # Re-read slot after insert_gaitem updated offsets
        slot = save.character_slots[slot_idx]
        inventory = _select_inventory(slot, location)
        # Locate the gaitem slot created by insert_gaitem
        gaitem_slot = next(
            (i for i, g in enumerate(slot.gaitem_map) if g.gaitem_handle == handle),
            None,
        )
    else:
        handle = _direct_handle(full_item_id)

    # Reject if already in inventory (talismans allow duplicates)
    if cat != _CAT_TALISMAN:
        item_list = (
            inventory.key_items
            if _is_key_item(full_item_id)
            else inventory.common_items
        )
        for it in item_list:
            if it.gaitem_handle == handle and it.quantity > 0:
                raise ValueError(
                    f"item 0x{full_item_id:08X} already present (handle 0x{handle:08X})"
                )

    is_key = _is_key_item(full_item_id)
    if is_key:
        inv_slot = _first_empty_key_slot(inventory)
        if inv_slot == -1:
            raise ValueError(f"key_items inventory is full in {location}")
    else:
        inv_slot = _first_empty_inv_slot(inventory)
        if inv_slot == -1:
            if location == "held":
                # Held inventory full - fall back to storage
                location = "storage"
                inventory = _select_inventory(slot, location)
                inv_slot = _first_empty_inv_slot(inventory)
                if inv_slot == -1:
                    raise ValueError("both held and storage inventories are full")
            else:
                raise ValueError("storage inventory is full")

    if acq_indices_overflowed(inventory):
        renumber_acq_indices(inventory)
    acq_idx, acq_counter = _next_acq_index(inventory)

    entry = InventoryItem()
    entry.gaitem_handle = handle
    entry.quantity = quantity
    entry.acquisition_index = acq_idx

    items = inventory.key_items if is_key else inventory.common_items
    items[inv_slot] = entry
    _note_entry(inventory, items, inv_slot, entry)
    _update_inv_counters(inventory, acq_counter, inv_slot, is_key)

    _patch_slot(save, slot_idx, slot)

    return {
        "gaitem_handle": handle,
        "full_item_id": full_item_id,
        "quantity": quantity,
        "acquisition_index": acq_idx,
        "inventory_slot": inv_slot,
        "location": location,
        "new_common_item_count": inventory.common_item_count,
        **({"gaitem_slot": gaitem_slot} if gaitem_slot is not None else {}),
    }


def remove_item(
    save: Save,
    slot_idx: int,
    full_item_id: int,
    location: str = "held",
) -> dict:
    """
    Remove an item from the inventory.

    Zeros the inventory slot, decrements common_item_count, and for gaitem
    items also removes the gaitem map entry.

    Returns:
        Dict with keys: gaitem_handle, full_item_id, inventory_slot, location,
        old_quantity, new_common_item_count.
    """
    from er_save_manager.parser.equipment import InventoryItem

    cat = _category(full_item_id)
    if cat not in (_CAT_WEAPON, _CAT_ARMOR, _CAT_TALISMAN, _CAT_GOODS, _CAT_GEM):
        raise ValueError(
            f"unknown item category 0x{cat:08X} for item 0x{full_item_id:08X}"
        )

    slot = save.character_slots[slot_idx]
    if slot.is_empty():
        raise ValueError(f"slot {slot_idx} is empty")

    inventory = _select_inventory(slot, location)

    if _needs_gaitem(full_item_id):
        gaitem_idx, g = _find_gaitem_by_item(slot, full_item_id, inventory=inventory)
        if gaitem_idx == -1:
            raise ValueError(
                f"item 0x{full_item_id:08X} not found in gaitem map for {location!r} inventory"
            )
        handle = g.gaitem_handle
    else:
        handle = _direct_handle(full_item_id)
        gaitem_idx = -1

    # _is_key_item classifies by display category (KeyItems.csv), which does
    # not always match the raw list the item is actually stored in. Search
    # the expected list first, then fall back to the other list.
    is_key = _is_key_item(full_item_id)
    item_list = inventory.key_items if is_key else inventory.common_items
    inv_slot = _find_handle_slot(item_list, handle)
    if inv_slot == -1:
        other_list = inventory.common_items if is_key else inventory.key_items
        other_slot = _find_handle_slot(other_list, handle)
        if other_slot != -1:
            is_key = not is_key
            item_list = other_list
            inv_slot = other_slot

    if inv_slot == -1:
        raise ValueError(
            f"item 0x{full_item_id:08X} not found in {location!r} inventory "
            f"(handle 0x{handle:08X})"
        )
    old_qty = item_list[inv_slot].quantity

    if _deferred is not None:
        _note_cleared(inventory, item_list[inv_slot])
    item_list[inv_slot] = InventoryItem()
    _note_entry(inventory, item_list, inv_slot, item_list[inv_slot])
    if is_key:
        inventory.key_item_count = max(0, inventory.key_item_count - 1)
    else:
        inventory.common_item_count = max(0, inventory.common_item_count - 1)

    if gaitem_idx != -1:
        _remove_gaitem(save, slot_idx, slot, gaitem_idx)
        # Re-read slot after _remove_gaitem updated offsets
        slot = save.character_slots[slot_idx]
        inventory = _select_inventory(slot, location)

    _patch_slot(save, slot_idx, slot)

    return {
        "gaitem_handle": handle,
        "full_item_id": full_item_id,
        "inventory_slot": inv_slot,
        "location": location,
        "old_quantity": old_qty,
        "new_common_item_count": inventory.common_item_count,
    }


def set_quantity(
    save: Save,
    slot_idx: int,
    full_item_id: int,
    quantity: int,
    location: str = "held",
) -> dict:
    """
    Set the stack quantity of an existing inventory entry.

    Only meaningful for stackable items (goods/spells).

    Returns:
        Dict with keys: gaitem_handle, full_item_id, inventory_slot, location,
        old_quantity, new_quantity.
    """
    if quantity < 1:
        raise ValueError(f"quantity must be >= 1, got {quantity}")

    cat = _category(full_item_id)
    if cat not in (_CAT_WEAPON, _CAT_ARMOR, _CAT_TALISMAN, _CAT_GOODS, _CAT_GEM):
        raise ValueError(
            f"unknown item category 0x{cat:08X} for item 0x{full_item_id:08X}"
        )

    slot = save.character_slots[slot_idx]
    if slot.is_empty():
        raise ValueError(f"slot {slot_idx} is empty")

    inventory = _select_inventory(slot, location)

    if _needs_gaitem(full_item_id):
        _, g = _find_gaitem_by_item(slot, full_item_id, inventory=inventory)
        if g is None:
            raise ValueError(
                f"item 0x{full_item_id:08X} not found in gaitem map for {location!r} inventory"
            )
        handle = g.gaitem_handle
    else:
        handle = _direct_handle(full_item_id)

    # _is_key_item classifies by display category (KeyItems.csv), which does
    # not always match the raw list the item is actually stored in. Search
    # the expected list first, then fall back to the other list.
    is_key = _is_key_item(full_item_id)
    item_list = inventory.key_items if is_key else inventory.common_items
    inv_slot = _find_handle_slot(item_list, handle)
    if inv_slot == -1:
        other_list = inventory.common_items if is_key else inventory.key_items
        other_slot = _find_handle_slot(other_list, handle)
        if other_slot != -1:
            item_list = other_list
            inv_slot = other_slot

    if inv_slot == -1:
        raise ValueError(
            f"item 0x{full_item_id:08X} not found in {location!r} inventory "
            f"(handle 0x{handle:08X})"
        )
    old_qty = item_list[inv_slot].quantity

    item_list[inv_slot].quantity = quantity
    _patch_slot(save, slot_idx, slot)

    return {
        "gaitem_handle": handle,
        "full_item_id": full_item_id,
        "inventory_slot": inv_slot,
        "location": location,
        "old_quantity": old_qty,
        "new_quantity": quantity,
    }
