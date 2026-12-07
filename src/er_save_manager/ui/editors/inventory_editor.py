"""
Inventory Editor - add, remove, and set quantities using inventory_ops.
"""

from __future__ import annotations

import contextlib
import functools
import json
import math
import re
import time
import tkinter as tk
from pathlib import Path
from tkinter import ttk

import customtkinter as ctk

from er_save_manager.data.convergence_items import is_seamless_save
from er_save_manager.data.item_database import common_affinities
from er_save_manager.parser.inventory_ops import (
    _first_empty_inv_slot,
    deferred_inventory_patch,
    owns_item,
)
from er_save_manager.ui import palette
from er_save_manager.ui.dialogs.opt_out_warning import confirm_warning
from er_save_manager.ui.messagebox import CTkMessageBox
from er_save_manager.ui.popups import reopenable
from er_save_manager.ui.toast import notify, show_toast
from er_save_manager.ui.utils import (
    bind_mousewheel,
    center_window,
    patch_combo_scroll,
    pick_file,
    raise_after_ctk_refocus,
    raise_existing_window,
)

_CAT_WEAPON = 0x00000000
# Spirit ash upgrade levels are +0 to +10.
_ASH_UPGRADE_CAP = 10
_DELETE_COLOR = ("#dc2626", "#b91c1c")


def _bump_matchmaking_level(
    save_file, slot_idx: int, full_item_id: int, upgrade: int, reinforcement: str
) -> None:
    """
    Raise matchmaking_weapon_level on the character if the spawned weapon's
    mm level exceeds the currently stored value.

    Only weapons with upgrade > 0 can change the floor. Writes directly to
    raw save data using the tracked player_game_data_offset.
    """
    if (full_item_id & 0xF0000000) != _CAT_WEAPON or upgrade <= 0:
        return

    from io import BytesIO

    from er_save_manager.editors.matchmaking_utils import somber_to_mm

    new_mm = somber_to_mm(upgrade) if reinforcement == "somber" else upgrade

    slot = save_file.characters[slot_idx]
    char = slot.player_game_data
    if new_mm <= char.matchmaking_weapon_level:
        return

    char.matchmaking_weapon_level = new_mm

    if not (
        hasattr(slot, "player_game_data_offset") and slot.player_game_data_offset >= 0
    ):
        return

    buf = BytesIO()
    char.write(buf)
    data = buf.getvalue()
    off = slot.player_game_data_offset
    save_file._raw_data[off : off + len(data)] = data


def _center_over(window, parent, w=None, h=None, *, top=False) -> None:
    """Center window over parent. Pass w/h explicitly to avoid pre-map size queries."""
    center_window(window, w, h, parent=parent, align_top=top)


def _ask_value(title: str, text: str, parent, initial: str = "") -> str | None:
    """Centered modal single-line input dialog, prefilled with initial."""
    from er_save_manager.ui import dialog_style as ds

    return ds.ask_string(parent, title, text, initial, font=ds.FONT)


def style_add_buttons(add_btn, batch_btn, loadout_mode: bool) -> None:
    """Label and color the Add / Batch Add buttons for the current mode.

    In Loadout Mode both use the loadout color (Catppuccin Sky); otherwise
    Add uses the theme purple and Batch Add the bright blue.
    """
    if loadout_mode:
        fill, hover, text = palette.SKY, palette.SKY_HOVER, palette.ON_SKY
        add_btn.configure(
            text="Add to Loadout", fg_color=fill, hover_color=hover, text_color=text
        )
        batch_btn.configure(
            text="Batch Add to Loadout",
            fg_color=fill,
            hover_color=hover,
            text_color=text,
        )
        return
    theme = ctk.ThemeManager.theme["CTkButton"]
    add_btn.configure(
        text="Add Item",
        fg_color=theme["fg_color"],
        hover_color=theme["hover_color"],
        text_color=theme["text_color"],
    )
    batch_btn.configure(
        text="Batch Add Category",
        fg_color=palette.BLUE,
        hover_color=palette.BLUE_HOVER,
        text_color=palette.ON_BLUE,
    )


# ---- loadout storage --------------------------------------------------------


def _loadout_db_path() -> Path:
    from er_save_manager.ui.settings import get_loadouts_path

    return get_loadouts_path()


def _loadout_draft_path() -> Path:
    """The working loadout while no saved loadout is open, kept next to
    loadouts.json so items added in Loadout Mode survive a restart."""
    return _loadout_db_path().with_name("loadout_draft.json")


def _read_json(path: Path, expected: type):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return expected()
    return data if isinstance(data, expected) else expected()


def _write_json(path: Path, data) -> None:
    """Write via a temp file and atomic replace, so a crash mid-write never
    leaves a truncated loadouts file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)
    tmp.replace(path)


def read_loadouts() -> dict:
    """Saved loadouts by name, from loadouts.json."""
    return _read_json(_loadout_db_path(), dict)


def write_loadouts(loadouts: dict) -> None:
    _write_json(_loadout_db_path(), loadouts)


INVENTORY_SORT_MODES = ["Default", "Name A-Z", "Name Z-A", "Qty \u2193", "Qty \u2191"]


def inventory_sort_key(text: str) -> tuple[str, int]:
    """Return (lowercase name, quantity) parsed from an inventory row label."""
    name = re.sub(r"^\s*\[[HS]K?\]\s*", "", text.split("|")[0]).strip()
    name = re.sub(r"\s*\+\d+$", "", name).strip()
    qty_m = re.search(r"Qty:\s*(\d+)", text)
    return name.lower(), int(qty_m.group(1)) if qty_m else 0


def sort_inventory_rows(rows: list, mode: str) -> list:
    """Sort inventory row tuples by display label. Returns rows unchanged for Default."""
    if mode not in INVENTORY_SORT_MODES or mode == "Default":
        return list(rows)
    if "Qty" in mode:
        return sorted(
            rows,
            key=lambda r: inventory_sort_key(r[0])[1],
            reverse=(mode == "Qty \u2193"),
        )
    return sorted(
        rows, key=lambda r: inventory_sort_key(r[0])[0], reverse=(mode == "Name Z-A")
    )


def _decode_inv_item(inv_item, gaitem_map: dict) -> tuple[int, int]:
    """
    Return (full_item_id, upgrade_level) for an inventory item.

    For gaitem items (weapons/armor/gems) the full_id is read from the gaitem
    entry. For direct-handle items (goods/talismans, 0xB0 prefix) the full_id
    is reconstructed from the handle's lower 24 bits.
    """
    handle = inv_item.gaitem_handle
    gaitem = gaitem_map.get(handle)
    if gaitem:
        prefix = gaitem.gaitem_handle & 0xF0000000
        if prefix == 0x80000000:
            # Weapon: item_id = base_id + upgrade, no category bits (0x00 = weapon)
            upgrade = gaitem.item_id % 100
            return (gaitem.item_id // 100) * 100, upgrade
        # Armor (0x90) and gem/AoW (0xC0): item_id already carries category bits
        return gaitem.item_id, 0

    # Direct handle: 0xA0 prefix = talisman (game-native encoding)
    if handle & 0xF0000000 == 0xA0000000:
        return 0x20000000 | (handle & 0x00FFFFFF), 0

    # Direct handle: 0xB0 prefix encodes goods or talismans (inventory_ops encoding)
    if handle & 0xF0000000 == 0xB0000000:
        base = handle & 0x00FFFFFF
        return 0x40000000 | base, 0  # treat as goods; name lookup will clarify

    return handle, 0


def _item_name(
    full_item_id: int, upgrade: int = 0, is_convergence: bool = False
) -> str:
    """Look up item name, falling back to talisman category on goods miss."""
    from er_save_manager.data.item_database import get_item_database, get_item_name

    name = get_item_name(full_item_id, upgrade, is_convergence)
    if name.startswith("Unknown") and (full_item_id & 0xF0000000) == 0x40000000:
        # B0 handles cannot distinguish goods from talismans; try talisman category
        alt = 0x20000000 | (full_item_id & 0x0FFFFFFF)
        alt_name = get_item_database().get_item_by_id(alt, is_convergence)
        if alt_name:
            return alt_name.name
    return name


_ROW_RE = re.compile(
    r"^\s*\[(?P<tag>[HS]K?)\]\s*(?P<name>.*?)\s*\|\s*Qty:\s*(?P<qty>\d+)(?P<rest>.*)$"
)


def _parse_whole(text, field: str) -> int:
    """Parse a whole number typed into a field; ValueError names the field."""
    text = str(text).strip()
    if not re.fullmatch(r"[+-]?\d+", text):
        raise ValueError(f"{field} must be a whole number, got '{text}'.")
    return int(text)


def _list_lines(lines: list[str], limit: int = 10) -> str:
    text = "\n".join(lines[:limit])
    if len(lines) > limit:
        text += f"\n...and {len(lines) - limit} more."
    return text


def _equipped_handles(slot) -> set[int]:
    """Handles of everything the character has equipped: arms, ammo, armor,
    talismans, quick items, pouch and the Great Rune."""
    from dataclasses import fields

    handles: set[int] = set()
    equip = getattr(slot, "equipped_items_gaitem_handle", None)
    if equip is not None:
        handles.update(getattr(equip, f.name) for f in fields(equip))
    items = getattr(slot, "equipped_items", None)
    if items is not None:
        handles.update(e.gaitem_handle for e in items.quick_items)
        handles.update(e.gaitem_handle for e in items.pouch_items)
        handles.add(items.great_rune)
    handles.difference_update({0, 0xFFFFFFFF})
    return handles


_UNEQUIP_NOTE = (
    "Removing an equipped item without unequipping it leaves its equipment "
    "slot pointing at nothing, which the game shows as a broken look."
)
_NO_PLACEHOLDER = (
    "cannot be unequipped here: no Unarmed entry, or no held inventory room "
    "for a bare armor entry. Unequip it in game first"
)


def _unequip_blocked(slot, handles: set[int]) -> set[int]:
    """Handles among handles that equip_ops.unequip() would leave equipped."""
    from er_save_manager.parser.equip_ops import blocked

    return blocked(slot, handles)


def _inventory_columns(text: str, location: str) -> tuple[str, str, str]:
    """(location, item, qty) table cells from an inventory row label."""
    m = _ROW_RE.match(text)
    if m is None:
        return location.capitalize(), text.strip(), ""
    where = location.capitalize() + (" (key)" if m["tag"].endswith("K") else "")
    # rest holds the "  |  ID: ..." suffix when item IDs are shown
    item = m["name"] + m["rest"].replace("  |  ", "  ")
    return where, item, m["qty"]


def _item_id_label(full_id: int) -> str:
    """Row suffix with the full item ID and the base ID (param row ID)."""
    return f"  |  ID: 0x{full_id:08X} ({full_id & 0x0FFFFFFF})"


def _weapon_upgrade_cap(item, reinforcement: str, is_cnv: bool) -> int:
    """Max upgrade level for a weapon, honoring per-item overrides and Convergence caps."""
    explicit_cap = getattr(item, "max_upgrade", -1) if item else -1
    if explicit_cap >= 0:
        return explicit_cap
    if is_cnv and reinforcement in ("standard", "somber"):
        return 15
    return 25 if reinforcement == "standard" else 10


# ---- item event flag side-effects -------------------------------------------

# Maps goods base item ID to the event flag(s) that must be set/cleared with it.
# Crafting Kit also needs flag 60120 (Crafting Unlocked) in addition to its own.
_ITEM_EVENT_FLAGS: dict[int, list[int]] = {
    # Spirit Calling Bell
    8158: [60110],
    # Crafting Kit
    8500: [60120],
    # Whetstone Knife
    8590: [60130],
    # Whetblades
    8970: [65610, 65620, 65630],  # Iron: Heavy, Keen, Quality
    8971: [65640, 65650],  # Red-Hot: Fire, Flame Art
    8972: [65660, 65670],  # Sanctified: Lightning, Sacred
    8973: [65680, 65690],  # Glintstone: Magic, Frost
    8974: [65700, 65710, 65720],  # Black: Poison, Blood, Occult
    # Misc single-pickup key items
    1051: [60010],  # Flask of Cerulean Tears
    251: [60020],  # Flask of Wondrous Physick
    130: [60100],  # Spectral Steed Whistle
    8163: [60140],  # Tailoring Tools
    8188: [60150],  # Golden Tailoring Tools
    106: [60210],  # Tarnished's Wizened Finger
    100: [60220],  # Tarnished's Furled Finger
    109: [60230],  # Small Golden Effigy
    101: [60240],  # Duelist's Furled Finger
    110: [60250],  # Small Red Effigy
    112: [60260],  # Recusant Finger
    102: [60270],  # Bloody Finger
    104: [60280],  # White Cipher Ring
    108: [60300],  # Taunter's Tongue
    103: [60310],  # Finger Severer
    # Vanilla cookbooks
    9300: [67000],
    9301: [67010],
    9302: [67020],
    9303: [67030],
    9305: [67050],
    9306: [67060],
    9307: [67070],
    9308: [67080],
    9309: [67090],
    9310: [67100],
    9311: [67110],
    9312: [67120],
    9313: [67130],
    9320: [67200],
    9321: [67210],
    9322: [67220],
    9323: [67230],
    9325: [67250],
    9326: [67260],
    9327: [67270],
    9328: [67280],
    9329: [67290],
    9330: [67300],
    9331: [67310],
    9340: [67400],
    9341: [67410],
    9342: [67420],
    9343: [67430],
    9344: [67440],
    9345: [67450],
    9346: [67460],
    9347: [67470],
    9348: [67480],
    9360: [67600],
    9361: [67610],
    9363: [67630],
    9364: [67640],
    9365: [67650],
    9380: [67800],
    9383: [67830],
    9384: [67840],
    9385: [67850],
    9386: [67860],
    9387: [67870],
    9388: [67880],
    9389: [67890],
    9390: [67900],
    9391: [67910],
    9392: [67920],
    9400: [68000],
    9401: [68010],
    9402: [68020],
    9403: [68030],
    9420: [68200],
    9421: [68210],
    9422: [68220],
    9423: [68230],
    9440: [68400],
    9441: [68410],
    # DLC cookbooks
    2009301: [68510],
    2009302: [68520],
    2009303: [68530],
    2009304: [68540],
    2009305: [68550],
    2009306: [68560],
    2009307: [68570],
    2009308: [68580],
    2009309: [68590],
    2009310: [68600],
    2009311: [68610],
    2009312: [68620],
    2009313: [68630],
    2009314: [68640],
    2009315: [68650],
    2009316: [68660],
    2009317: [68670],
    2009318: [68680],
    2009319: [68690],
    2009320: [68700],
    2009321: [68710],
    2009322: [68720],
    2009323: [68730],
    2009324: [68740],
    2009325: [68750],
    2009326: [68760],
    2009327: [68770],
    2009328: [68780],
    2009329: [68790],
    2009330: [68800],
    2009331: [68810],
    2009332: [68820],
    2009333: [68830],
    2009334: [68840],
    2009335: [68850],
    2009336: [68860],
    2009337: [68870],
    2009338: [68880],
    2009339: [68890],
    2009340: [68900],
    2009341: [68910],
    2009342: [68920],
    2009343: [68930],
    2009344: [68940],
    2009345: [68950],
    # Maps: [acquired_flag, visible_flag]
    8600: [63010, 62010],
    8601: [63011, 62011],
    8602: [63012, 62012],
    8603: [63020, 62020],
    8604: [63021, 62021],
    8605: [63022, 62022],
    8606: [63030, 62030],
    8607: [63031, 62031],
    8608: [63032, 62032],
    8609: [63040, 62040],
    8610: [63041, 62041],
    8611: [63050, 62050],
    8612: [63051, 62051],
    8613: [63060, 62060],
    8614: [63061, 62061],
    8615: [63063, 62063],
    8616: [63062, 62062],
    8617: [63064, 62064],
    8618: [63052, 62052],
    # DLC maps
    2008600: [63080, 62080],
    2008601: [63081, 62081],
    2008602: [63082, 62082],
    2008603: [63083, 62083],
    2008604: [63084, 62084],
    # Ash of War gems: duplication menu unlock flag
    10000: [65820],
    10100: [65810],
    10200: [65811],
    10300: [65812],
    10500: [65833],
    10600: [65821],
    10700: [65822],
    10800: [65876],
    10900: [65813],
    11000: [65823],
    11100: [65836],
    11200: [65814],
    11300: [65844],
    11400: [65815],
    11500: [65834],
    11600: [65835],
    11800: [65852],
    11900: [65874],
    12000: [65853],
    12200: [65837],
    12300: [65838],
    12400: [65816],
    20000: [65854],
    20100: [65861],
    20200: [65882],
    20300: [65855],
    20400: [65877],
    20500: [65878],
    20700: [65845],
    20800: [65862],
    20900: [65856],
    21000: [65839],
    21200: [65824],
    21300: [65863],
    21400: [65846],
    21600: [65849],
    21700: [65850],
    21800: [65857],
    21900: [65858],
    22000: [65840],
    22100: [65847],
    22200: [65864],
    22400: [65879],
    22500: [65870],
    22600: [65871],
    22700: [65883],
    22800: [65875],
    30000: [65886],
    30100: [65888],
    30200: [65889],
    30500: [65890],
    30600: [65891],
    30700: [65892],
    30800: [65887],
    30900: [65885],
    31000: [65893],
    40000: [65899],
    40100: [65896],
    40200: [65897],
    40400: [65900],
    40500: [65898],
    40600: [65901],
    50100: [65884],
    50200: [65841],
    50300: [65825],
    50400: [65851],
    50500: [65848],
    50600: [65826],
    50700: [65865],
    50800: [65859],
    50900: [65827],
    60000: [65842],
    60100: [65843],
    60200: [65880],
    60300: [65866],
    60400: [65867],
    60500: [65868],
    60600: [65881],
    60700: [65860],
    65000: [65828],
    65100: [65829],
    65200: [65869],
    65300: [65830],
    65400: [65831],
    70000: [65832],
    70100: [65895],
    70200: [65894],
    80000: [65818],
    80100: [65819],
    80200: [65872],
    85000: [65873],
    200000: [65910],
    200100: [65911],
    400000: [65912],
    401000: [65913],
    402000: [65914],
    403000: [65915],
    404000: [65916],
    405000: [65917],
    406000: [65918],
    407000: [65919],
    409000: [65920],
    410000: [65921],
    411000: [65922],
    412000: [65923],
    413000: [65924],
    414000: [65925],
    415000: [65926],
    416000: [65927],
    417000: [65928],
    418000: [65929],
    419000: [65930],
    422000: [65931],
    505000: [65932],
    548000: [65933],
    800000: [65934],
}

_EVENT_FLAGS_SIZE = 0x1BF99F

# All AoW gem base IDs that have a duplication menu entry flag.
_AOW_BASE_IDS: frozenset[int] = frozenset(
    base_id
    for base_id, flags in _ITEM_EVENT_FLAGS.items()
    if any(65810 <= f <= 65934 for f in flags)
)

_AOW_MENU_FLAG = 65800

# Goods base IDs that require the Tarnished Pack DLC ownership flag before they
# can be spawned. Just the three Torrent Regalia (Spectral Steed
# appearance) key items, the other Tarnished Pack items are free to spawn.
_TARNISHED_PACK_GATED_BASE_IDS: frozenset[int] = frozenset({2009600, 2009610, 2009620})
_TARNISHED_PACK_FLAG = 6953
# Shadow of the Erdtree ownership flag; pairs with
# UserDataX dlc.shadow_of_erdtree as 6953 pairs with dlc.tarnished_pack.
_SOTE_FLAG = 6951
_DLC_MAGIC_CATEGORY = "DLC Magic"

# Goods that are states of one item (unpowered and restored Great Rune,
# quest items that change form). The game never holds two of a group, so
# Batch Add gives the first one and only when the character has none.
_ITEM_STATE_GROUPS: tuple[tuple[int, ...], ...] = (
    (191, 8148),  # Godrick's Great Rune
    (192, 8149),  # Radahn's Great Rune
    (193, 8150),  # Morgott's Great Rune
    (194, 8151),  # Rykard's Great Rune
    (195, 8152),  # Mohg's Great Rune
    (196, 8153),  # Malenia's Great Rune
    (8154, 8155),  # Lord of Blood's Favor, soaked
    (8146, 8187),  # Miniature Ranni, lifeless
    (251, 250),  # Flask of Wondrous Physick, empty
)
_STATE_GROUP_OF = {i: g for g in _ITEM_STATE_GROUPS for i in g}

# Memory Stones and Talisman Pouches stay held; PlayerGameData counts them.
_MEMORY_STONE_ID = 10030
_TALISMAN_POUCH_ID = 10040


# Flask kinds: Crimson (+0..+12, empty and filled), Cerulean, Wondrous Physick.
_FLASK_KINDS: tuple[range, ...] = (
    range(1000, 1026),
    range(1050, 1076),
    range(250, 252),
)


def _owned_flask_names(slot, base_id: int) -> list[str]:
    """Names of owned flasks of the same kind as goods base_id."""
    from er_save_manager.data.item_database import get_item_database

    kind = next((k for k in _FLASK_KINDS if base_id in k), None)
    if kind is None:
        return []
    db = get_item_database()
    names = []
    for inv in (slot.inventory_held, slot.inventory_storage_box):
        for i in kind:
            if _goods_qty(inv, i):
                item = db.get_item_by_id(0x40000000 | i)
                names.append(item.name if item else f"Goods {i}")
    return names


SECOND_FLASK_WARNING_SETTING = "show_second_flask_warning"
SUPPLY_WARNING_SETTING = "show_item_supply_warning"
SECOND_COPY_WARNING_SETTING = "show_second_copy_warning"
DLC_SPELL_WARNING_SETTING = "show_dlc_spell_warning"


def _confirm_second_copy(parent, name: str, location: str) -> bool:
    other = "storage" if location == "held" else "the inventory"
    return confirm_warning(
        parent,
        SECOND_COPY_WARNING_SETTING,
        "Item Already Owned",
        "Second copy",
        [
            f"{name} is already in {other}. The game gives a second copy only "
            "for items it hands out more than once, such as a second Lantern.",
            "A copy the game cannot produce can get the account banned online.",
        ],
        confirm_text="Add Anyway",
    )


def _confirm_second_flask(parent, owned: list[str]) -> bool:
    return confirm_warning(
        parent,
        SECOND_FLASK_WARNING_SETTING,
        "Flask Already Owned",
        "Second flask",
        [
            "This character already has:\n" + _list_lines(owned),
            "The game keeps one flask of each kind. A second one is a state "
            "the game cannot produce and can get the account banned online.",
        ],
        confirm_text="Add Anyway",
    )


def _confirm_dlc_spell(parent) -> bool:
    return confirm_warning(
        parent,
        DLC_SPELL_WARNING_SETTING,
        "Shadow of the Erdtree Not Found",
        "DLC spell",
        [
            "This character has not been loaded with Shadow of the Erdtree "
            "installed, so the game would not let it learn this spell.",
            "To fix this: load the character once in game with the DLC "
            "installed, rest at a grace, quit, then add the spell again.",
            "Owning DLC spells without owning the DLC can get the account "
            "banned on a vanilla save played online.",
        ],
        confirm_text="Add Anyway",
    )


BAN_NO_GUARANTEE = (
    "There is no guarantee against a ban: FromSoftware checks items on its "
    "own servers, and what it flags can change."
)


class _BatchProgress:
    """Inventory batch loop: holds the inventory write back to the end and,
    once the loop runs longer than DELAY seconds, shows a modal progress
    dialog and processes window events between items, so the window keeps
    painting instead of freezing."""

    DELAY = 0.3
    INTERVAL = 0.05
    # Time left is shown once the rate has settled
    ETA_AFTER = 1.0

    def __init__(self, parent, title: str, heading: str, total: int):
        self.parent = parent
        self.title = title
        self.heading = heading
        self.total = total
        self.done = 0
        self.dialog = None
        self._closers: list[tuple[tk.Misc, str]] = []
        self._start = self._last = time.monotonic()

    def __enter__(self):
        from er_save_manager.ui.utils import long_operation

        self._stack = contextlib.ExitStack()
        self._stack.enter_context(long_operation())
        self._stack.enter_context(deferred_inventory_patch())
        return self

    def __exit__(self, *exc):
        try:
            return self._stack.__exit__(*exc)
        finally:
            self._close()

    def tick(self, item: str = "") -> None:
        """Count one item (shown by name); repaint at most every INTERVAL
        seconds."""
        self.done += 1
        now = time.monotonic()
        if now - self._last < self.INTERVAL or now - self._start < self.DELAY:
            return
        self._last = now
        try:
            if self.dialog is None:
                self._open()
            self._item.configure(text=item)
            self._bar.set(self.done / max(self.total, 1))
            self._count.configure(text=f"{self.done} of {self.total} items")
            self._eta.configure(text=self._time_left(now))
            # Processes input too, but the dialog holds the grab and both
            # close buttons are disabled until the loop ends.
            self.dialog.update()
        except tk.TclError:
            pass

    def _time_left(self, now: float) -> str:
        elapsed = now - self._start
        if elapsed < self.ETA_AFTER or not self.done:
            return ""
        left = elapsed / self.done * (self.total - self.done)
        return "Almost done" if left < 1 else f"About {math.ceil(left)} s left"

    def _open(self) -> None:
        from er_save_manager.ui import dialog_style as ds

        dialog = ds.create(self.parent, self.title)
        dialog.protocol("WM_DELETE_WINDOW", lambda: None)
        main = ctk.CTkFrame(dialog, fg_color="transparent")
        main.pack(fill=tk.BOTH, expand=True, padx=24, pady=(18, 20))
        ds.header(main, self.heading, font=ds.TITLE_LARGE)
        self._item = ctk.CTkLabel(main, text="", font=ds.FONT, anchor="w")
        self._item.pack(fill=tk.X, pady=(12, 8))
        self._bar = ctk.CTkProgressBar(
            main,
            mode="determinate",
            height=10,
            corner_radius=5,
            progress_color=palette.PURPLE,
        )
        self._bar.set(0)
        self._bar.pack(fill=tk.X)
        row = ctk.CTkFrame(main, fg_color="transparent")
        row.pack(fill=tk.X, pady=(6, 0))
        self._count = ctk.CTkLabel(
            row, text="", font=ds.SMALL, text_color=ds.MUTED, anchor="w"
        )
        self._count.pack(side=tk.LEFT)
        self._eta = ctk.CTkLabel(
            row, text="", font=ds.SMALL, text_color=ds.MUTED, anchor="e"
        )
        self._eta.pack(side=tk.RIGHT)
        ctk.CTkLabel(
            main,
            text="The save is written once, after the last item.",
            font=ds.SMALL,
            text_color=ds.MUTED,
            anchor="w",
        ).pack(fill=tk.X, pady=(14, 0))
        ds.finish(dialog, self.parent, min_width=460)
        self.dialog = dialog
        # The grab keeps clicks away, not the title bar close buttons: the
        # main window's and the one of a popup the batch was started from
        for window in dict.fromkeys(
            (self.parent.winfo_toplevel(), self.parent._root())
        ):
            self._closers.append((window, window.protocol("WM_DELETE_WINDOW")))
            window.protocol("WM_DELETE_WINDOW", lambda: None)

    def _close(self) -> None:
        for window, command in self._closers:
            with contextlib.suppress(tk.TclError):
                window.protocol("WM_DELETE_WINDOW", command)
        if self.dialog is not None:
            with contextlib.suppress(tk.TclError):
                self.dialog.destroy()


def _confirm_batch_add(
    parent,
    title: str,
    question: str,
    points: list[str],
    online: bool,
    confirm_text: str,
) -> tuple[bool, bool, bool]:
    """Batch Add confirmation: question, points as a list, the skip-owned
    option, and for an online (vanilla) save the ban note and the stack cap
    option.

    Returns (go ahead, cap stacks at what the game hands out, skip owned).
    """
    from er_save_manager.ui import dialog_style as ds

    dialog = ds.create(parent, title)
    result = {"go": False}
    cap = tk.BooleanVar(value=online)
    skip_owned = tk.BooleanVar(value=True)

    def close(go: bool):
        result["go"] = go
        dialog.destroy()

    dialog.protocol("WM_DELETE_WINDOW", lambda: close(False))
    main = ctk.CTkFrame(dialog, fg_color="transparent")
    main.pack(fill="both", expand=True, padx=20, pady=16)
    ds.button_row(
        main,
        [
            {"text": "Cancel", "command": lambda: close(False), "primary": False},
            {"text": confirm_text, "command": lambda: close(True)},
        ],
    )
    ds.header(main, title, font=ds.TITLE_LARGE)
    ctk.CTkLabel(
        main, text=question, font=ds.FONT, wraplength=440, justify="left"
    ).pack(anchor="w", pady=(10, 4))
    for point in points:
        # Bullet in its own column, so wrapped lines indent under the text
        # Both labels at text height, so the bullet sits on the first line
        row = ctk.CTkFrame(main, fg_color="transparent")
        row.pack(fill="x", padx=(6, 0), pady=4)
        ctk.CTkLabel(row, text="\u2022", font=ds.FONT, width=14, height=0).pack(
            side="left", anchor="n"
        )
        ctk.CTkLabel(
            row, text=point, font=ds.FONT, wraplength=410, justify="left", height=0
        ).pack(side="left", anchor="n", padx=(4, 0))
    ctk.CTkCheckBox(
        main,
        text="Skip weapons, armor, talismans and Ashes of War already owned",
        font=ds.FONT,
        variable=skip_owned,
    ).pack(anchor="w", pady=(10, 0))
    ctk.CTkLabel(
        main,
        text="Carried or in storage; a weapon at any upgrade or affinity counts.",
        font=ds.SMALL,
        text_color=ds.MUTED,
    ).pack(anchor="w", padx=(28, 0))
    if online:
        ctk.CTkCheckBox(
            main,
            text="Cap stacks at what the game hands out in this playthrough",
            font=ds.FONT,
            variable=cap,
        ).pack(anchor="w", pady=(10, 0))
        ctk.CTkLabel(
            main,
            text="Golden Seeds, Scadutree Fragments and other limited items.",
            font=ds.SMALL,
            text_color=ds.MUTED,
        ).pack(anchor="w", padx=(28, 0))
        ctk.CTkLabel(
            main,
            text=BAN_NO_GUARANTEE,
            font=ds.FONT,
            text_color=ds.WARNING,
            wraplength=440,
            justify="left",
        ).pack(anchor="w", pady=(10, 0))
    ds.finish(dialog, parent, min_width=480)
    dialog.wait_window()
    return result["go"], cap.get(), skip_owned.get()


def _flask_batch_plan(slot) -> list[tuple[str, int | None, int]]:
    """(kind, goods id or None if the kind is owned, quantity) per flask kind.

    A missing Crimson or Cerulean flask comes at +0, filled with the
    character's charges of that kind, or empty when it has none, as the
    game shows a kind with no charges. Wondrous Physick comes empty.
    """
    pgd = slot.player_game_data
    plan = []
    for kind, ids, charges in (
        ("Flask of Crimson Tears", _FLASK_KINDS[0], pgd.max_crimson_flask_count),
        ("Flask of Cerulean Tears", _FLASK_KINDS[1], pgd.max_cerulean_flask_count),
        ("Flask of Wondrous Physick", _FLASK_KINDS[2], 0),
    ):
        if any(
            _goods_qty(inv, i)
            for i in ids
            for inv in (slot.inventory_held, slot.inventory_storage_box)
        ):
            plan.append((kind, None, 0))
        elif charges:
            plan.append((kind, ids.start + 1, charges))
        else:
            plan.append((kind, ids.start, 1))
    return plan


def _batch_excluded(item) -> str | None:
    """Reason Batch Add never offers item, None if it may be added."""
    if item.id < 0:
        return "placeholder row"
    if item.category != 0x40000000:
        return None
    if getattr(item, "category_name", "") == "Flasks":
        return "flask (one per type is kept)"
    group = _STATE_GROUP_OF.get(item.id)
    if group and item.id != group[0]:
        return "other form of an item already in the list"
    return None


def _goods_qty(inv, base_id: int) -> int:
    handle = 0xB0000000 | base_id
    return sum(
        it.quantity
        for it in inv.key_items + inv.common_items
        if it.gaitem_handle == handle and it.quantity > 0
    )


def _other_location_qty(slot, base_id: int, location: str) -> int:
    other = slot.inventory_storage_box if location == "held" else slot.inventory_held
    return _goods_qty(other, base_id)


def _batch_goods_qty(
    slot, item, location: str, qty: int, max_qty: int, supply_capped: bool
) -> tuple[str | None, int]:
    """(skip reason, quantity) for a Batch Add of goods item.

    The quantity is lowered to the room left in the stack and, with
    supply_capped, to the copies the world still holds.
    """
    from er_save_manager.data.item_supply import remaining_supply

    group = _STATE_GROUP_OF.get(item.id, (item.id,))
    if len(group) > 1 and any(
        _goods_qty(inv, i)
        for i in group
        for inv in (slot.inventory_held, slot.inventory_storage_box)
    ):
        return "already in the inventory", 0
    inv = slot.inventory_held if location == "held" else slot.inventory_storage_box
    if item.max_num == 1 and _other_location_qty(slot, item.id, location):
        return "already owned in the other location", 0
    qty = min(qty, max_qty - _goods_qty(inv, item.id))
    if qty <= 0:
        reason = (
            "already in the inventory" if max_qty == 1 else "stack already at its max"
        )
        return reason, 0
    if supply_capped:
        left = remaining_supply(slot, item.id)
        if left is not None:
            qty = min(qty, left)
            if qty <= 0:
                return "every copy the game hands out is already owned or used", 0
    return None, qty


def _supply_capped(save_file, save_path: str, is_cnv: bool) -> bool:
    """True for vanilla saves, the ones played on official servers.

    PC .sl2 and console saves (PS memory.dat, Switch 2) count; Seamless
    Co-op, Convergence and other mod saves do not.
    """
    if is_cnv:
        return False
    return bool(save_file.is_ps) or Path(save_path).suffix.lower() == ".sl2"


def _owns_sote(slot) -> bool:
    from er_save_manager.parser.event_flags import EventFlags

    if getattr(getattr(slot, "dlc", None), "shadow_of_erdtree", 0):
        return True
    return bool(slot.event_flags) and EventFlags.get_flag(slot.event_flags, _SOTE_FLAG)


def _sync_slot_counters(save_file, slot_idx: int, full_item_id: int) -> None:
    """Match memory_stone_count / additional_talisman_slot_count to the held stack."""
    base_id = full_item_id & 0x0FFFFFFF
    if (full_item_id & 0xF0000000) != 0x40000000 or base_id not in (
        _MEMORY_STONE_ID,
        _TALISMAN_POUCH_ID,
    ):
        return
    from io import BytesIO

    slot = save_file.characters[slot_idx]
    handle = 0xB0000000 | base_id
    held = sum(
        it.quantity
        for it in slot.inventory_held.key_items + slot.inventory_held.common_items
        if it.gaitem_handle == handle and it.quantity > 0
    )
    char = slot.player_game_data
    attr = (
        "memory_stone_count"
        if base_id == _MEMORY_STONE_ID
        else "additional_talisman_slot_count"
    )
    if getattr(char, attr) == held:
        return
    setattr(char, attr, held)
    if getattr(slot, "player_game_data_offset", -1) < 0:
        return
    buf = BytesIO()
    char.write(buf)
    data = buf.getvalue()
    off = slot.player_game_data_offset
    save_file._raw_data[off : off + len(data)] = data


@functools.cache
def _tutorial_flags() -> dict[int, int]:
    """Tutorial note goods id -> flag the game sets once it has given the note.

    The tutorial events skip a note whose flag is set; with the flag clear
    they award it again and a note already owned drops on the ground.
    """
    import csv

    path = Path(__file__).parents[2] / "data" / "items" / "TutorialFlags.csv"
    with open(path, encoding="utf-8") as f:
        return {int(r["ID"]): int(r["Flag"]) for r in csv.DictReader(f)}


def _apply_item_event_flags(
    save_file, slot_idx: int, full_item_id: int, state: bool
) -> None:
    """Set or clear event flags correlated with a key item or tutorial note spawn/removal.

    For AoW gems the duplication menu flag (65800) is set on spawn and cleared
    on removal only when no other AoW-specific flags remain set.
    """
    from er_save_manager.parser.event_flags import EventFlags

    base_id = full_item_id & 0x0FFFFFFF
    flag_ids = list(_ITEM_EVENT_FLAGS.get(base_id, ()))
    if (full_item_id & 0xF0000000) == 0x40000000 and base_id in _tutorial_flags():
        flag_ids.append(_tutorial_flags()[base_id])
    if not flag_ids:
        return

    slot = save_file.character_slots[slot_idx]
    if not hasattr(slot, "event_flags") or not slot.event_flags:
        return

    buf = bytearray(slot.event_flags)
    for flag_id in flag_ids:
        EventFlags.set_flag(buf, flag_id, state)

    if base_id in _AOW_BASE_IDS:
        if state:
            EventFlags.set_flag(buf, _AOW_MENU_FLAG, True)
        else:
            any_remaining = any(
                EventFlags.get_flag(buf, f)
                for other_base, other_flags in _ITEM_EVENT_FLAGS.items()
                if other_base in _AOW_BASE_IDS and other_base != base_id
                for f in other_flags
            )
            if not any_remaining:
                EventFlags.set_flag(buf, _AOW_MENU_FLAG, False)

    slot.event_flags = bytes(buf)

    if hasattr(slot, "event_flags_offset") and slot.event_flags_offset > 0:
        off = slot.event_flags_offset
        save_file._raw_data[off : off + _EVENT_FLAGS_SIZE] = slot.event_flags


# ---- editor -----------------------------------------------------------------


class InventoryEditor:
    """Inventory editor: browse, add, remove, and adjust item quantities."""

    # ---- constants ----------------------------------------------------------

    _AFFINITIES_VANILLA: list[tuple[int, str]] = [
        (0, "Standard"),
        (1, "Heavy"),
        (2, "Keen"),
        (3, "Quality"),
        (4, "Fire"),
        (5, "Flame Art"),
        (6, "Lightning"),
        (7, "Sacred"),
        (8, "Magic"),
        (9, "Cold"),
        (10, "Poison"),
        (11, "Blood"),
        (12, "Occult"),
    ]
    _AFFINITIES_CNV: list[tuple[int, str]] = [
        (0, "Standard"),
        (1, "Heavy"),
        (2, "Keen"),
        (3, "Quality"),
        (4, "Glint"),
        (5, "Dragonkin"),
        (6, "Gravity"),
        (7, "Flame"),
        (8, "Golden"),
        (9, "Draconic"),
        (10, "Bestial"),
        (11, "Night"),
        (12, "Lava"),
        (13, "Frenzy"),
        (14, "Death"),
        (15, "Godslayer"),
        (16, "Frost"),
        (17, "Aberrant"),
        (18, "Bloodflame"),
        (19, "Rotten"),
        (20, "Storm"),
        (21, "Psionic"),
    ]
    # Keep _AFFINITIES as alias used by visual_inventory and external callers
    _AFFINITIES = _AFFINITIES_VANILLA

    def _affinities(self) -> list[tuple[int, str]]:
        return self._AFFINITIES_CNV if self._is_cnv_save() else self._AFFINITIES_VANILLA

    def _affinity_names(self) -> list[str]:
        return [n for _, n in self._affinities()]

    def _affinity_by_code(self) -> dict[int, str]:
        return dict(self._affinities())

    def _is_cnv_save(self) -> bool:
        sf = self.get_save_file()
        if sf and hasattr(sf, "is_convergence"):
            return bool(sf.is_convergence)
        return ".cnv" in str(self.get_save_path() or "").lower()

    _SEAMLESS_CATS = {"Seamless Co-op Items"}
    _CONVERGENCE_CATS = {
        "Convergence Melee Weapons",
        "Convergence Reworked Weapons",
        "Convergence Ranged Weapons",
        "Convergence Shields",
        "Convergence Armor",
        "Convergence Spell Tools",
        "Convergence Keystones and Remnants",
        "Convergence Steeds",
        "Convergence Stones",
        "Convergence Runes",
        "Convergence Notes",
        "Convergence Remembrances",
        "Convergence Consumables",
        "Convergence Crystal Tears",
        "Convergence Gems",
        "Convergence Talismans",
        "Convergence Ammo",
        "Convergence Ashes",
        "Convergence Magic",
        "Convergence Bell Bearings",
    }
    # Redundant on Convergence saves: replaced by per-skin whistle items in
    # Convergence's own steed category, so hide the vanilla skin selector.
    _CONVERGENCE_HIDDEN_CATS = {"Tarnished Pack Goods"}

    # Category names offered by the custom ID item adder -> category bits.
    _CUSTOM_ITEM_CATEGORIES: dict[str, int] = {
        "Weapon": 0x00000000,
        "Armor": 0x10000000,
        "Talisman": 0x20000000,
        "Goods": 0x40000000,
        "Gem (Ash of War)": 0x80000000,
    }

    def __init__(
        self,
        parent,
        get_save_file_callback,
        get_char_slot_callback,
        get_save_path_callback,
        ensure_mutable_callback,
        on_inventory_changed=None,
        get_settings_callback=None,
    ):
        self.parent = parent
        self.get_save_file = get_save_file_callback
        self.get_char_slot = get_char_slot_callback
        self.get_save_path = get_save_path_callback
        self.ensure_mutable = ensure_mutable_callback
        self._on_inventory_changed = on_inventory_changed
        self.get_settings = get_settings_callback

        self.selected_item = None
        self._all_rows: list[tuple[str, int | None, str | None]] = []
        self._item_data: list[tuple[int, str, int] | None] = []

        self.inv_quantity_var: ctk.StringVar | None = None
        self._quantity_entry: ctk.CTkEntry | None = None
        self._current_max_num: int = 1
        self.inv_upgrade_var: ctk.StringVar | None = None
        self.inv_affinity_var: ctk.StringVar | None = None
        self.inv_location_var: ctk.StringVar | None = None
        self._upgrade_combo: ctk.CTkComboBox | None = None
        self._affinity_combo: ctk.CTkComboBox | None = None
        self._location_combo: ctk.CTkComboBox | None = None
        self._aow_pick_btn: ctk.CTkButton | None = None
        self._aow_clear_btn: ctk.CTkButton | None = None
        self._aow_label: ctk.CTkLabel | None = None
        self.inv_aow_var: ctk.StringVar | None = None
        self._selected_gem_id: int = 0
        self._selected_item_label: ctk.CTkLabel | None = None
        self._inventory_change_listeners: list = []
        self._forced_selection: tuple | None = None
        self._affinity_icon_lbl: ctk.CTkLabel | None = None
        self._aow_icon_lbl: ctk.CTkLabel | None = None
        self._visual_inventory_win = None
        self._icon_browser_win = None
        self._custom_id_btn: ctk.CTkButton | None = None
        self._ids_rendered = False

        self._search_var: ctk.StringVar | None = None
        self._search_cat_var: ctk.StringVar | None = None
        self._search_cat_combo: ctk.CTkComboBox | None = None
        self._results_listbox: tk.Listbox | None = None
        self._results_items: list = []

        self.inventory_tree: ttk.Treeview | None = None
        self.inv_filter_var: ctk.StringVar | None = None
        self._inv_search_var: ctk.StringVar | None = None
        self._inv_cat_var: ctk.StringVar | None = None
        self._inv_sort_var: ctk.StringVar | None = None

        self.frame: ctk.CTkFrame | None = None
        # Working loadout: the saved loadout named loadout_name, or the draft
        # when it is None. Every change is written immediately (see
        # loadout_changed), so nothing is lost by closing a window or the app.
        self.loadout: list[dict] = _read_json(_loadout_draft_path(), list)
        self.loadout_name: str | None = None
        self._loadout_listeners: list = []
        self._loadout_win = None
        self._add_item_btn: ctk.CTkButton | None = None
        self._batch_add_btn: ctk.CTkButton | None = None
        self._loadouts_btn: ctk.CTkButton | None = None
        self.loadout_mode_var = ctk.BooleanVar(value=False)
        self.loadout_mode_var.trace_add(
            "write", lambda *_: self._update_loadout_mode_ui()
        )

    # ---- UI setup -----------------------------------------------------------

    def setup_ui(self):
        for _ in self.setup_steps():
            pass

    def setup_steps(self):
        """Build the UI in stages; each yield lets the window redraw and handle
        input between stages (gui.py resumes it one stage per turn)."""
        self.frame = ctk.CTkFrame(self.parent, fg_color="transparent")
        self.frame.pack(fill=ctk.BOTH, expand=True)

        pane = tk.PanedWindow(
            self.frame,
            orient=tk.HORIZONTAL,
            sashwidth=6,
            sashrelief=tk.FLAT,
            # Sash in the color of the area around the panes
            bg=self.frame._apply_appearance_mode(self.frame.cget("bg_color")),
        )
        pane.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)

        left = ctk.CTkFrame(pane, fg_color=("gray88", "gray18"), corner_radius=8)
        right = ctk.CTkFrame(pane, fg_color=("gray88", "gray18"), corner_radius=8)

        pane.add(left, minsize=340, width=420)
        pane.add(right, minsize=340)

        self._build_browser_panel(left)
        yield
        self._build_inventory_panel(right)

        settings = self.get_settings() if self.get_settings else None
        if settings is not None and hasattr(settings, "add_listener"):
            settings.add_listener(self._on_setting_changed)
        self._apply_dev_options()

    # ---- dev options --------------------------------------------------------

    def _dev_option(self, key: str) -> bool:
        """True if a dev option is enabled and advanced mode is still unlocked."""
        settings = self.get_settings() if self.get_settings else None
        return bool(
            settings
            and settings.get("advanced_mode_unlocked", False)
            and settings.get(key, False)
        )

    def _on_setting_changed(self, key: str | None = None) -> None:
        if key in (
            None,
            "advanced_mode_unlocked",
            "show_item_ids",
            "custom_item_adder",
        ):
            self._apply_dev_options()

    def _apply_dev_options(self) -> None:
        """Show or hide the custom ID button and re-render lists after an ID toggle."""
        btn = self._custom_id_btn
        if btn is None or not btn.winfo_exists():
            return

        if self._dev_option("custom_item_adder"):
            if not btn.winfo_ismapped():
                btn.pack(side=ctk.LEFT, padx=(4, 0))
        else:
            btn.pack_forget()

        if self._dev_option("show_item_ids") == self._ids_rendered:
            return
        self._search_items()
        save_file = self.get_save_file()
        if not save_file:
            return
        try:
            slot = save_file.characters[self.get_char_slot()]
            if slot and not slot.is_empty():
                self.refresh_inventory()
        except Exception:
            pass

    # ---- left panel: item browser -------------------------------------------

    def _build_browser_panel(self, parent: ctk.CTkFrame):
        from er_save_manager.ui import dialog_style as ds

        search_row = ctk.CTkFrame(parent, fg_color="transparent")
        search_row.pack(fill=ctk.X, padx=10, pady=(0, 4))

        ctk.CTkLabel(search_row, text="Search:", width=54).pack(side=ctk.LEFT)
        self._search_var = ctk.StringVar()
        self._search_var.trace_add("write", lambda *_: self._search_items())
        ctk.CTkEntry(search_row, textvariable=self._search_var, width=160).pack(
            side=ctk.LEFT, padx=(0, 6)
        )
        self._search_cat_var = ctk.StringVar(value="All")
        self._search_cat_combo = ctk.CTkComboBox(
            search_row,
            variable=self._search_cat_var,
            values=["All"],
            width=150,
            command=lambda _e=None: (self._search_items(), self._update_browse_state()),
        )
        self._search_cat_combo.pack(side=ctk.LEFT)
        patch_combo_scroll(self._search_cat_combo)
        self._populate_search_categories()

        browse_row = ctk.CTkFrame(parent, fg_color="transparent")
        browse_row.pack(fill=ctk.X, padx=10, pady=(0, 4))
        self._browse_btn = ctk.CTkButton(
            browse_row,
            text="Visual Item Picker...",
            height=28,
            command=self._open_icon_browser,
            fg_color=palette.BLUE,
            hover_color=palette.BLUE_HOVER,
            text_color=palette.ON_BLUE,
            state="disabled",
        )
        self._browse_btn.pack(side=ctk.LEFT, fill=ctk.X, expand=True)
        self._custom_id_btn = ctk.CTkButton(
            browse_row,
            text="Custom ID...",
            width=100,
            height=28,
            command=self._open_custom_item_dialog,
            fg_color=("gray70", "gray35"),
        )

        lb_frame, self._results_listbox = ds.themed_listbox(parent, height=5)
        bind_mousewheel(self._results_listbox)
        self._results_listbox.bind("<<ListboxSelect>>", self._on_result_select)

        btn_row = ctk.CTkFrame(parent, fg_color="transparent")
        btn_row.pack(fill=ctk.X, padx=10, pady=(0, 10), side=ctk.BOTTOM)

        top_btn_row = ctk.CTkFrame(btn_row, fg_color="transparent")
        top_btn_row.pack(fill=ctk.X, pady=(0, 4))

        self._add_item_btn = ctk.CTkButton(
            top_btn_row,
            text="Add Item",
            command=self.add_item,
            height=30,
            font=("Inter", 11, "bold"),
        )
        self._add_item_btn.pack(side=ctk.LEFT, fill=ctk.X, expand=True, padx=(0, 4))

        self._batch_add_btn = ctk.CTkButton(
            top_btn_row,
            text="Batch Add Category",
            command=self.batch_add_category,
            height=30,
            fg_color=palette.BLUE,
            hover_color=palette.BLUE_HOVER,
            text_color=palette.ON_BLUE,
        )
        self._batch_add_btn.pack(side=ctk.RIGHT, fill=ctk.X, expand=True)

        bot_btn_row = ctk.CTkFrame(btn_row, fg_color="transparent")
        bot_btn_row.pack(fill=ctk.X, pady=(6, 0))

        self.loadout_switch = ctk.CTkSwitch(
            bot_btn_row,
            text="Loadout mode",
            variable=self.loadout_mode_var,
            font=("Inter", 11),
            width=40,
        )
        self.loadout_switch.pack(side=ctk.LEFT, padx=(0, 12))

        self._loadouts_btn = ctk.CTkButton(
            bot_btn_row,
            text="Loadouts...",
            command=self.open_loadouts,
            height=28,  # Slightly shorter to separate from main actions
            width=90,
            fg_color=("gray70", "gray35"),
        )
        self._loadouts_btn.pack(side=ctk.LEFT)

        ctk.CTkButton(
            bot_btn_row,
            text="Import Build",
            command=self._import_nyasu,
            height=28,
            width=90,
            fg_color=("gray70", "gray35"),
        ).pack(side=ctk.RIGHT)
        self._update_loadout_mode_ui()

        opts = ctk.CTkFrame(parent, fg_color="transparent")
        opts.pack(fill=ctk.X, padx=10, pady=(0, 4), side=ctk.BOTTOM)
        opts.columnconfigure(1, weight=1)
        opts.columnconfigure(3, weight=1)

        ctk.CTkLabel(opts, text="Quantity:", anchor="w").grid(
            row=0, column=0, sticky=ctk.W, padx=(0, 6), pady=4
        )
        self.inv_quantity_var = ctk.StringVar(value="1")
        self._quantity_entry = ctk.CTkEntry(
            opts, textvariable=self.inv_quantity_var, width=70
        )
        self._quantity_entry.grid(row=0, column=1, sticky=ctk.W, pady=4)

        ctk.CTkLabel(opts, text="Upgrade:", anchor="w").grid(
            row=0, column=2, sticky=ctk.W, padx=(14, 6), pady=4
        )
        self.inv_upgrade_var = ctk.StringVar(value="0")
        self._upgrade_combo = ctk.CTkComboBox(
            opts,
            variable=self.inv_upgrade_var,
            values=["0"],
            width=70,
            state="disabled",
        )
        self._upgrade_combo.grid(row=0, column=3, sticky=ctk.W, pady=4)
        patch_combo_scroll(self._upgrade_combo)

        ctk.CTkLabel(opts, text="Affinity:", anchor="w").grid(
            row=1, column=0, sticky=ctk.W, padx=(0, 6), pady=4
        )
        self.inv_affinity_var = ctk.StringVar(value="Standard")
        _aff_frame = ctk.CTkFrame(opts, fg_color="transparent")
        _aff_frame.grid(row=1, column=1, sticky=ctk.W, pady=4)
        self._affinity_icon_lbl = ctk.CTkLabel(_aff_frame, text="", width=26, height=26)
        self._affinity_icon_lbl.pack(side=ctk.LEFT, padx=(0, 4))
        self._affinity_combo = ctk.CTkComboBox(
            _aff_frame,
            variable=self.inv_affinity_var,
            values=[n for _, n in self._AFFINITIES_VANILLA],
            width=140,
            state="disabled",
            command=self._on_affinity_combo_changed,
        )
        self._affinity_combo.pack(side=ctk.LEFT)
        patch_combo_scroll(self._affinity_combo)

        ctk.CTkLabel(opts, text="Location:", anchor="w").grid(
            row=1, column=2, sticky=ctk.W, padx=(14, 6), pady=4
        )
        self.inv_location_var = ctk.StringVar(value="held")
        self._location_combo = ctk.CTkComboBox(
            opts,
            variable=self.inv_location_var,
            values=["held", "storage"],
            width=120,
        )
        self._location_combo.grid(row=1, column=3, sticky=ctk.W, pady=4)

        ctk.CTkLabel(opts, text="Ash of War:", anchor="w").grid(
            row=2, column=0, sticky=ctk.W, padx=(0, 6), pady=4
        )
        self.inv_aow_var = ctk.StringVar(value="None")
        _aow_frame = ctk.CTkFrame(opts, fg_color="transparent")
        _aow_frame.grid(row=2, column=1, sticky=ctk.W, pady=4)
        self._aow_icon_lbl = ctk.CTkLabel(_aow_frame, text="", width=26, height=26)
        self._aow_icon_lbl.pack(side=ctk.LEFT, padx=(0, 4))
        self._aow_label = ctk.CTkLabel(
            _aow_frame,
            textvariable=self.inv_aow_var,
            text_color=("gray50", "gray60"),
            width=140,
            anchor="w",
        )
        self._aow_label.pack(side=ctk.LEFT)
        self._aow_pick_btn = ctk.CTkButton(
            opts,
            text="Pick...",
            width=60,
            height=24,
            command=self._pick_aow,
            state="disabled",
        )
        self._aow_pick_btn.grid(row=2, column=2, sticky=ctk.W, pady=4)
        self._aow_clear_btn = ctk.CTkButton(
            opts,
            text="Clear",
            width=55,
            height=24,
            command=self._clear_aow,
            state="disabled",
            fg_color=("gray70", "gray35"),
        )
        self._aow_clear_btn.grid(row=2, column=3, sticky=ctk.W, pady=4)
        self._selected_gem_id: int = 0

        sep = ctk.CTkFrame(parent, height=1, fg_color=("gray75", "gray30"))
        sep.pack(fill=ctk.X, padx=10, pady=(0, 4), side=ctk.BOTTOM)

        self._selected_item_label = ctk.CTkLabel(
            parent,
            text="No item selected",
            text_color=("gray50", "gray60"),
            font=("Inter", 10),
            anchor="w",
            justify="left",
            wraplength=400,
        )
        self._selected_item_label.pack(
            fill=ctk.X, padx=12, pady=(0, 4), side=ctk.BOTTOM
        )
        # Packed last: everything docked to the bottom keeps its space and a
        # short window shrinks the list.
        lb_frame.pack(fill=ctk.BOTH, expand=True, padx=10, pady=(0, 4))
        self._selected_item_label.bind(
            "<Configure>",
            lambda e: self._selected_item_label.configure(
                wraplength=max(160, e.width - 8)
            ),
        )

    # ---- right panel: current inventory -------------------------------------

    def _build_inventory_panel(self, parent: ctk.CTkFrame):
        from er_save_manager.ui import dialog_style as ds

        header = ctk.CTkFrame(parent, fg_color="transparent")
        header.pack(fill=ctk.X, padx=10, pady=(10, 4))

        ctk.CTkLabel(
            header,
            text="Current inventory",
            font=("Inter", 13, "bold"),
        ).pack(side=ctk.LEFT)

        self.inv_filter_var = ctk.StringVar(value="All")
        ctk.CTkComboBox(
            header,
            variable=self.inv_filter_var,
            values=["All", "Held", "Storage", "Key Items"],
            width=120,
            command=lambda _e=None: self.refresh_inventory(),
        ).pack(side=ctk.RIGHT, padx=(6, 0))
        ctk.CTkLabel(header, text="Show:").pack(side=ctk.RIGHT)

        cat_row = ctk.CTkFrame(parent, fg_color="transparent")
        cat_row.pack(fill=ctk.X, padx=10, pady=(0, 4))
        ctk.CTkLabel(cat_row, text="Category:", width=60).pack(side=ctk.LEFT)
        self._inv_cat_var = ctk.StringVar(value="All")
        ctk.CTkComboBox(
            cat_row,
            variable=self._inv_cat_var,
            values=["All", "Weapons", "Armor", "Talismans", "Goods", "Gems"],
            width=140,
            command=lambda _e=None: self._apply_inv_filter(),
        ).pack(side=ctk.LEFT, padx=(0, 6))

        ctk.CTkLabel(cat_row, text="Sort:", width=36).pack(side=ctk.LEFT)
        self._inv_sort_var = ctk.StringVar(value="Default")
        ctk.CTkComboBox(
            cat_row,
            variable=self._inv_sort_var,
            values=INVENTORY_SORT_MODES,
            width=120,
            command=lambda _e=None: self._apply_inv_filter(),
        ).pack(side=ctk.LEFT)

        search_row = ctk.CTkFrame(parent, fg_color="transparent")
        search_row.pack(fill=ctk.X, padx=10, pady=(0, 4))

        ctk.CTkLabel(search_row, text="Filter:", width=42).pack(side=ctk.LEFT)
        self._inv_search_var = ctk.StringVar()
        self._inv_search_var.trace_add("write", lambda *_: self._apply_inv_filter())
        # Buttons packed before the entry, so a narrow pane shrinks the entry
        ctk.CTkButton(
            search_row,
            text="Visual Inventory...",
            width=130,
            height=28,
            fg_color=palette.BLUE,
            hover_color=palette.BLUE_HOVER,
            text_color=palette.ON_BLUE,
            command=self._open_visual_inventory,
        ).pack(side=ctk.RIGHT)
        ctk.CTkButton(
            search_row,
            text="Clear",
            width=60,
            height=28,
            command=lambda: self._inv_search_var.set(""),
        ).pack(side=ctk.RIGHT, padx=(0, 6))
        ctk.CTkEntry(
            search_row,
            textvariable=self._inv_search_var,
            placeholder_text="Filter items...",
            width=220,
        ).pack(side=ctk.LEFT, fill=ctk.X, expand=True, padx=(0, 6))

        lb_frame, self.inventory_tree = ds.themed_tree(
            parent,
            columns=("location", "item", "qty"),
            show="headings",
            selectmode="browse",
            height=6,
        )
        tree = self.inventory_tree
        tree.heading("location", text="Location", anchor="w")
        tree.heading("item", text="Item", anchor="w")
        tree.heading("qty", text="Qty", anchor="e")
        tree.column("location", width=110, anchor="w", stretch=False)
        tree.column("item", width=300, anchor="w")
        tree.column("qty", width=60, anchor="e", stretch=False)

        # Packed before the table so a short window shrinks the table, not
        # the buttons.
        # Wraps onto a second line when the pane is too narrow for all buttons
        actions = ds.FlowRow(parent)
        actions.pack(side=ctk.BOTTOM, fill=ctk.X, padx=10, pady=(0, 10))
        lb_frame.pack(fill=ctk.BOTH, expand=True, padx=10, pady=(0, 6))

        actions.add(
            *(
                ctk.CTkButton(actions, text=text, command=command, width=width)
                for text, command, width in (
                    ("Remove Selected", self.remove_item, 125),
                    ("Set Quantity", self.set_quantity, 110),
                    ("Set Upgrade", self.set_upgrade, 100),
                    ("Set Affinity", self.set_affinity, 100),
                    ("Set AoW", self.set_aow, 80),
                    ("Auto-refill...", self.open_auto_refill, 100),
                    ("Refresh", self.refresh_inventory, 80),
                )
            )
        )

    def _add_inventory_to_loadout(self, on_done=None):
        """Add all currently visible inventory rows to the loadout."""
        from er_save_manager.data.item_database import get_item_database

        save_file = self.get_save_file()
        if not save_file:
            notify(self.parent, "Load a save file first.", "warning")
            return

        slot_idx = self.get_char_slot()
        try:
            slot = save_file.characters[slot_idx]
        except Exception:
            return

        gaitem_map = {}
        for g in getattr(slot, "gaitem_map", []):
            if g.gaitem_handle not in (0, 0xFFFFFFFF):
                gaitem_map[g.gaitem_handle] = g

        db = get_item_database()
        is_cnv = self._is_cnv_save()
        count = 0

        for row in self._all_rows:
            if len(row) < 3 or row[1] is None:
                continue
            _text, full_id, location, *rest = row
            gaitem_handle = rest[0] if rest else 0

            # Recover quantity from the live inventory entry
            inv = (
                slot.inventory_held
                if location == "held"
                else slot.inventory_storage_box
            )
            from er_save_manager.parser.inventory_ops import _is_key_item

            item_list = inv.key_items if _is_key_item(full_id) else inv.common_items
            qty = 1
            for inv_item in item_list:
                if inv_item.gaitem_handle == gaitem_handle and inv_item.quantity > 0:
                    qty = inv_item.quantity
                    break

            # Recover upgrade level from gaitem entry
            upgrade = 0
            if gaitem_handle in gaitem_map:
                g = gaitem_map[gaitem_handle]
                if (g.gaitem_handle & 0xF0000000) == 0x80000000:
                    upgrade = g.item_id % 100

            item = db.get_item_by_id(full_id)
            reinforcement = (
                getattr(item, "reinforcement", "standard") if item else "standard"
            )
            max_qty = self._max_qty_for_location(item, location) if item else qty
            name = item.name if item else f"0x{full_id:08X}"
            name_label = f"{name} +{upgrade}" if upgrade else name

            item_info = {
                "full_id": full_id,
                "qty": qty,
                "upg": upgrade,
                "location": location,
                "aow_id": 0,
                "is_ashes": "Ashes" in getattr(item, "category_name", "")
                if item
                else False,
                "reinforcement": reinforcement,
                "convergence": is_cnv,
                "max_qty": max_qty,
                "name_label": name_label,
                "base_name": name,
            }
            self.loadout.append(item_info)
            count += 1

        if count:
            self.loadout_changed()
            if on_done:
                on_done()
            show_toast(
                self.parent.winfo_toplevel(),
                f"Added {count} inventory items to loadout "
                f"'{self.loadout_display_name()}'.",
                type="success",
            )
        else:
            notify(self.parent, "No inventory items are currently visible.", "warning")

    # ---- search browser helpers ---------------------------------------------

    def _visible_categories(self) -> list[str]:
        try:
            from er_save_manager.data.item_database import (
                get_categories,
                get_item_database,
            )

            all_cats = get_categories()
            db = get_item_database()
        except Exception:
            return []

        is_co2 = is_seamless_save(self.get_save_path() or "")
        is_cnv = self._is_cnv_save()

        return [
            c
            for c in all_cats
            if (c not in self._SEAMLESS_CATS or is_co2)
            and (c not in self._CONVERGENCE_CATS or is_cnv)
            and (c not in self._CONVERGENCE_HIDDEN_CATS or not is_cnv)
            # Every item of the category may be hidden for this save type
            and db.get_items_by_category(c, is_cnv)
        ]

    def _populate_search_categories(self):
        cats = ["All", *self._visible_categories()]
        self._search_cat_combo.configure(values=cats)
        if self._search_cat_var.get() not in cats:
            self._search_cat_var.set("All")

    def refresh_category_visibility(self):
        """Re-evaluate which categories are visible for the current save.

        Called on save load so Seamless Co-op / Convergence categories unlock
        as soon as the save file is read, without requiring a character to be
        loaded first.
        """
        if self._search_cat_combo is not None:
            self._populate_search_categories()

    def _search_items(self):
        if self._results_listbox is None:
            return
        try:
            from er_save_manager.data.item_database import get_item_database

            db = get_item_database()
            query = self._search_var.get().strip()
            cat = self._search_cat_var.get()

            if not query and cat == "All":
                self._results_items = []
                self._results_listbox.delete(0, tk.END)
                return

            if cat == "All":
                is_cnv = self._is_cnv_save()
                results = db.search_items(query, is_cnv) if query else []
                if not is_cnv:
                    results = [
                        i
                        for i in results
                        if i.category_name not in self._CONVERGENCE_CATS
                    ]
                else:
                    results = [
                        i
                        for i in results
                        if i.category_name not in self._CONVERGENCE_HIDDEN_CATS
                    ]
                if not is_seamless_save(self.get_save_path() or ""):
                    results = [
                        i for i in results if i.category_name not in self._SEAMLESS_CATS
                    ]
            else:
                items = db.get_items_by_category(cat, self._is_cnv_save())
                results = (
                    [i for i in items if query.lower() in i.name.lower()]
                    if query
                    else items
                )

            self._results_items = results[:200]
            self._results_listbox.delete(0, tk.END)
            show_ids = self._dev_option("show_item_ids")
            for item in self._results_items:
                label = item.name + (_item_id_label(item.full_id) if show_ids else "")
                self._results_listbox.insert(tk.END, label)
        except Exception:
            pass

    def _apply_item_selection(self, item) -> None:
        """Apply item selection state - called from listbox and icon browser."""
        from er_save_manager.data.item_database import get_item_database

        item = get_item_database().resolve(item, self._is_cnv_save())
        self.selected_item = item
        self._selected_item_label.configure(
            text=f"Selected: {item.name}",
            text_color=palette.PURPLE_TEXT,
        )

        is_weapon = self.selected_item.category == 0x00000000
        is_armor = self.selected_item.category == 0x10000000
        is_gem = self.selected_item.category == 0x80000000
        is_ashes = "Ashes" in self.selected_item.category_name
        is_upgradable = is_weapon or is_ashes
        reinforcement = (
            getattr(self.selected_item, "reinforcement", "standard")
            if is_weapon
            else "standard"
        )
        aow_allowed = is_weapon and getattr(self.selected_item, "aow_allowed", True)
        affinity_allowed = is_weapon and reinforcement == "standard" and aow_allowed

        if self._quantity_entry:
            max_arrow = getattr(self.selected_item, "max_arrow_quantity", 1)
            is_ammo = is_weapon and max_arrow > 1
            if (is_weapon and not is_ammo) or is_armor or is_gem:
                self.inv_quantity_var.set("1")
                self._quantity_entry.configure(state="disabled")
                self._current_max_num = 1
            else:
                max_num = (
                    max_arrow if is_ammo else getattr(self.selected_item, "max_num", 1)
                )
                self._current_max_num = max_num
                self.inv_quantity_var.set("1")
                self._quantity_entry.configure(
                    state="normal" if max_num > 1 else "disabled"
                )

        if self._upgrade_combo:
            if is_upgradable:
                if is_ashes:
                    cap = _ASH_UPGRADE_CAP
                else:
                    save_path = self.get_save_path() or ""
                    is_convergence_save = ".cnv" in str(save_path).lower()
                    explicit_cap = getattr(self.selected_item, "max_upgrade", -1)
                    if explicit_cap >= 0:
                        cap = explicit_cap
                    elif is_convergence_save and reinforcement in (
                        "standard",
                        "somber",
                    ):
                        cap = 15
                    else:
                        cap = (
                            25
                            if reinforcement == "standard"
                            else 10
                            if reinforcement == "somber"
                            else 0
                        )
                self._upgrade_combo.configure(
                    values=[str(i) for i in range(cap + 1)], state="normal"
                )
                self.inv_upgrade_var.set("0")
            else:
                self._upgrade_combo.configure(values=["0"], state="disabled")
                self.inv_upgrade_var.set("0")

        save_path = self.get_save_path() or ""
        is_convergence_save = ".cnv" in str(save_path).lower()

        if self._affinity_combo:
            if affinity_allowed and (is_convergence_save or self._selected_gem_id):
                weapon_affs = self.selected_item.get_affinities(is_convergence_save)
                affinity_values = weapon_affs or self._affinity_names()
                self._affinity_combo.configure(values=affinity_values, state="normal")
                self.inv_affinity_var.set("Standard")
                self._update_affinity_icon("Standard")
            else:
                self._affinity_combo.configure(state="disabled")
                self.inv_affinity_var.set("Standard")
                self._update_affinity_icon("Standard")

        aow_state = "normal" if aow_allowed else "disabled"
        if self._aow_pick_btn:
            self._aow_pick_btn.configure(state=aow_state)
            self._aow_clear_btn.configure(state=aow_state)
        if not aow_allowed:
            self._clear_aow()

        if self._location_combo:
            self._location_combo.configure(state="normal")

    def _open_custom_item_dialog(self) -> None:
        """Dev option: select an item by raw ID and category, bypassing the database.

        The item is selected like a browser result, so quantity, upgrade, affinity
        and location are set with the normal controls and Add Item writes it.
        """
        from er_save_manager.data.item_database import Item, ItemCategory

        categories = self._CUSTOM_ITEM_CATEGORIES

        from er_save_manager.ui import dialog_style as ds

        dialog = ds.create(self.parent, "Custom ID Item")
        main = ctk.CTkFrame(dialog, fg_color="transparent")
        main.pack(fill="both", expand=True, padx=20, pady=16)
        btn_row = ctk.CTkFrame(main, fg_color="transparent")
        btn_row.pack(side="bottom", fill="x", pady=(16, 0))

        ds.header(main, "Select an item by raw ID")
        ctk.CTkLabel(
            main,
            text=(
                "A full 8-digit hex ID such as 0x400001F4 or 0x01406F40 sets the "
                "category itself. IDs that do not exist in the game can crash it."
            ),
            font=ds.SMALL,
            wraplength=360,
            anchor="w",
            justify="left",
            text_color=ds.INFO,
        ).pack(fill="x", pady=(4, 10))

        form = ds.box(main, pady=(0, 0))

        category_var = ctk.StringVar(value="Goods")
        id_var = ctk.StringVar()
        stack_var = ctk.StringVar(value="1")
        reinforcement_var = ctk.StringVar(value="standard")
        aow_var = ctk.BooleanVar(value=True)

        ctk.CTkLabel(form, text="Category", font=ds.FONT, anchor="w").grid(
            row=0, column=0, sticky="w", padx=(12, 0), pady=(10, 4)
        )
        category_combo = ctk.CTkComboBox(
            form,
            variable=category_var,
            values=list(categories),
            state="readonly",
            width=180,
            font=ds.FONT,
            dropdown_font=ds.FONT,
            command=lambda _v: _on_category(),
        )
        category_combo.grid(row=0, column=1, sticky="w", padx=(16, 12), pady=(10, 4))
        patch_combo_scroll(category_combo)

        ctk.CTkLabel(form, text="Item ID", font=ds.FONT, anchor="w").grid(
            row=1, column=0, sticky="w", padx=(12, 0), pady=4
        )
        id_entry = ctk.CTkEntry(
            form,
            textvariable=id_var,
            width=180,
            font=ds.FONT,
            placeholder_text="Decimal or 0x hex",
        )
        id_entry.grid(row=1, column=1, sticky="w", padx=(16, 12), pady=4)

        ctk.CTkLabel(form, text="Max stack", font=ds.FONT, anchor="w").grid(
            row=2, column=0, sticky="w", padx=(12, 0), pady=4
        )
        stack_entry = ctk.CTkEntry(form, textvariable=stack_var, width=70, font=ds.FONT)
        stack_entry.grid(row=2, column=1, sticky="w", padx=(16, 12), pady=4)

        ctk.CTkLabel(form, text="Reinforcement", font=ds.FONT, anchor="w").grid(
            row=3, column=0, sticky="w", padx=(12, 0), pady=4
        )
        reinforcement_combo = ctk.CTkComboBox(
            form,
            variable=reinforcement_var,
            values=["standard", "somber", "none"],
            state="readonly",
            width=120,
            font=ds.FONT,
            dropdown_font=ds.FONT,
        )
        reinforcement_combo.grid(row=3, column=1, sticky="w", padx=(16, 12), pady=4)
        patch_combo_scroll(reinforcement_combo)

        aow_check = ctk.CTkCheckBox(
            form, text="Allow Ash of War", font=ds.FONT, variable=aow_var
        )
        aow_check.grid(row=4, column=1, sticky="w", padx=(16, 12), pady=(4, 10))

        def _on_category() -> None:
            cat = categories[category_var.get()]
            is_weapon = cat == 0x00000000
            stackable = cat in (0x00000000, 0x40000000)
            stack_entry.configure(state="normal" if stackable else "disabled")
            reinforcement_combo.configure(state="readonly" if is_weapon else "disabled")
            aow_check.configure(state="normal" if is_weapon else "disabled")

        def _parse_id(text: str) -> tuple[int, bool] | None:
            """Return (value, is_full_id) or None if the text is not a number.

            A full ID is 8 hex digits after 0x, or any value above 0x0FFFFFFF.
            Its category bits then apply, and 0 in the top digit means weapon.
            """
            text = text.strip()
            try:
                if text.lower().startswith("0x"):
                    value = int(text, 16)
                    return value, len(text) == 10 or value > 0x0FFFFFFF
                value = int(text)
            except ValueError:
                return None
            return value, value > 0x0FFFFFFF

        def _sync_category_from_id(*_args) -> None:
            """Follow the category bits of a typed full ID (e.g. 0x400001F4)."""
            parsed = _parse_id(id_var.get())
            if parsed is None:
                return
            value, is_full = parsed
            if not is_full or value > 0xFFFFFFFF:
                return
            for label, bits in categories.items():
                if bits == value & 0xF0000000:
                    category_var.set(label)
                    _on_category()
                    return

        id_var.trace_add("write", _sync_category_from_id)

        def _error(message: str) -> None:
            CTkMessageBox.showerror("Custom ID Item", message, parent=dialog)

        def _confirm() -> None:
            parsed = _parse_id(id_var.get())
            if parsed is None:
                _error("Item ID must be a decimal number or 0x hex.")
                return
            value, is_full = parsed
            if not 0 < value <= 0xFFFFFFFF:
                _error("Item ID must be between 1 and 0xFFFFFFFF.")
                return

            if is_full:
                cat = value & 0xF0000000
                if cat not in categories.values():
                    _error(f"Unknown category bits 0x{cat:08X} in the item ID.")
                    return
            else:
                cat = categories[category_var.get()]
            base_id = value & 0x0FFFFFFF
            if base_id == 0:
                _error("Item ID must not be 0.")
                return

            try:
                stack = int(stack_var.get()) if cat in (0x00000000, 0x40000000) else 1
            except ValueError:
                _error("Max stack must be a whole number.")
                return
            if stack < 1:
                _error("Max stack must be at least 1.")
                return

            item = Item(
                id=base_id,
                name=f"Custom 0x{cat | base_id:08X}",
                category=ItemCategory(cat),
                category_name="Custom",
            )
            if cat == 0x00000000:
                item.reinforcement = reinforcement_var.get()
                item.aow_allowed = bool(aow_var.get())
                # A weapon-category item with a stack above 1 is treated as ammo.
                item.max_arrow_quantity = stack
            elif cat == 0x40000000:
                item.max_num = stack

            dialog.destroy()
            self._apply_item_selection(item)

        ds.button(btn_row, "Cancel", dialog.destroy, primary=False).pack(side="right")
        ds.button(btn_row, "Select Item", _confirm, width=110).pack(
            side="right", padx=(0, 8)
        )

        _on_category()
        ds.finish(dialog, self.parent)
        id_entry.focus_set()
        dialog.wait_window()

    def _on_result_select(self, _event=None):
        sel = self._results_listbox.curselection()
        if not sel or sel[0] >= len(self._results_items):
            return
        self._apply_item_selection(self._results_items[sel[0]])

    def _update_browse_state(self) -> None:
        if not hasattr(self, "_browse_btn") or self._browse_btn is None:
            return
        self._search_cat_var.get() if hasattr(self, "_search_cat_var") else "All"
        self._browse_btn.configure(state="normal")

    @reopenable
    def _open_visual_inventory(self) -> None:
        win = self._visual_inventory_win
        if win is not None and win.winfo_exists():
            win.raise_window()
            return

        from er_save_manager.ui.visual_inventory import VisualInventoryBrowser

        self._visual_inventory_win = VisualInventoryBrowser(self.parent, self)

    def _on_affinity_combo_changed(self, value: str) -> None:
        self._update_affinity_icon(value)

    def _update_affinity_icon(self, affinity_name: str) -> None:
        if not self._affinity_icon_lbl:
            return
        try:
            from er_save_manager.data.icon_manager import get_affinity_icon

            img = get_affinity_icon(affinity_name, is_convergence=self._is_cnv_save())
            if img:
                cimg = ctk.CTkImage(img, img, (22, 22))
                self._affinity_icon_lbl.configure(image=cimg)
                self._affinity_icon_lbl._cached_icon = cimg
            else:
                self._affinity_icon_lbl.configure(image=None)
        except Exception:
            self._affinity_icon_lbl.configure(image=None)

    def _update_aow_icon(self, aow_name: str) -> None:
        if not self._aow_icon_lbl:
            return
        try:
            from er_save_manager.data.icon_manager import get_icon

            img = get_icon(aow_name) if aow_name and aow_name != "None" else None
            if img:
                cimg = ctk.CTkImage(img, img, (22, 22))
                self._aow_icon_lbl.configure(image=cimg)
                self._aow_icon_lbl._cached_icon = cimg
            else:
                self._aow_icon_lbl.configure(image=None)
        except Exception:
            self._aow_icon_lbl.configure(image=None)

    def _sync_browse_category(self, category: str) -> None:
        """Called when the icon browser switches category; syncs the add-item dropdown."""
        if hasattr(self, "_search_cat_var"):
            self._search_cat_var.set(category)
            self._search_items()
            self._update_browse_state()

    def _open_icon_browser(self):
        win = self._icon_browser_win
        if win is not None and win.winfo_exists():
            win.raise_window()
            return

        cat = self._search_cat_var.get() if hasattr(self, "_search_cat_var") else "All"
        from er_save_manager.ui.icon_browser import IconBrowser

        settings = self.get_settings() if self.get_settings else None
        dev_icon_export = (
            settings.get("icon_export_enabled", False) if settings else False
        )
        self._icon_browser_win = IconBrowser(
            self.parent, self, initial_category=cat, dev_icon_export=dev_icon_export
        )

    def _pick_aow(self):
        from er_save_manager.ui import dialog_style as ds

        dialog = ds.create(self.parent, "Select Ash of War")
        dialog.resizable(False, True)
        main = ctk.CTkFrame(dialog, fg_color="transparent")
        main.pack(fill=ctk.BOTH, expand=True, padx=20, pady=16)
        btn_row = ctk.CTkFrame(main, fg_color="transparent")
        btn_row.pack(side=ctk.BOTTOM, fill=ctk.X, pady=(12, 0))

        ds.header(main, "Select Ash of War")
        search_var = ctk.StringVar()
        search_entry = ctk.CTkEntry(
            main,
            textvariable=search_var,
            placeholder_text="Search",
            height=32,
            font=ds.FONT,
        )
        search_entry.pack(fill=ctk.X, pady=(10, 8))

        rows = ds.RowList(main, icon_space=30, on_activate=lambda _i: _confirm())
        rows.pack(fill=ctk.BOTH, expand=True)

        gem_items: list = []

        wep_col = (
            getattr(self.selected_item, "wep_type_col", "")
            if self.selected_item
            else ""
        )
        save_path_str = str(self.get_save_path() or "").lower()
        is_convergence_save = ".cnv" in save_path_str

        def _load():
            try:
                from er_save_manager.data.item_database import get_item_database

                db = get_item_database()
                cats = ["Gems", "DLC Gems"]
                if is_convergence_save:
                    cats.append("Convergence Gems")
                gems = {}
                for cat in cats:
                    for g in db.get_items_by_category(cat):
                        g = db.resolve(g, is_convergence_save)
                        gems.setdefault(g.full_id, g)
                gems = list(gems.values())
                if wep_col:
                    gems = [
                        g
                        for g in gems
                        if not g.compatible_wep_types
                        or wep_col in g.compatible_wep_types
                    ]
                return gems
            except Exception:
                return []

        all_gems = _load()

        from er_save_manager.data.icon_manager import get_icon

        def _filter(*_):
            q = search_var.get().lower().strip()
            gem_items.clear()
            gem_items.extend(g for g in all_gems if not q or q in g.name.lower())
            del gem_items[200:]
            rows.set_rows([g.name for g in gem_items])
            rows.load_icons(lambda i: get_icon(gem_items[i].name))

        search_var.trace_add("write", _filter)
        _filter()

        def _confirm():
            if rows.selected is None or rows.selected >= len(gem_items):
                return
            item = gem_items[rows.selected]
            self._selected_gem_id = 0x80000000 | item.id
            weapon_affs = (
                self.selected_item.get_affinities(is_convergence_save)
                if self.selected_item is not None
                else []
            )
            aff_state = (
                "normal"
                if getattr(self.selected_item, "reinforcement", "standard")
                == "standard"
                else "disabled"
            )
            if self.inv_aow_var:
                self.inv_aow_var.set(item.name)
                self._update_aow_icon(item.name)
                if self._aow_label:
                    self._aow_label.configure(text_color=palette.PURPLE_TEXT)
            if (
                self._affinity_combo
                and not is_convergence_save
                and item.allowed_affinities
            ):
                gem_affs = common_affinities(item.allowed_affinities, weapon_affs)
                self._affinity_combo.configure(values=gem_affs, state=aff_state)
                default = (
                    item.default_affinity
                    if item.default_affinity in gem_affs
                    else gem_affs[0]
                )
                self.inv_affinity_var.set(default)
                self._update_affinity_icon(default)
            elif self._affinity_combo:
                gem_affs = common_affinities(
                    item.get_affinities(is_convergence_save), weapon_affs
                )
                if gem_affs:
                    self._affinity_combo.configure(values=gem_affs, state=aff_state)
                    default = (
                        item.default_affinity
                        if item.default_affinity in gem_affs
                        else gem_affs[0]
                    )
                    self.inv_affinity_var.set(default)
                    self._update_affinity_icon(default)
            dialog.destroy()

        ds.button(btn_row, "Cancel", dialog.destroy, primary=False).pack(side=ctk.RIGHT)
        ds.button(btn_row, "Select", _confirm).pack(side=ctk.RIGHT, padx=(0, 8))
        dialog.bind("<Escape>", lambda _e: dialog.destroy())
        ds.finish(dialog, self.parent, width=400, height=480)
        search_entry.focus_set()

    def _clear_aow(self):
        self._selected_gem_id = 0
        if self.inv_aow_var:
            self.inv_aow_var.set("None")
            self._update_aow_icon("None")
        if self._aow_label:
            self._aow_label.configure(text_color=("gray50", "gray60"))
        if self._affinity_combo and self.inv_affinity_var:
            is_cnv = self._is_cnv_save()
            weapon_affs = (
                self.selected_item.get_affinities(is_cnv)
                if self.selected_item is not None
                else []
            )
            values = weapon_affs or self._affinity_names()
            self._affinity_combo.configure(values=values)
            if not is_cnv:
                self._affinity_combo.configure(state="disabled")
            self.inv_affinity_var.set("Standard")
            self._update_affinity_icon("Standard")

    # ---- inventory display --------------------------------------------------

    def refresh_inventory(self):
        self._populate_search_categories()
        self._update_browse_state()
        if self._affinity_combo:
            self._affinity_combo.configure(values=self._affinity_names())
        save_file = self.get_save_file()
        if not save_file:
            notify(self.parent, "Load a save file first.", "warning")
            return

        slot_idx = self.get_char_slot()
        try:
            slot = save_file.characters[slot_idx]
            if not slot or slot.is_empty():
                notify(self.parent, f"Slot {slot_idx + 1} is empty.", "warning")
                return

            gaitem_map = {}
            for g in getattr(slot, "gaitem_map", []):
                if g.gaitem_handle not in (0, 0xFFFFFFFF):
                    gaitem_map[g.gaitem_handle] = g

            filt = self.inv_filter_var.get() if self.inv_filter_var else "All"
            cnv = self._is_cnv_save()
            self._all_rows = []
            self._ids_rendered = self._dev_option("show_item_ids")

            if filt in ("All", "Held") and hasattr(slot, "inventory_held"):
                self._collect_section(
                    "HELD INVENTORY",
                    slot.inventory_held.common_items,
                    gaitem_map,
                    "held",
                    key=False,
                    is_convergence=cnv,
                )
            if filt in ("All", "Key Items") and hasattr(slot, "inventory_held"):
                self._collect_section(
                    "KEY ITEMS (HELD)",
                    slot.inventory_held.key_items,
                    gaitem_map,
                    "held",
                    key=True,
                    is_convergence=cnv,
                )
            if filt in ("All", "Storage") and hasattr(slot, "inventory_storage_box"):
                self._collect_section(
                    "STORAGE BOX",
                    slot.inventory_storage_box.common_items,
                    gaitem_map,
                    "storage",
                    key=False,
                    is_convergence=cnv,
                )
                self._collect_section(
                    "KEY ITEMS (STORAGE)",
                    slot.inventory_storage_box.key_items,
                    gaitem_map,
                    "storage",
                    key=True,
                    is_convergence=cnv,
                )

            self._apply_inv_filter()
            for _cb in list(getattr(self, "_inventory_change_listeners", [])):
                with contextlib.suppress(Exception):
                    _cb()

        except Exception as e:
            CTkMessageBox.showerror(
                "Inventory Refresh Failed",
                f"Failed to refresh inventory:\n{e}",
                parent=self.parent,
            )

    def clear_inventory(self) -> None:
        """Drop the listed rows and tell open inventory windows."""
        self._all_rows = []
        self._apply_inv_filter()
        for _cb in list(self._inventory_change_listeners):
            with contextlib.suppress(Exception):
                _cb()

    def _collect_section(
        self, header, items, gaitem_map, location, key, is_convergence: bool = False
    ):
        from er_save_manager.parser.inventory_ops import _is_key_item

        rows: list[tuple[str, int, str]] = []
        show_ids = self._dev_option("show_item_ids")

        for inv_item in items:
            if inv_item.gaitem_handle == 0 or inv_item.quantity == 0:
                continue
            full_id, upgrade = _decode_inv_item(inv_item, gaitem_map)
            name = _item_name(full_id, upgrade, is_convergence)
            # Items missing from the database are only listed when IDs are shown.
            if not name or (name.startswith("Unknown") and not show_ids):
                continue

            cat = full_id & 0xF0000000
            suffix = f" +{upgrade}" if upgrade > 0 and cat != 0x00000000 else ""
            affinity_label = ""
            if cat == 0x00000000:
                affinity_code = (full_id // 100) % 100
                if affinity_code != 0:
                    affinity_label = f" [{self._affinity_by_code().get(affinity_code, affinity_code)}]"

            loc_tag = "K" if (key or _is_key_item(full_id)) else ""
            text = (
                f"  [{location[0].upper()}{loc_tag}] "
                f"{name}{suffix}{affinity_label}"
                f"  |  Qty: {inv_item.quantity}"
                f"{_item_id_label(full_id) if show_ids else ''}"
            )
            rows.append((text, full_id, location, inv_item.gaitem_handle))

        count = len(rows)
        label = "item" if count == 1 else "items"
        self._all_rows.append((f"  {header}  ({count} {label})", None, None))
        self._all_rows.extend(rows)

    def _apply_inv_filter(self):
        if self.inventory_tree is None:
            return

        query = (
            (self._inv_search_var.get() if self._inv_search_var else "").lower().strip()
        )
        cat_filter = self._inv_cat_var.get() if self._inv_cat_var else "All"

        _CAT_BITS = {
            "Weapons": 0x00000000,
            "Armor": 0x10000000,
            "Talismans": 0x20000000,
            "Goods": 0x40000000,
            "Gems": 0x80000000,
        }
        cat_mask = _CAT_BITS.get(cat_filter)
        sort_mode = self._inv_sort_var.get() if self._inv_sort_var else "Default"

        tree = self.inventory_tree
        tree.delete(*tree.get_children())
        self._item_data = []

        rows: list[tuple[str, int, str, int]] = []
        for text, full_id, location, *rest in self._all_rows:
            # Section header rows; the Location column and filter replace them
            if full_id is None:
                continue
            if cat_mask is not None and (full_id & 0xF0000000) != cat_mask:
                continue
            if query and query not in text.lower():
                continue
            rows.append((text, full_id, location, rest[0] if rest else 0))

        for text, full_id, location, gaitem_handle in sort_inventory_rows(
            rows, sort_mode
        ):
            # iid = index into _item_data
            tree.insert(
                "",
                "end",
                iid=str(len(self._item_data)),
                values=_inventory_columns(text, location),
            )
            self._item_data.append((full_id, location, gaitem_handle))

    # ---- operations ---------------------------------------------------------

    def _resolve_add_location(self, save_file, slot_idx, location: str) -> str:
        """Fall back to storage when held has no free common item slot."""
        if location != "held":
            return location
        try:
            slot = save_file.characters[slot_idx]
            held_full = _first_empty_inv_slot(slot.inventory_held) == -1
            return "storage" if held_full else "held"
        except Exception:
            return location

    def _max_qty_for_location(self, item, location: str) -> int:
        max_arrow = getattr(item, "max_arrow_quantity", 1)
        if location == "storage":
            repo = getattr(item, "max_repository_num", 0)
            if repo > 0:
                return repo
            return max_arrow if max_arrow > 1 else getattr(item, "max_num", 1)
        if max_arrow > 1:
            return max_arrow
        return getattr(item, "max_num", 1)

    def _confirm_supply(self, slot, base_id: int, name: str, added: int) -> bool:
        """Ask before adding more of a limited good than the game hands out.

        Vanilla saves only; True goes ahead.
        """
        if added <= 0 or not _supply_capped(
            self.get_save_file(), self.get_save_path() or "", self._is_cnv_save()
        ):
            return True
        from er_save_manager.data.item_supply import remaining_supply

        left = remaining_supply(slot, base_id)
        if left is None or added <= left:
            return True
        return confirm_warning(
            self.parent,
            SUPPLY_WARNING_SETTING,
            "More Than the Game Hands Out",
            "Online ban risk",
            [
                f"{name}: this character can still find {left} more in this "
                f"playthrough, counting what it owns and has used. Adding "
                f"{added} gives it more than the game hands out.",
                "On a vanilla save played online this can get the account banned.",
            ],
            confirm_text="Add Anyway",
        )

    def _validate_add_item(
        self,
        full_id: int,
        qty: int,
        upgrade: int,
        location: str,
        slot,
        aow_id: int = 0,
        allow_unowned_dlc: bool = False,
    ) -> tuple[bool, str]:
        """Pre-flight validation before calling inventory_ops.add_item.

        allow_unowned_dlc lets Shadow of the Erdtree spells through for a
        character without the DLC (asked for in add_item).
        """
        from er_save_manager.data.item_database import get_item_database
        from er_save_manager.parser.event_flags import EventFlags

        cat = full_id & 0xF0000000
        db = get_item_database()

        # Torrent Regalia require the Tarnished Pack ownership flag.
        base_id = full_id & 0x0FFFFFFF
        if base_id in _TARNISHED_PACK_GATED_BASE_IDS:
            owns_dlc = bool(slot.event_flags) and EventFlags.get_flag(
                slot.event_flags, _TARNISHED_PACK_FLAG
            )
            if not owns_dlc:
                return (
                    False,
                    "This character does not own the Tarnished Pack DLC "
                    "and thus cannot receive this item.",
                )

        if cat == 0x00000000:
            ok, err = self._validate_weapon(db, base_id, upgrade, aow_id)
            if not ok:
                return False, err

        item_for_qty, _level = self._db_item_for(full_id)
        if (
            not allow_unowned_dlc
            and getattr(item_for_qty, "category_name", "") == _DLC_MAGIC_CATEGORY
            and not _owns_sote(slot)
        ):
            return (
                False,
                "This character does not own Shadow of the Erdtree, so it "
                "cannot learn Shadow of the Erdtree spells.",
            )
        if item_for_qty is not None:
            max_qty = self._max_qty_for_location(item_for_qty, location)
            if qty < 1 or qty > max_qty:
                return (
                    False,
                    f"Quantity must be 1-{max_qty} for this item in {location}.",
                )

        return True, ""

    def _validate_weapon(
        self, db, base_id: int, upgrade: int, aow_id: int
    ) -> tuple[bool, str]:
        """Reject weapon, upgrade, affinity and Ash of War combinations the game cannot produce."""
        is_cnv = self._is_cnv_save()
        item = db.get_item_by_id(base_id // 10000 * 10000, is_cnv)
        reinforcement = (
            getattr(item, "reinforcement", "standard") if item else "standard"
        )
        cap = (
            0
            if reinforcement == "none"
            else _weapon_upgrade_cap(item, reinforcement, is_cnv)
        )
        if upgrade < 0 or upgrade > cap:
            return False, f"Upgrade must be 0-{cap} for this weapon."

        affinity_code = (base_id // 100) % 100
        affinity = self._affinity_by_code().get(affinity_code, f"#{affinity_code}")
        # Vanilla only infuses through an Ash of War, so an infused weapon
        # without one cannot be obtained in game.
        if not is_cnv and affinity_code != 0 and not aow_id:
            return (
                False,
                "In the base game a weapon can only be infused by applying "
                "an Ash of War. Select an Ash of War or use Standard.",
            )
        if item is None:
            return True, ""

        weapon_affs = item.get_affinities(is_cnv)
        if affinity_code != 0 and weapon_affs and affinity not in weapon_affs:
            return False, f"{item.name} cannot have the {affinity} affinity."

        if aow_id:
            if not item.aow_allowed:
                return False, f"{item.name} does not accept an Ash of War."
            gem = db.get_item_by_id(aow_id, is_cnv)
            if gem is not None:
                if (
                    gem.compatible_wep_types
                    and item.wep_type_col not in gem.compatible_wep_types
                ):
                    return False, f"{gem.name} cannot be applied to {item.name}."
                gem_affs = gem.get_affinities(is_cnv)
                if gem_affs and affinity not in gem_affs:
                    return (
                        False,
                        f"{gem.name} does not allow the {affinity} affinity.",
                    )
        return True, ""

    def _get_current_item_info(self) -> dict:
        """Read the add controls for the selected item.

        Raises ValueError, naming the field, for a quantity or upgrade that is
        not a whole number or is outside the item's range.
        """
        full_id = self.selected_item.full_id
        cat = full_id & 0xF0000000
        is_weapon = cat == 0x00000000
        is_armor = cat == 0x10000000
        is_gem = cat == 0x80000000
        is_ashes = "Ashes" in self.selected_item.category_name

        name = self.selected_item.name
        location = self.inv_location_var.get()
        max_qty_for_item = self._max_qty_for_location(self.selected_item, location)

        max_arrow = getattr(self.selected_item, "max_arrow_quantity", 1)
        is_ammo = is_weapon and max_arrow > 1
        if (is_weapon or is_armor or is_gem) and not is_ammo:
            qty = 1
        else:
            qty = _parse_whole(self.inv_quantity_var.get(), "Quantity")
            if not 1 <= qty <= max_qty_for_item:
                raise ValueError(
                    f"Quantity must be 1-{max_qty_for_item} for {name} in {location}."
                )

        upg = 0
        if is_weapon or is_ashes:
            upg = _parse_whole(self.inv_upgrade_var.get(), "Upgrade")
            # Derived from the item: the visual picker sets selected_item
            # without going through this editor's form.
            reinforcement = getattr(self.selected_item, "reinforcement", "standard")
            if is_ashes:
                cap = _ASH_UPGRADE_CAP
            elif reinforcement == "none":
                cap = 0
            else:
                cap = _weapon_upgrade_cap(
                    self.selected_item, reinforcement, self._is_cnv_save()
                )
            if not 0 <= upg <= cap:
                raise ValueError(f"Upgrade must be 0-{cap} for {name}.")

        if is_ashes and upg > 0:
            cat_bits = full_id & 0xF0000000
            base = full_id & 0x0FFFFFFF
            full_id = cat_bits | (base + upg)
            upg = 0

        affinity_label = ""
        affinity_code = 0
        if is_weapon:
            affinity_name = self.inv_affinity_var.get()
            affinity_code = next(
                (c for c, n in self._affinities() if n == affinity_name), 0
            )
            cat_bits = full_id & 0xF0000000
            base = full_id & 0x0FFFFFFF
            full_id = cat_bits | (base + affinity_code * 100)
            if affinity_code != 0:
                affinity_label = f" ({affinity_name})"

        name_label = (
            f"{self.selected_item.name}" + (f" +{upg}" if upg else "") + affinity_label
        )

        return {
            "full_id": full_id,
            "qty": qty,
            "upg": upg,
            "location": location,
            "aow_id": self._selected_gem_id,
            "is_ashes": is_ashes,
            "reinforcement": "ash"
            if is_ashes
            else getattr(self.selected_item, "reinforcement", "standard"),
            "convergence": self._is_cnv_save(),
            "max_qty": max_qty_for_item,
            "name_label": name_label,
            "base_name": self.selected_item.name,
        }

    def _db_item_for(self, full_id: int):
        """Return (database item, spirit ash level) for a full item id.

        Weapon ids carry affinity and upgrade in the low four digits, so the
        lookup uses the base weapon. A spirit ash id is the base ash id plus
        its upgrade level; the level returned can exceed the +10 cap, so
        callers can name the bad level. Ash base ids are 1000 apart.
        """
        from er_save_manager.data.item_database import get_item_database

        db = get_item_database()
        is_cnv = self._is_cnv_save()
        cat = full_id & 0xF0000000
        if cat == 0x00000000:
            base = (full_id & 0x0FFFFFFF) // 10000 * 10000
            return db.get_item_by_id(base, is_cnv), 0
        item = db.get_item_by_id(full_id, is_cnv)
        if item is not None or cat != 0x40000000:
            return item, 0
        for level in range(1, 100):
            base_item = db.get_item_by_id(full_id - level, is_cnv)
            if base_item is not None and "Ashes" in base_item.category_name:
                return base_item, level
        return None, 0

    def _check_loadout_entry(self, entry) -> tuple[dict | None, str]:
        """Re-check one stored loadout entry against the item database.

        Returns (entry rebuilt from the database, "") or (None, reason). The
        stack cap, reinforcement and names come from the database, never from
        the entry. Unknown ids pass only while the custom ID dev option is on.
        """
        from er_save_manager.data.item_database import get_item_database

        if not isinstance(entry, dict):
            return None, f"not an item entry: {entry!r:.40}"

        def whole(key, default):
            value = entry.get(key, default)
            if value is None:
                value = default
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"{key} must be a whole number, got {value!r:.20}")
            return value

        try:
            full_id = whole("full_id", None)
            qty = whole("qty", 1)
            upg = whole("upg", 0)
            aow_id = whole("aow_id", 0)
            stored_max = whole("max_qty", 1)
        except ValueError as e:
            return None, str(e)
        if not 0 < full_id <= 0xFFFFFFFF:
            return None, f"full_id {full_id} is not an item id"
        location = entry.get("location", "held")
        if location not in ("held", "storage"):
            return None, f"location must be held or storage, got {location!r:.20}"

        cat = full_id & 0xF0000000
        item, level = self._db_item_for(full_id)
        if item is None:
            if not self._dev_option("custom_item_adder"):
                return None, f"unknown item id 0x{full_id:08X}"
            if not 1 <= qty <= max(1, stored_max):
                return None, f"quantity {qty} is above its max stack"
            return dict(entry, qty=qty, upg=upg, aow_id=aow_id), ""

        is_ashes = "Ashes" in item.category_name
        if is_ashes:
            level += upg
            if upg < 0 or level > _ASH_UPGRADE_CAP:
                return None, f"Spirit Ash upgrade must be 0-{_ASH_UPGRADE_CAP}"
            full_id = item.full_id + level
            upg = 0
        elif cat == 0x00000000:
            if full_id % 100:
                return None, "full_id carries an upgrade level; use upg"
            if aow_id:
                gem = get_item_database().get_item_by_id(aow_id, self._is_cnv_save())
                if gem is None or (aow_id & 0xF0000000) != 0x80000000:
                    return None, f"unknown Ash of War id 0x{aow_id:08X}"
            ok, err = self._validate_weapon(
                get_item_database(), full_id & 0x0FFFFFFF, upg, aow_id
            )
            if not ok:
                return None, err
        elif upg or aow_id:
            return None, "only weapons and Spirit Ashes take an upgrade"

        max_qty = self._max_qty_for_location(item, location)
        if not 1 <= qty <= max_qty:
            return None, f"quantity {qty} is outside 1-{max_qty} for {location}"

        shown = level if is_ashes else upg
        return {
            "full_id": full_id,
            "qty": qty,
            "upg": upg,
            "location": location,
            "aow_id": aow_id if cat == 0x00000000 else 0,
            "is_ashes": is_ashes,
            "reinforcement": "ash"
            if is_ashes
            else getattr(item, "reinforcement", "standard"),
            "convergence": self._is_cnv_save(),
            "max_qty": max_qty,
            "name_label": f"{item.name} +{shown}" if shown else item.name,
            "base_name": item.name,
        }, ""

    def _check_loadout(self, entries: list) -> tuple[list[dict], list[str]]:
        """Split loadout entries into usable ones and "label: reason" lines."""
        kept: list[dict] = []
        dropped: list[str] = []
        for i, entry in enumerate(entries, 1):
            checked, reason = self._check_loadout_entry(entry)
            if checked is not None:
                kept.append(checked)
                continue
            label = entry.get("name_label") if isinstance(entry, dict) else None
            dropped.append(
                f"{label if isinstance(label, str) else f'Entry {i}'}: {reason}"
            )
        return kept, dropped

    def _read_add_fields(self) -> dict | None:
        """_get_current_item_info, or None after showing the field error."""
        try:
            return self._get_current_item_info()
        except ValueError as e:
            CTkMessageBox.showerror("Add Item", str(e), parent=self.parent)
            return None

    def _process_single_add(self, save_file, slot_idx, slot, item_info: dict) -> dict:
        full_id = item_info["full_id"]
        qty = item_info["qty"]
        upg = item_info["upg"]
        location = item_info["location"]
        db_item, _level = self._db_item_for(full_id)
        max_qty = (
            self._max_qty_for_location(db_item, location)
            if db_item is not None
            else item_info.get("max_qty", 1)
        )
        name_label = item_info.get("base_name", "item")

        from er_save_manager.parser.inventory_ops import (
            _direct_handle,
            _find_gaitem_by_item,
            _is_key_item,
            _needs_gaitem,
            add_item,
            set_quantity,
        )

        found_handle = None
        inv = slot.inventory_held if location == "held" else slot.inventory_storage_box

        if not _needs_gaitem(full_id):
            found_handle = _direct_handle(full_id)
        # The handle only matters for stacking
        elif max_qty > 1:
            gaitem_idx, g = _find_gaitem_by_item(slot, full_id, inventory=inv)
            if gaitem_idx != -1 and g:
                found_handle = g.gaitem_handle

        existing_qty = 0

        if found_handle and max_qty > 1:
            item_list = inv.key_items if _is_key_item(full_id) else inv.common_items
            for it in item_list:
                if getattr(it, "gaitem_handle", 0) == found_handle and it.quantity > 0:
                    existing_qty = it.quantity
                    break

        if existing_qty > 0 and max_qty > 1:
            new_total = existing_qty + qty
            if new_total > max_qty:
                raise ValueError(
                    f"Your selected quantity ({qty}) exceeds the max stack size since you already have ({existing_qty}) of {name_label} in your inventory. Max for {location} is {max_qty}. Lower it or change the location to storage"
                )

            set_quantity(save_file, slot_idx, full_id, new_total, location)
            _sync_slot_counters(save_file, slot_idx, full_id)
            return {"stacked": True, "qty": new_total, "location": location}

        ok, err = self._validate_add_item(
            full_id,
            qty,
            upg,
            location,
            slot,
            item_info.get("aow_id", 0),
            item_info.get("allow_unowned_dlc", False),
        )
        if not ok:
            raise ValueError(err)

        res = add_item(
            save_file,
            slot_idx,
            full_id,
            qty,
            location,
            upgrade=upg,
            gem_full_id=item_info.get("aow_id", 0),
            reinforcement=item_info.get("reinforcement", "standard"),
            convergence=item_info.get("convergence", False),
        )
        _apply_item_event_flags(save_file, slot_idx, full_id, True)
        _sync_slot_counters(save_file, slot_idx, full_id)
        _bump_matchmaking_level(
            save_file,
            slot_idx,
            full_id,
            upg,
            item_info.get("reinforcement", "standard"),
        )

        return {"stacked": False, "qty": res["quantity"], "location": res["location"]}

    def add_to_loadout(self):
        if not self.selected_item:
            notify(self.parent, "Select an item from the browser first.", "warning")
            return

        item_info = self._read_add_fields()
        if item_info is None:
            return
        self.loadout.append(item_info)
        self.loadout_changed()
        show_toast(
            self.parent.winfo_toplevel(),
            f"Added {item_info['name_label']} to loadout "
            f"'{self.loadout_display_name()}'.",
            type="success",
        )

    def open_loadouts(self):
        if raise_existing_window(self._loadout_win):
            return
        self._loadout_win = LoadoutManagerWindow(self.parent, self)

    # ---- loadout state ------------------------------------------------------

    def loadout_display_name(self) -> str:
        return self.loadout_name if self.loadout_name is not None else "Unsaved draft"

    def loadout_changed(self) -> None:
        """Save the working loadout and refresh everything showing it.

        A saved loadout is written back to loadouts.json, the draft to its
        own file, so there is no separate save step to forget.
        """
        try:
            if self.loadout_name is not None:
                loadouts = read_loadouts()
                loadouts[self.loadout_name] = self.loadout
                write_loadouts(loadouts)
            else:
                _write_json(_loadout_draft_path(), self.loadout)
        except OSError as e:
            CTkMessageBox.showerror(
                "Loadout", f"Could not save the loadout:\n{e}", parent=self.parent
            )
        self._notify_loadout()

    def open_loadout(self, name: str | None) -> None:
        """Make a saved loadout (or the draft, for None) the working one."""
        if name is None:
            self.loadout = _read_json(_loadout_draft_path(), list)
        else:
            self.loadout = list(read_loadouts().get(name, []))
        self.loadout_name = name
        self._notify_loadout()

    def _notify_loadout(self) -> None:
        for callback in list(self._loadout_listeners):
            with contextlib.suppress(Exception):
                callback()
        self._update_loadout_mode_ui()

    def _update_loadout_mode_ui(self) -> None:
        """Mark the add buttons while Loadout Mode is on.

        Relabeled and in the loadout color, so it is clear items go to the
        loadout, not the save; the Loadouts button shows its item count. The
        add panel has no spare height or width for a separate status line.
        """
        if self._loadouts_btn is None:
            return
        on = self.loadout_mode_var.get()
        style_add_buttons(self._add_item_btn, self._batch_add_btn, on)
        self._loadouts_btn.configure(
            text=f"Loadouts ({len(self.loadout)})" if on else "Loadouts..."
        )

    def add_item(self):
        if not self.selected_item:
            notify(self.parent, "Select an item from the browser first.", "warning")
            return

        if self.loadout_mode_var.get():
            self.add_to_loadout()
            return

        save_file = self.get_save_file()
        if not save_file:
            notify(self.parent, "Load a save file first.", "warning")
            return

        slot_idx = self.get_char_slot()
        item_info = self._read_add_fields()
        if item_info is None:
            return

        resolved_location = self._resolve_add_location(
            save_file, slot_idx, item_info["location"]
        )
        if resolved_location != item_info["location"]:
            item_info["location"] = resolved_location
            self.inv_location_var.set(resolved_location)

        full_id = item_info["full_id"]
        db_item, _level = self._db_item_for(full_id)
        if getattr(
            db_item, "category_name", ""
        ) == _DLC_MAGIC_CATEGORY and not _owns_sote(save_file.characters[slot_idx]):
            if not _confirm_dlc_spell(self.parent):
                return
            item_info["allow_unowned_dlc"] = True
        if (full_id & 0xF0000000) == 0x40000000:
            slot = save_file.characters[slot_idx]
            base_id = full_id & 0x0FFFFFFF
            owned = _owned_flask_names(slot, base_id)
            if owned and not _confirm_second_flask(self.parent, owned):
                return
            if not self._confirm_supply(
                slot, base_id, item_info["base_name"], item_info["qty"]
            ):
                return
            db_item, _level = self._db_item_for(full_id)
            if (
                db_item is not None
                and db_item.max_num == 1
                and _other_location_qty(slot, base_id, item_info["location"])
                and not _confirm_second_copy(
                    self.parent, db_item.name, item_info["location"]
                )
            ):
                return

        try:
            self.ensure_mutable()
            self._create_backup(save_file, slot_idx, "add_item")

            slot = save_file.characters[slot_idx]
            res = self._process_single_add(save_file, slot_idx, slot, item_info)

            save_file.recalculate_checksums()
            save_path = self.get_save_path()
            if save_path:
                save_file.to_file(Path(save_path))

            self.refresh_inventory()
            if self._on_inventory_changed:
                self._on_inventory_changed()

            note = " (stacked)" if res.get("stacked") else ""
            loc_note = (
                " (held full, sent to storage)"
                if res["location"] != self.inv_location_var.get()
                else ""
            )
            msg = f"Added {item_info['name_label']} x{res['qty']} to {res['location']}{note}{loc_note}."
            show_toast(
                self.parent.winfo_toplevel(),
                msg,
                type="success",
            )
        except Exception as e:
            CTkMessageBox.showerror(
                "Add Item Failed", f"Failed to add item:\n{e}", parent=self.parent
            )

    def batch_add_category(self, cat=None, parent_window=None):
        if parent_window is None:
            parent_window = self.parent
        if not cat:
            cat = self._search_cat_var.get()
        from er_save_manager.data.item_database import get_item_database

        db = get_item_database()
        cats = self._visible_categories() if cat == "All" else [cat]
        is_cnv = self._is_cnv_save()
        listed = [item for c in cats for item in db.get_items_by_category(c, is_cnv)]
        items = [item for item in listed if _batch_excluded(item) is None]
        with_flasks = any(i.category_name == "Flasks" for i in listed)
        if not items and not with_flasks:
            return

        try:
            target_qty = _parse_whole(self.inv_quantity_var.get(), "Quantity")
            target_upg = _parse_whole(self.inv_upgrade_var.get(), "Upgrade")
        except ValueError as e:
            CTkMessageBox.showerror("Batch Add", str(e), parent=parent_window)
            return
        if target_qty < 1 or target_upg < 0:
            CTkMessageBox.showerror(
                "Batch Add",
                "Quantity must be at least 1 and Upgrade at least 0.",
                parent=parent_window,
            )
            return

        is_loadout = self.loadout_mode_var.get()
        if is_loadout and not items:
            notify(
                parent_window,
                "Flasks are not batch added to loadouts: the flask a character "
                "needs depends on the flasks it already has.",
                "warning",
            )
            return
        flask_note = (
            "Each flask kind the character lacks (Crimson, Cerulean, "
            "Wondrous Physick) gets one flask at +0; owned flasks stay as "
            "they are."
        )
        save_file = self.get_save_file()
        supply_capped = False
        if is_loadout:
            question = (
                f"Batch add all {len(items)} items from every category to the loadout?"
                if cat == "All"
                else f"Batch add all {len(items)} items from '{cat}' to the loadout?"
            )
            if not CTkMessageBox.askyesno("Batch Add", question, parent=parent_window):
                return
        else:
            if not save_file:
                notify(parent_window, "Load a save file first.", "warning")
                return
            online = _supply_capped(
                save_file, self.get_save_path() or "", self._is_cnv_save()
            )
            if cat == "All":
                question = (
                    f"Add all {len(items)} items from every category to this "
                    "character's inventory?"
                )
            elif items:
                question = f"Add all {len(items)} items from '{cat}' to this character?"
            else:
                question = "Add the flasks this character lacks?"
            points = []
            if cat == "All":
                points.append("This fills most of the inventory.")
                points.append(
                    "Second forms of an item (restored Great Runes and "
                    "similar) are left out."
                )
            if with_flasks:
                points.append(flask_note)
            points.append(
                "A backup is made first. Undo it from the message after the "
                "add, or in the Backup Manager."
            )
            confirmed, supply_capped, skip_owned = _confirm_batch_add(
                parent_window,
                "Add All Items" if cat == "All" else "Batch Add",
                question,
                points,
                online,
                "Add All" if cat == "All" else "Add",
            )
            if not confirmed:
                return

        if is_loadout:
            count = 0
            for item in items:
                location = self.inv_location_var.get()
                max_qty = self._max_qty_for_location(item, location)
                item_qty = min(target_qty, max_qty)
                item_info = {
                    "full_id": item.full_id,
                    "qty": item_qty,
                    "upg": 0,
                    "location": location,
                    "aow_id": 0,
                    "is_ashes": "Ashes" in getattr(item, "category_name", ""),
                    "reinforcement": getattr(item, "reinforcement", "standard"),
                    "convergence": self._is_cnv_save(),
                    "max_qty": max_qty,
                    "name_label": item.name,
                    "base_name": item.name,
                }
                self.loadout.append(item_info)
                count += 1
            self.loadout_changed()
            show_toast(
                self.parent.winfo_toplevel(),
                f"Added {count} items from {cat} to loadout "
                f"'{self.loadout_display_name()}'.",
                type="success",
            )
            return

        slot_idx = self.get_char_slot()
        try:
            slot = save_file.characters[slot_idx]
        except Exception:
            return

        try:
            self.ensure_mutable()
            self._create_backup(save_file, slot_idx, "batch_add_category")

            is_cnv = self._is_cnv_save()
            success = 0
            skipped: dict[str, int] = {}
            total = len(items) + (len(_FLASK_KINDS) if with_flasks else 0)
            with _BatchProgress(
                parent_window, "Batch Add", "Adding items", total
            ) as progress:
                for item in items:
                    progress.tick(item.name)
                    location = self._resolve_add_location(
                        save_file, slot_idx, self.inv_location_var.get()
                    )
                    max_qty = self._max_qty_for_location(item, location)
                    item_qty = min(target_qty, max_qty)
                    if (
                        skip_owned
                        and item.category != 0x40000000
                        and "Ammo" not in getattr(item, "category_name", "")
                        and owns_item(slot, item.full_id)
                    ):
                        key = "already owned"
                        skipped[key] = skipped.get(key, 0) + 1
                        continue
                    if item.category == 0x40000000:
                        reason, item_qty = _batch_goods_qty(
                            slot, item, location, item_qty, max_qty, supply_capped
                        )
                        if reason:
                            skipped[reason] = skipped.get(reason, 0) + 1
                            continue
                    item_upg = 0
                    if target_upg > 0 and (
                        item.category == 0x00000000
                        or "Ashes" in getattr(item, "category_name", "")
                    ):
                        reinforcement = getattr(item, "reinforcement", "standard")
                        cap = 25 if reinforcement == "standard" else 10
                        if is_cnv and reinforcement in ("standard", "somber"):
                            cap = 15
                        explicit_cap = getattr(item, "max_upgrade", -1)
                        if explicit_cap >= 0:
                            cap = explicit_cap
                        if reinforcement == "none":
                            cap = 0
                        item_upg = min(target_upg, cap)

                    item_info = {
                        "full_id": item.full_id,
                        "qty": item_qty,
                        "upg": item_upg,
                        "location": location,
                        "aow_id": 0,
                        "is_ashes": "Ashes" in getattr(item, "category_name", ""),
                        "reinforcement": getattr(item, "reinforcement", "standard"),
                        "convergence": is_cnv,
                        "max_qty": max_qty,
                        "name_label": f"{item.name} +{item_upg}"
                        if item_upg
                        else item.name,
                        "base_name": item.name,
                    }
                    try:
                        self._process_single_add(save_file, slot_idx, slot, item_info)
                        success += 1
                    except Exception as e:
                        reason = str(e)
                        if "already present" in reason:
                            reason = "already in the inventory"
                        elif "exceeds the max stack" in reason:
                            reason = "stack already at its max"
                        elif "Shadow of the Erdtree" in reason:
                            reason = "Shadow of the Erdtree spell, DLC not owned"
                        skipped[reason] = skipped.get(reason, 0) + 1

                if with_flasks:
                    for kind, flask_id, qty in _flask_batch_plan(slot):
                        progress.tick(kind)
                        if flask_id is None:
                            key = "flask of that kind already owned"
                            skipped[key] = skipped.get(key, 0) + 1
                            continue
                        flask = db.get_item_by_id(0x40000000 | flask_id)
                        try:
                            self._process_single_add(
                                save_file,
                                slot_idx,
                                slot,
                                {
                                    "full_id": 0x40000000 | flask_id,
                                    "qty": qty,
                                    "upg": 0,
                                    "location": "held",
                                    "aow_id": 0,
                                    "is_ashes": False,
                                    "reinforcement": "standard",
                                    "convergence": is_cnv,
                                    "max_qty": qty,
                                    "name_label": flask.name if flask else kind,
                                    "base_name": flask.name if flask else kind,
                                },
                            )
                            success += 1
                        except Exception as e:
                            skipped[str(e)] = skipped.get(str(e), 0) + 1

            save_file.recalculate_checksums()
            save_path = self.get_save_path()
            if save_path:
                save_file.to_file(Path(save_path))

            self.refresh_inventory()
            if self._on_inventory_changed:
                self._on_inventory_changed()

            if skipped:
                lines = [
                    f"{n} x {reason}"
                    for reason, n in sorted(skipped.items(), key=lambda kv: -kv[1])
                ]
                from er_save_manager.ui import undo as undo_mod

                undo = undo_mod.offer(self.parent.winfo_toplevel())
                if CTkMessageBox._create_dialog(
                    parent_window,
                    "Batch Add",
                    f"Added {success} items from {cat}. Skipped "
                    f"{sum(skipped.values())}:\n{_list_lines(lines)}",
                    icon_type="warning",
                    buttons=[("OK", False)] + ([("Undo", True)] if undo else []),
                    cancel_value=False,
                ):
                    undo[1]()
            else:
                show_toast(
                    self.parent.winfo_toplevel(),
                    f"Batch added {success} items from {cat}.",
                    type="success",
                )
        except Exception as e:
            CTkMessageBox.showerror(
                "Batch Add Failed", f"Batch Add Failed:\n{e}", parent=parent_window
            )

    def remove_item(self):
        result = self._get_forced_or_listbox()
        if result is None:
            notify(self.parent, "Select an item to remove.", "warning")
            return
        full_id, location, gaitem_handle = result
        item_label = f"0x{full_id:08X}"
        if self._forced_selection is None and self.inventory_tree:
            sel = self.inventory_tree.selection()
            if sel:
                item_label = self.inventory_tree.set(sel[0], "item")

        save_file = self.get_save_file()
        slot_idx = self.get_char_slot()
        # Equipment slots refer to the held inventory; a stored copy of a
        # good shares the handle of the held one but is never equipped
        equipped = False
        if location == "held":
            with contextlib.suppress(Exception):
                equipped = gaitem_handle in _equipped_handles(
                    save_file.characters[slot_idx]
                )

        if equipped:
            confirmed = CTkMessageBox._create_dialog(
                self.parent,
                "Remove Equipped Item",
                f"{item_label} is equipped. Unequip it and remove it from "
                f"{location}?\n\n" + _UNEQUIP_NOTE,
                icon_type="warning",
                buttons=[("Unequip and Remove", True), ("Cancel", False)],
                cancel_value=False,
            )
        else:
            confirmed = CTkMessageBox.askyesno(
                "Confirm Remove",
                f"Remove this item from {location}?\n\n{item_label}",
                parent=self.parent,
            )
        if not confirmed:
            return

        try:
            self.ensure_mutable()
            if equipped:
                from er_save_manager.parser.equip_ops import unequip

                # Checked before the backup: nothing is written when the slot
                # cannot be emptied
                slot = save_file.characters[slot_idx]
                if _unequip_blocked(slot, {gaitem_handle}):
                    CTkMessageBox.showerror(
                        "Remove Equipped Item",
                        f"{item_label} {_NO_PLACEHOLDER}.",
                        parent=self.parent,
                    )
                    return
            self._create_backup(save_file, slot_idx, "remove_item")
            if equipped:
                unequip(save_file, slot_idx, {gaitem_handle})

            from er_save_manager.parser.inventory_ops import remove_item

            remove_item(save_file, slot_idx, full_id, location)

            _apply_item_event_flags(save_file, slot_idx, full_id, False)
            _sync_slot_counters(save_file, slot_idx, full_id)

            save_file.recalculate_checksums()
            save_path = self.get_save_path()
            if save_path:
                save_file.to_file(Path(save_path))

            self.refresh_inventory()
            if self._on_inventory_changed:
                self._on_inventory_changed()
            show_toast(
                self.parent.winfo_toplevel(),
                "Item removed.",
                type="success",
            )
        except Exception as e:
            CTkMessageBox.showerror(
                "Remove Item Failed", f"Failed to remove item:\n{e}", parent=self.parent
            )

    def batch_remove_category(
        self, cat: str, location: str, parent_window=None
    ) -> None:
        """Remove every item of a given category from one inventory location.

        cat: category name, or "All" to clear the entire location.
        location: "held" or "storage" - only that inventory is touched.
        """
        if parent_window is None:
            parent_window = self.parent

        save_file = self.get_save_file()
        if not save_file:
            notify(parent_window, "Load a save file first.", "warning")
            return

        slot_idx = self.get_char_slot()
        try:
            slot = save_file.characters[slot_idx]
        except Exception:
            return
        if slot.is_empty():
            notify(parent_window, "This character slot is empty.", "warning")
            return

        from er_save_manager.data.item_database import get_item_database

        db = get_item_database()

        def _row_category(full_id: int) -> str | None:
            item = db.get_item_by_id(full_id)
            if item is None and (full_id & 0xF0000000) == 0x00000000:
                base_id = (full_id & 0x0FFFFFFF) // 10000 * 10000
                item = db.get_item_by_id(base_id)
            return item.category_name if item else None

        matches = [
            row
            for row in self._all_rows
            if row[1] is not None
            and row[2] == location
            and (cat == "All" or _row_category(row[1]) == cat)
        ]

        if not matches:
            notify(
                parent_window,
                f"No items found in {location} inventory for '{cat}'.",
                "info",
            )
            return

        if cat == "All":
            confirm_msg = (
                f"This will remove ALL {len(matches)} items from your "
                f"{location.upper()} inventory."
                f"\n\nAre you sure you want to continue?"
            )
        else:
            confirm_msg = (
                f"Batch remove all {len(matches)} items from '{cat}' in {location}?"
            )

        # Equipment slots refer to the held inventory only
        equipped = _equipped_handles(slot) if location == "held" else set()
        worn = {row[3] for row in matches if len(row) > 3 and row[3] in equipped}
        unequip_handles: set[int] = set()
        stuck = 0
        if worn:
            choice = CTkMessageBox._create_dialog(
                parent_window,
                "Batch Remove",
                f"{confirm_msg}\n\n{len(worn)} of them are equipped. Unequip "
                "them and remove them too, or keep them?\n\n" + _UNEQUIP_NOTE,
                icon_type="warning",
                buttons=[
                    ("Unequip and Remove", "unequip"),
                    ("Keep Equipped", "keep"),
                    ("Cancel", None),
                ],
                cancel_value=None,
            )
            if choice is None:
                return
            if choice == "unequip":
                blocked = _unequip_blocked(slot, worn)
                unequip_handles = worn - blocked
                stuck = len(blocked)
            # Equipped items that stay equipped are not removed
            matches = [
                row
                for row in matches
                if len(row) <= 3 or row[3] not in worn or row[3] in unequip_handles
            ]
            if not matches:
                notify(parent_window, "Nothing left to remove.", "info")
                return
        elif not CTkMessageBox.askyesno(
            "Batch Remove", confirm_msg, parent=parent_window
        ):
            return

        try:
            self.ensure_mutable()
            self._create_backup(save_file, slot_idx, "batch_remove_category")
            if unequip_handles:
                from er_save_manager.parser.equip_ops import unequip

                unequip(save_file, slot_idx, unequip_handles)

            from er_save_manager.parser.inventory_ops import remove_item

            success = 0
            errors = []
            with _BatchProgress(
                parent_window, "Batch Remove", "Removing items", len(matches)
            ) as progress:
                for row in matches:
                    progress.tick(_inventory_columns(row[0], row[2])[1])
                    full_id = row[1]
                    try:
                        remove_item(save_file, slot_idx, full_id, location)
                        _apply_item_event_flags(save_file, slot_idx, full_id, False)
                        _sync_slot_counters(save_file, slot_idx, full_id)
                        success += 1
                    except Exception as e:
                        errors.append(f"0x{full_id:08X}: {e}")

            save_file.recalculate_checksums()
            save_path = self.get_save_path()
            if save_path:
                save_file.to_file(Path(save_path))

            self.refresh_inventory()
            if self._on_inventory_changed:
                self._on_inventory_changed()

            kept_note = (
                f" {stuck} equipped item(s) stayed: no Unarmed entry, or no "
                "held inventory room for a bare armor entry."
                if stuck
                else ""
            )
            show_toast(
                self.parent.winfo_toplevel(),
                f"Batch removed {success} items from {cat} ({location}).{kept_note}",
                type="warning" if stuck else "success",
            )
            if errors:
                CTkMessageBox.showwarning(
                    "Batch Remove",
                    f"{len(errors)} item(s) failed to remove:\n"
                    + "\n".join(errors[:10]),
                    parent=parent_window,
                )
        except Exception as e:
            CTkMessageBox.showerror(
                "Batch Remove Failed",
                f"Batch Remove Failed:\n{e}",
                parent=parent_window,
            )

    @reopenable
    def open_auto_refill(self):
        save_file = self.get_save_file()
        if save_file is None:
            notify(self.parent, "Load a save file first.", "warning")
            return
        slot_idx = self.get_char_slot()
        from er_save_manager.editors.auto_refill import read_entries, write_entries
        from er_save_manager.ui.dialogs.auto_refill_dialog import show_auto_refill

        entries = read_entries(save_file, slot_idx)
        if not entries:
            notify(
                self.parent,
                "This character has no items with an Auto-refill setting yet.",
                "info",
            )
            return

        def apply(changed) -> bool:
            try:
                self.ensure_mutable()
                self._create_backup(save_file, slot_idx, "auto_refill")
                write_entries(save_file, slot_idx, changed)
                save_file.recalculate_checksums()
                save_path = self.get_save_path()
                if save_path:
                    save_file.to_file(Path(save_path))
            except Exception as e:
                CTkMessageBox.showerror(
                    "Auto-refill Not Saved",
                    f"Failed to save Auto-refill:\n{e}",
                    parent=self.parent,
                )
                return False
            return True

        show_auto_refill(self.parent, entries, bool(save_file.is_convergence), apply)

    def set_quantity(self):
        result = self._get_forced_or_listbox()
        if result is None:
            notify(self.parent, "Select an item first.", "warning")
            return
        full_id, location, gaitem_handle = result
        cat = full_id & 0xF0000000

        max_qty = None
        try:
            from er_save_manager.data.item_database import get_item_database

            db = get_item_database()
            item = db.get_item_by_id(full_id)
            if item is None and cat == 0x00000000:
                item = db.get_item_by_id(full_id & 0xFFFF0000)
            if item:
                max_qty = self._max_qty_for_location(item, location)
        except Exception:
            pass

        is_weapon = cat == 0x00000000
        is_armor = cat == 0x10000000
        is_gem = cat == 0x80000000
        is_ammo = is_weapon and max_qty is not None and max_qty > 1

        if (is_weapon and not is_ammo) or is_armor or is_gem:
            notify(
                self.parent,
                "Quantity editing does not apply to this item type.",
                "info",
            )
            return

        qty_str = _ask_value(
            "Set Quantity",
            f"Enter new quantity{f' (max {max_qty})' if max_qty else ''}:",
            self.parent,
        )
        if qty_str is None:
            return
        try:
            new_qty = int(qty_str)
        except ValueError:
            CTkMessageBox.showerror(
                "Input Error", "Quantity must be an integer.", parent=self.parent
            )
            return

        if new_qty < 1:
            CTkMessageBox.showerror(
                "Input Error", "Quantity must be at least 1.", parent=self.parent
            )
            return
        if max_qty is not None and new_qty > max_qty:
            CTkMessageBox.showerror(
                "Invalid Quantity",
                f"Maximum quantity for this item is {max_qty}.",
                parent=self.parent,
            )
            return

        save_file = self.get_save_file()
        slot_idx = self.get_char_slot()
        if cat == 0x40000000:
            slot = save_file.characters[slot_idx]
            base_id = full_id & 0x0FFFFFFF
            inv = (
                slot.inventory_held
                if location == "held"
                else slot.inventory_storage_box
            )
            name = item.name if item else f"Goods {base_id}"
            if not self._confirm_supply(
                slot, base_id, name, new_qty - _goods_qty(inv, base_id)
            ):
                return
        try:
            self.ensure_mutable()
            self._create_backup(save_file, slot_idx, "set_quantity")
            from er_save_manager.parser.inventory_ops import set_quantity

            set_quantity(save_file, slot_idx, full_id, new_qty, location)
            _sync_slot_counters(save_file, slot_idx, full_id)
            save_file.recalculate_checksums()
            save_path = self.get_save_path()
            if save_path:
                save_file.to_file(Path(save_path))
            self.refresh_inventory()
            if self._on_inventory_changed:
                self._on_inventory_changed()
            show_toast(
                self.parent.winfo_toplevel(),
                f"Quantity set to {new_qty}.",
                type="success",
            )
        except Exception as e:
            CTkMessageBox.showerror(
                "Set Quantity Failed",
                f"Failed to set quantity:\n{e}",
                parent=self.parent,
            )

    def _patch_gaitem(self, save_file, slot_idx: int, slot, gaitem_idx: int) -> None:
        from io import BytesIO

        slot_data_base = save_file.slot_data_offset(slot_idx)
        entry_abs = slot_data_base + slot.gaitem_offsets[gaitem_idx]
        g = slot.gaitem_map[gaitem_idx]
        buf = BytesIO()
        g.write(buf)
        data = buf.getvalue()
        save_file._raw_data[entry_abs : entry_abs + len(data)] = data

    def _get_forced_or_listbox(self):
        if self._forced_selection is not None:
            return self._forced_selection
        if self.inventory_tree is None:
            return None
        sel = self.inventory_tree.selection()
        if not sel:
            return None
        idx = int(sel[0])
        if idx >= len(self._item_data) or self._item_data[idx] is None:
            return None
        return self._item_data[idx]

    def _get_selected_weapon(self) -> tuple[int, str, int] | None:
        # Support forced selection from the visual inventory popup
        if self._forced_selection is not None:
            full_id, location, gaitem_handle = self._forced_selection
            if (full_id & 0xF0000000) != 0x00000000:
                notify(self.parent, "This operation only applies to weapons.", "info")
                return None
            return full_id, location, gaitem_handle

        sel = self.inventory_tree.selection()
        if not sel:
            notify(self.parent, "Select an item first.", "warning")
            return None
        idx = int(sel[0])
        if idx >= len(self._item_data) or self._item_data[idx] is None:
            return None
        full_id, location, gaitem_handle = self._item_data[idx]
        if (full_id & 0xF0000000) != 0x00000000:
            notify(self.parent, "This operation only applies to weapons.", "info")
            return None
        return full_id, location, gaitem_handle

    def _lookup_weapon_item(self, full_id: int, is_convergence: bool = False):
        try:
            from er_save_manager.data.item_database import get_item_database

            db = get_item_database()
            base = (full_id & 0x0FFFFFFF) // 10000 * 10000
            return db.get_item_by_id(0x00000000 | base, is_convergence)
        except Exception:
            return None

    def set_upgrade(self):
        result = self._get_selected_weapon()
        if result is None:
            return
        full_id, location, gaitem_handle = result

        item = self._lookup_weapon_item(full_id, self._is_cnv_save())
        reinforcement = (
            getattr(item, "reinforcement", "standard") if item else "standard"
        )
        explicit_cap = getattr(item, "max_upgrade", -1) if item else -1
        save_path = str(self.get_save_path() or "").lower()
        is_convergence_save = ".cnv" in save_path

        if reinforcement == "none":
            notify(self.parent, "This weapon cannot be upgraded.", "info")
            return

        if explicit_cap >= 0:
            cap = explicit_cap
        elif is_convergence_save and reinforcement in ("standard", "somber"):
            cap = 15
        else:
            cap = 25 if reinforcement == "standard" else 10

        upg_str = _ask_value(
            "Set Upgrade",
            f"Enter upgrade level (0-{cap}):",
            self.parent,
        )
        if upg_str is None:
            return
        try:
            new_upg = int(upg_str)
        except ValueError:
            CTkMessageBox.showerror(
                "Input Error", "Upgrade level must be an integer.", parent=self.parent
            )
            return
        if new_upg < 0 or new_upg > cap:
            CTkMessageBox.showerror(
                "Invalid Upgrade", f"Upgrade must be 0-{cap}.", parent=self.parent
            )
            return

        save_file = self.get_save_file()
        slot_idx = self.get_char_slot()
        try:
            self.ensure_mutable()
            slot = save_file.characters[slot_idx]
            base_id = (full_id & 0x0FFFFFFF) // 100 * 100
            for i, g in enumerate(slot.gaitem_map):
                if g.gaitem_handle != gaitem_handle:
                    continue
                self._create_backup(save_file, slot_idx, "set_upgrade")
                g.item_id = base_id + new_upg
                self._patch_gaitem(save_file, slot_idx, slot, i)
                _bump_matchmaking_level(
                    save_file, slot_idx, full_id, new_upg, reinforcement
                )
                save_file.recalculate_checksums()
                if self.get_save_path():
                    save_file.to_file(Path(self.get_save_path()))
                self.refresh_inventory()
                if self._on_inventory_changed:
                    self._on_inventory_changed()
                show_toast(
                    self.parent.winfo_toplevel(),
                    f"Upgrade set to +{new_upg}.",
                    type="success",
                )
                return
            CTkMessageBox.showerror(
                "Not Found", "Weapon gaitem entry not found.", parent=self.parent
            )
        except Exception as e:
            CTkMessageBox.showerror(
                "Set Upgrade Failed", f"Failed to set upgrade:\n{e}", parent=self.parent
            )

    def batch_upgrade_weapons(
        self, cat: str, location: str, parent_window=None
    ) -> None:
        """Open the batch upgrade dialog for weapons in one category and location.

        cat: category name, or "All" to consider every category.
        location: "held" or "storage" - only that inventory is scanned.
        """
        if parent_window is None:
            parent_window = self.parent

        save_file = self.get_save_file()
        if not save_file:
            notify(parent_window, "Load a save file first.", "warning")
            return

        from er_save_manager.data.item_database import get_item_database

        db = get_item_database()

        def _row_category(full_id: int) -> str | None:
            item = db.get_item_by_id(full_id)
            if item is None and (full_id & 0xF0000000) == 0x00000000:
                base_id = (full_id & 0x0FFFFFFF) // 10000 * 10000
                item = db.get_item_by_id(base_id)
            return item.category_name if item else None

        weapon_rows = [
            row
            for row in self._all_rows
            if row[1] is not None
            and (row[1] & 0xF0000000) == 0x00000000
            and row[2] == location
            and (cat == "All" or _row_category(row[1]) == cat)
        ]
        if not weapon_rows:
            notify(
                parent_window,
                f"No weapons found in {location} inventory for '{cat}'.",
                "info",
            )
            return

        self._show_batch_upgrade_dialog(weapon_rows, parent_window)

    def _show_batch_upgrade_dialog(self, weapon_rows: list, parent_window) -> None:
        """Modal dialog to pick target upgrade levels for standard and somber weapons."""
        from er_save_manager.editors.matchmaking_utils import (
            get_max_weapon_upgrade,
            somber_to_mm,
        )

        is_cnv = self._is_cnv_save()
        std_cap = _weapon_upgrade_cap(None, "standard", is_cnv)
        somber_cap = _weapon_upgrade_cap(None, "somber", is_cnv)

        # Highest weapon level across held and storage, on the standard scale.
        # Somber weapons are matched to the highest somber level that does not
        # exceed it, so the matchmaking level is never raised by this action.
        highest_mm = get_max_weapon_upgrade(
            self.get_save_file().characters[self.get_char_slot()]
        )
        max_std_level = min(highest_mm, std_cap)
        max_somber_level = max(
            (lvl for lvl in range(somber_cap + 1) if somber_to_mm(lvl) <= highest_mm),
            default=0,
        )

        from er_save_manager.ui import dialog_style as ds

        dialog = ds.create(parent_window, "Batch Upgrade Weapons")
        main = ctk.CTkFrame(dialog, fg_color="transparent")
        main.pack(fill="both", expand=True, padx=20, pady=16)
        btn_row = ctk.CTkFrame(main, fg_color="transparent")
        btn_row.pack(side="bottom", fill="x", pady=(16, 0))

        ds.header(main, "Batch upgrade weapons")
        ctk.CTkLabel(
            main,
            text=f"Applies to {len(weapon_rows)} weapon(s) in the current view.",
            font=ds.SMALL,
            text_color=ds.MUTED,
            anchor="w",
        ).pack(fill="x", pady=(2, 10))

        std_var = ctk.BooleanVar(value=False)
        std_level_var = ctk.StringVar(value="0")
        somber_var = ctk.BooleanVar(value=False)
        somber_level_var = ctk.StringVar(value="0")

        box = ds.box(main, pady=(0, 8))
        for row, (text, var, level_var, cap) in enumerate(
            (
                ("Smithing Stone weapons", std_var, std_level_var, std_cap),
                (
                    "Somber Smithing Stone weapons",
                    somber_var,
                    somber_level_var,
                    somber_cap,
                ),
            )
        ):
            pady = (10, 3) if row == 0 else (3, 10)
            ctk.CTkCheckBox(box, text=text, variable=var, font=ds.FONT).grid(
                row=row, column=0, sticky="w", padx=(12, 20), pady=pady
            )
            ctk.CTkLabel(
                box, text=f"Level 0-{cap}", font=ds.FONT, text_color=ds.MUTED
            ).grid(row=row, column=1, sticky="e", padx=(0, 8), pady=pady)
            ctk.CTkEntry(box, textvariable=level_var, width=56, font=ds.FONT).grid(
                row=row, column=2, padx=(0, 12), pady=pady
            )

        def _fill_max() -> None:
            if highest_mm == 0:
                notify(dialog, "No upgraded weapons found in the inventory.", "info")
                return
            std_var.set(True)
            std_level_var.set(str(max_std_level))
            somber_var.set(True)
            somber_level_var.set(str(max_somber_level))

        max_row = ctk.CTkFrame(main, fg_color="transparent")
        max_row.pack(fill="x")
        ctk.CTkLabel(
            max_row,
            text=f"Highest weapon level in inventory: +{highest_mm}",
            font=ds.SMALL,
            text_color=ds.MUTED,
            anchor="w",
        ).pack(side="left")
        ds.button(
            max_row, "Use Max", _fill_max, primary=False, width=80, height=26
        ).pack(side="right")

        def _confirm():
            apply_std = std_var.get()
            apply_somber = somber_var.get()
            if not apply_std and not apply_somber:
                notify(dialog, "Select at least one weapon type.", "warning")
                return

            std_level = somber_level = 0
            if apply_std:
                try:
                    std_level = int(std_level_var.get())
                except ValueError:
                    CTkMessageBox.showerror(
                        "Input Error",
                        "Smithing Stone level must be an integer.",
                        parent=dialog,
                    )
                    return
                if std_level < 0 or std_level > std_cap:
                    CTkMessageBox.showerror(
                        "Invalid Level",
                        f"Smithing Stone level must be 0-{std_cap}.",
                        parent=dialog,
                    )
                    return
            if apply_somber:
                try:
                    somber_level = int(somber_level_var.get())
                except ValueError:
                    CTkMessageBox.showerror(
                        "Input Error",
                        "Somber level must be an integer.",
                        parent=dialog,
                    )
                    return
                if somber_level < 0 or somber_level > somber_cap:
                    CTkMessageBox.showerror(
                        "Invalid Level",
                        f"Somber level must be 0-{somber_cap}.",
                        parent=dialog,
                    )
                    return

            dialog.destroy()
            self._apply_batch_upgrade(
                weapon_rows,
                is_cnv,
                apply_std,
                std_level,
                apply_somber,
                somber_level,
                parent_window,
            )

        ds.button(btn_row, "Cancel", dialog.destroy, primary=False).pack(side="right")
        ds.button(btn_row, "Apply", _confirm).pack(side="right", padx=(0, 8))
        ds.finish(dialog, parent_window)
        dialog.wait_window()

    def _apply_batch_upgrade(
        self,
        weapon_rows: list,
        is_cnv: bool,
        apply_std: bool,
        std_level: int,
        apply_somber: bool,
        somber_level: int,
        parent_window,
    ) -> None:
        save_file = self.get_save_file()
        slot_idx = self.get_char_slot()
        if not save_file:
            return

        try:
            self.ensure_mutable()
        except Exception as e:
            CTkMessageBox.showerror(
                "Save Not Editable",
                f"Failed to prepare save for editing:\n{e}",
                parent=parent_window,
            )
            return

        try:
            slot = save_file.characters[slot_idx]
            gaitem_by_handle = {
                g.gaitem_handle: (i, g) for i, g in enumerate(slot.gaitem_map)
            }

            updated = 0
            clamped = 0
            backed_up = False

            for _text, full_id, _location, gaitem_handle in weapon_rows:
                entry = gaitem_by_handle.get(gaitem_handle)
                if entry is None:
                    continue
                gaitem_idx, g = entry

                item = self._lookup_weapon_item(full_id, is_cnv)
                if item is None:
                    continue

                if item.reinforcement == "standard" and apply_std:
                    target_level = std_level
                elif item.reinforcement == "somber" and apply_somber:
                    target_level = somber_level
                else:
                    continue

                cap = _weapon_upgrade_cap(item, item.reinforcement, is_cnv)
                new_upg = min(target_level, cap)
                if new_upg != target_level:
                    clamped += 1

                if not backed_up:
                    self._create_backup(save_file, slot_idx, "batch_upgrade_weapons")
                    backed_up = True

                base_id = (full_id & 0x0FFFFFFF) // 100 * 100
                g.item_id = base_id + new_upg
                self._patch_gaitem(save_file, slot_idx, slot, gaitem_idx)
                _bump_matchmaking_level(
                    save_file, slot_idx, full_id, new_upg, item.reinforcement
                )
                updated += 1

            if updated == 0:
                notify(
                    parent_window, "No weapons matched the selected type(s).", "info"
                )
                return

            save_file.recalculate_checksums()
            save_path = self.get_save_path()
            if save_path:
                save_file.to_file(Path(save_path))

            self.refresh_inventory()
            if self._on_inventory_changed:
                self._on_inventory_changed()

            clamp_note = f" ({clamped} clamped to item cap)" if clamped else ""
            show_toast(
                self.parent.winfo_toplevel(),
                f"Batch upgraded {updated} weapon(s){clamp_note}.",
                type="success",
            )
        except Exception as e:
            CTkMessageBox.showerror(
                "Batch Upgrade Failed",
                f"Batch upgrade failed:\n{e}",
                parent=parent_window,
            )

    def set_affinity(
        self,
        forced_full_id: int | None = None,
        forced_gaitem_handle: int | None = None,
        allowed: list | None = None,
    ):
        save_path = str(self.get_save_path() or "").lower()
        is_convergence_save = ".cnv" in save_path

        if forced_full_id is not None:
            full_id = forced_full_id
            gaitem_handle = forced_gaitem_handle
        else:
            result = self._get_selected_weapon()
            if result is None:
                return
            full_id, _, gaitem_handle = result

            if allowed is None and gaitem_handle is not None:
                has_gem = False
                try:
                    slot0 = self.get_save_file().characters[self.get_char_slot()]
                    for g0 in slot0.gaitem_map:
                        if g0.gaitem_handle != gaitem_handle:
                            continue
                        gem_h = getattr(g0, "gem_gaitem_handle", None)
                        if gem_h and gem_h not in (0, -1):
                            gem_h_u = gem_h & 0xFFFFFFFF
                            for gg in slot0.gaitem_map:
                                if gg.gaitem_handle == gem_h_u:
                                    has_gem = True
                                    from er_save_manager.data.item_database import (
                                        get_item_database,
                                    )

                                    gem_item = get_item_database().get_item_by_id(
                                        0x80000000 | (gg.item_id & 0x0FFFFFFF),
                                        is_convergence_save,
                                    )
                                    if gem_item:
                                        gem_affs = gem_item.get_affinities(
                                            is_convergence_save
                                        )
                                        if gem_affs:
                                            allowed = gem_affs
                                    break
                        break
                except Exception:
                    pass
                # Vanilla only infuses through an Ash of War; without one the
                # weapon can only go back to Standard.
                if not has_gem and not is_convergence_save:
                    allowed = ["Standard"]

        item = self._lookup_weapon_item(full_id, is_convergence_save)
        if item and not getattr(item, "aow_allowed", True):
            notify(self.parent, "This weapon cannot be infused.", "info")
            return

        base_list = self._affinity_names()
        if item:
            weapon_affs = item.get_affinities(is_convergence_save)
            if weapon_affs:
                base_list = weapon_affs
        affinity_list = (
            base_list if allowed is None else [a for a in base_list if a in allowed]
        )
        if not affinity_list:
            affinity_list = base_list

        from er_save_manager.ui import dialog_style as ds

        dialog = ds.create(self.parent, "Set Affinity")
        dialog.resizable(False, True)
        main = ctk.CTkFrame(dialog, fg_color="transparent")
        main.pack(fill=ctk.BOTH, expand=True, padx=20, pady=16)
        btn_row = ctk.CTkFrame(main, fg_color="transparent")
        btn_row.pack(side=ctk.BOTTOM, fill=ctk.X, pady=(12, 0))
        ds.header(main, "Set affinity")

        _AFF_ROW_H = 34
        is_cnv_now = self._is_cnv_save()
        rows = ds.RowList(main, icon_space=30, on_activate=lambda _i: _confirm())
        rows.pack(fill=ctk.BOTH, expand=True, pady=(10, 0))
        rows.set_rows(affinity_list)

        from er_save_manager.data.icon_manager import get_affinity_icon

        rows.load_icons(
            lambda i: get_affinity_icon(affinity_list[i], is_convergence=is_cnv_now),
            size=22,
        )

        def _apply_affinity(affinity_code: int):
            save_file2 = self.get_save_file()
            slot_idx2 = self.get_char_slot()
            try:
                self.ensure_mutable()
                slot = save_file2.characters[slot_idx2]
                raw_base = full_id & 0x0FFFFFFF
                true_base = raw_base // 10000 * 10000
                upgrade = raw_base % 100
                new_item_id = true_base + affinity_code * 100 + upgrade
                for i, g in enumerate(slot.gaitem_map):
                    if gaitem_handle is not None:
                        if g.gaitem_handle != gaitem_handle:
                            continue
                    else:
                        if (g.gaitem_handle & 0xF0000000) != 0x80000000:
                            continue
                        if (getattr(g, "item_id", 0) // 10000) * 10000 != true_base:
                            continue
                    self._create_backup(save_file2, slot_idx2, "set_affinity")
                    g.item_id = new_item_id
                    self._patch_gaitem(save_file2, slot_idx2, slot, i)
                    save_file2.recalculate_checksums()
                    if self.get_save_path():
                        save_file2.to_file(Path(self.get_save_path()))
                    self.refresh_inventory()
                    if self._on_inventory_changed:
                        self._on_inventory_changed()
                    return
                CTkMessageBox.showerror(
                    "Not Found", "Weapon gaitem entry not found.", parent=self.parent
                )
            except Exception as e:
                CTkMessageBox.showerror(
                    "Set Affinity Failed",
                    f"Failed to set affinity:\n{e}",
                    parent=self.parent,
                )

        def _confirm():
            if rows.selected is None:
                return
            affinity_name = affinity_list[rows.selected]
            affinity_code = next(
                (c for c, n in self._affinities() if n == affinity_name), 0
            )
            dialog.destroy()
            _apply_affinity(affinity_code)

        ds.button(btn_row, "Cancel", dialog.destroy, primary=False).pack(side=ctk.RIGHT)
        ds.button(btn_row, "Apply", _confirm).pack(side=ctk.RIGHT, padx=(0, 8))
        dialog.bind("<Escape>", lambda _e: dialog.destroy())
        ds.finish(
            dialog,
            self.parent,
            width=300,
            height=min(560, 150 + len(affinity_list) * _AFF_ROW_H),
        )

    def set_aow(self):
        result = self._get_selected_weapon()
        if result is None:
            return
        full_id, location, gaitem_handle = result

        item = self._lookup_weapon_item(full_id, self._is_cnv_save())
        if item and not getattr(item, "aow_allowed", True):
            notify(self.parent, "This weapon does not accept an Ash of War.", "info")
            return

        wep_col = getattr(item, "wep_type_col", "") if item else ""
        save_path_str = str(self.get_save_path() or "").lower()
        is_convergence_save = ".cnv" in save_path_str

        current_aow_name = "None"
        try:
            slot0 = self.get_save_file().characters[self.get_char_slot()]
            for g0 in slot0.gaitem_map:
                if g0.gaitem_handle != gaitem_handle:
                    continue
                gem_h = getattr(g0, "gem_gaitem_handle", None)
                if gem_h and gem_h not in (0, -1):
                    gem_h_u = gem_h & 0xFFFFFFFF
                    for gg in slot0.gaitem_map:
                        if gg.gaitem_handle == gem_h_u:
                            from er_save_manager.data.item_database import (
                                get_item_database,
                            )

                            gi = get_item_database().get_item_by_id(
                                0x80000000 | (gg.item_id & 0x0FFFFFFF)
                            )
                            if gi:
                                current_aow_name = gi.name
                            break
                break
        except Exception:
            pass

        from er_save_manager.ui import dialog_style as ds

        dialog = ds.create(self.parent, "Set Ash of War")
        dialog.resizable(False, True)
        main = ctk.CTkFrame(dialog, fg_color="transparent")
        main.pack(fill=ctk.BOTH, expand=True, padx=20, pady=16)
        btn_row = ctk.CTkFrame(main, fg_color="transparent")
        btn_row.pack(side=ctk.BOTTOM, fill=ctk.X, pady=(12, 0))

        header = ds.header(main, "Set Ash of War")
        ctk.CTkLabel(
            header,
            text=current_aow_name,
            font=ds.FONT,
            text_color=palette.PURPLE_TEXT if current_aow_name != "None" else ds.MUTED,
        ).pack(side=ctk.RIGHT)
        ctk.CTkLabel(header, text="Current", font=ds.SMALL, text_color=ds.MUTED).pack(
            side=ctk.RIGHT, padx=(0, 8)
        )

        search_var = ctk.StringVar()
        search_entry = ctk.CTkEntry(
            main,
            textvariable=search_var,
            placeholder_text="Search",
            height=32,
            font=ds.FONT,
        )
        search_entry.pack(fill=ctk.X, pady=(10, 8))

        rows = ds.RowList(main, icon_space=30, on_activate=lambda _i: _confirm())
        rows.pack(fill=ctk.BOTH, expand=True)

        def _draw_aow_rows(gems) -> None:
            from er_save_manager.data.icon_manager import get_icon

            rows.set_rows([g.name for g in gems])
            rows.load_icons(lambda i: get_icon(gems[i].name))

        try:
            from er_save_manager.data.item_database import get_item_database

            db = get_item_database()
            cats = ["Gems", "DLC Gems"]
            if is_convergence_save:
                cats.append("Convergence Gems")
            unique_gems = {}
            for cat in cats:
                for g in db.get_items_by_category(cat):
                    g = db.resolve(g, is_convergence_save)
                    unique_gems.setdefault(g.full_id, g)
            all_gems = list(unique_gems.values())
            if wep_col:
                all_gems = [
                    g
                    for g in all_gems
                    if not g.compatible_wep_types or wep_col in g.compatible_wep_types
                ]
        except Exception:
            all_gems = []

        visible_gems: list = []

        def _filter(*_):
            q = search_var.get().lower().strip()
            visible_gems.clear()
            visible_gems.extend(g for g in all_gems if not q or q in g.name.lower())
            _draw_aow_rows(visible_gems[:200])

        search_var.trace_add("write", _filter)
        _filter()

        def _confirm():
            idx2 = rows.selected
            if idx2 is None or idx2 >= len(visible_gems):
                return
            gem_item = visible_gems[idx2]
            gem_full_id = 0x80000000 | gem_item.id
            dialog.destroy()

            save_file2 = self.get_save_file()
            slot_idx2 = self.get_char_slot()
            try:
                self.ensure_mutable()
                self._create_backup(save_file2, slot_idx2, "set_aow")
                from er_save_manager.parser.inventory_ops import insert_gaitem

                gem_handle, _ = insert_gaitem(save_file2, slot_idx2, gem_full_id)
                slot2 = save_file2.characters[slot_idx2]
                (full_id & 0x0FFFFFFF) // 10000 * 10000
                for i2, g2 in enumerate(slot2.gaitem_map):
                    if g2.gaitem_handle != gaitem_handle:
                        continue
                    g2.gem_gaitem_handle = (
                        gem_handle - 0x100000000
                        if gem_handle >= 0x80000000
                        else gem_handle
                    )
                    self._patch_gaitem(save_file2, slot_idx2, slot2, i2)
                    break
                save_file2.recalculate_checksums()
                if self.get_save_path():
                    save_file2.to_file(Path(self.get_save_path()))
                self.refresh_inventory()
                if self._on_inventory_changed:
                    self._on_inventory_changed()

                gem_affs = gem_item.get_affinities(is_convergence_save)
                if gem_affs:
                    raw_base = full_id & 0x0FFFFFFF
                    cur_code = (raw_base // 100) % 100
                    cur_name = self._affinity_by_code().get(cur_code, "Standard")
                    if cur_name not in gem_affs:
                        self.set_affinity(
                            forced_full_id=full_id,
                            forced_gaitem_handle=gaitem_handle,
                            allowed=gem_affs,
                        )
            except Exception as e:
                CTkMessageBox.showerror(
                    "Set Ash of War Failed",
                    f"Failed to set AoW:\n{e}",
                    parent=self.parent,
                )

        ds.button(btn_row, "Cancel", dialog.destroy, primary=False).pack(side=ctk.RIGHT)
        ds.button(btn_row, "Apply", _confirm).pack(side=ctk.RIGHT, padx=(0, 8))
        dialog.bind("<Escape>", lambda _e: dialog.destroy())
        ds.finish(dialog, self.parent, width=420, height=520)
        search_entry.focus_set()

    # ---- import build -------------------------------------------------------

    def _import_nyasu(self) -> None:
        save_file = self.get_save_file()
        if not save_file:
            notify(self.parent, "Load a save file first.", "warning")
            return

        slot_idx = self.get_char_slot()
        try:
            slot = save_file.characters[slot_idx]
            if not slot or slot.is_empty():
                notify(self.parent, "Select a character first.", "warning")
                return
        except Exception as e:
            CTkMessageBox.showerror("Import Failed", str(e), parent=self.parent)
            return

        from er_save_manager.ui.nyasu_import import import_nyasu

        def _on_refresh():
            self.refresh_inventory()
            if self._on_inventory_changed:
                self._on_inventory_changed()

        import_nyasu(
            parent=self.parent,
            save_file=save_file,
            slot_idx=slot_idx,
            get_save_path=self.get_save_path,
            ensure_mutable=self.ensure_mutable,
            create_backup=self._create_backup,
            on_refresh=_on_refresh,
        )

    # ---- helpers ------------------------------------------------------------

    def _create_backup(self, save_file, slot_idx, operation):
        save_path = self.get_save_path()
        if not save_path:
            return
        from er_save_manager.backup.manager import BackupManager

        manager = BackupManager(Path(save_path))
        manager.create_backup(
            description=f"before_{operation}_slot_{slot_idx + 1}",
            operation=operation,
            save=save_file,
        )


class LoadoutManagerWindow(ctk.CTkToplevel):
    """Saved loadouts on the left, the items of the open one on the right.

    Not modal, so items can still be added with the item picker or Loadout
    Mode while it is open; it follows the editor's loadout listeners. The
    editor saves every change immediately (InventoryEditor.loadout_changed).
    """

    def __init__(self, parent, editor):
        super().__init__(parent)
        self.editor = editor
        self.title("Loadouts")

        from er_save_manager.ui import dialog_style as ds

        self.geometry("840x600")
        self.resizable(True, True)
        self.minsize(720, 460)
        _center_over(self, parent, 840, 600)

        # Rows of the loadout list; None is the unsaved draft.
        self._names: list[str | None] = []

        main_frame = ctk.CTkFrame(self, fg_color="transparent")
        main_frame.pack(fill="both", expand=True, padx=10, pady=10)

        left_frame = ctk.CTkFrame(main_frame)
        left_frame.pack(side="left", fill="both", expand=False, padx=(0, 5))

        right_frame = ctk.CTkFrame(main_frame)
        right_frame.pack(side="right", fill="both", expand=True, padx=(5, 0))

        # --- Left side: loadout list ---
        ctk.CTkLabel(left_frame, text="Loadouts", font=ds.TITLE, anchor="w").pack(
            fill="x", padx=10, pady=(8, 0)
        )

        # exportselection off: selecting items on the right must not clear
        # the highlighted loadout here.
        db_lb_frame, self.db_lb = ds.themed_listbox(
            left_frame, width=28, exportselection=False
        )
        db_lb_frame.pack(fill="both", expand=True, padx=8, pady=5)
        bind_mousewheel(self.db_lb)
        self.db_lb.bind("<<ListboxSelect>>", self._on_pick_loadout)

        db_btn_frame = ctk.CTkFrame(left_frame, fg_color="transparent")
        db_btn_frame.pack(fill="x", padx=8, pady=(0, 4))
        ds.button(db_btn_frame, "New Loadout", self._new_loadout).pack(fill="x", pady=2)
        ds.button(db_btn_frame, "Save as New Loadout", self._save_as_new).pack(
            fill="x", pady=2
        )
        self._rename_btn = ds.button(
            db_btn_frame, "Rename Loadout", self._rename_loadout, primary=False
        )
        self._rename_btn.pack(fill="x", pady=2)
        self._delete_btn = ds.button(
            db_btn_frame,
            "Delete Loadout",
            self._delete_loadout,
            fg_color=_DELETE_COLOR,
            hover_color=("#b91c1c", "#991b1b"),
        )
        self._delete_btn.pack(fill="x", pady=2)
        ctk.CTkLabel(
            left_frame,
            text="Click a loadout to open it.\nChanges are saved automatically.",
            font=ds.SMALL,
            text_color=ds.MUTED,
            justify="left",
        ).pack(anchor="w", padx=10, pady=(2, 8))

        # --- Right side: items of the open loadout ---
        self._title_lbl = ctk.CTkLabel(right_frame, text="", font=ds.TITLE, anchor="w")
        self._title_lbl.pack(fill="x", padx=10, pady=(8, 0))
        self._info_lbl = ctk.CTkLabel(
            right_frame,
            text="",
            font=ds.SMALL,
            text_color=ds.MUTED,
            anchor="w",
        )
        self._info_lbl.pack(fill="x", padx=10)

        tree_frame, self.tree = ds.themed_tree(
            right_frame,
            columns=("where", "item", "qty", "remove"),
            show="headings",
            selectmode="extended",
        )
        tree_frame.pack(fill="both", expand=True, padx=8, pady=5)
        self.tree.heading("where", text="Location", anchor="w")
        self.tree.heading("item", text="Item", anchor="w")
        self.tree.heading("qty", text="Qty", anchor="e")
        self.tree.heading("remove", text="")
        self.tree.column("where", width=90, anchor="w", stretch=False)
        self.tree.column("item", width=300, anchor="w")
        self.tree.column("qty", width=50, anchor="e", stretch=False)
        self.tree.column("remove", width=36, anchor="center", stretch=False)
        self.tree.bind("<ButtonRelease-1>", self._on_tree_click)
        self.tree.bind("<Delete>", lambda _e: self._remove_selected())
        self.tree.bind("<BackSpace>", lambda _e: self._remove_selected())

        btn_frame = ctk.CTkFrame(right_frame, fg_color="transparent")
        btn_frame.pack(fill="x", padx=8, pady=(0, 8))

        row1 = ctk.CTkFrame(btn_frame, fg_color="transparent")
        row1.pack(fill="x", pady=2)
        ds.button(
            row1, "Remove Selected Items", self._remove_selected, primary=False
        ).pack(side="left", fill="x", expand=True, padx=2)
        ds.button(row1, "Remove All Items", self._remove_all, primary=False).pack(
            side="left", fill="x", expand=True, padx=2
        )

        row2 = ctk.CTkFrame(btn_frame, fg_color="transparent")
        row2.pack(fill="x", pady=2)
        for text, command in (
            ("Export JSON", self.save_json),
            ("Import JSON", self.load_json),
            ("Export Code", self.export_code),
            ("Import Code", self.import_code),
        ):
            ds.button(row2, text, command, primary=False).pack(
                side="left", fill="x", expand=True, padx=2
            )

        # The two buttons that move items between the loadout and the save.
        row3 = ctk.CTkFrame(btn_frame, fg_color="transparent")
        row3.pack(fill="x", pady=(8, 2))
        ds.button(
            row3,
            "Add Inventory to Loadout",
            self._add_inventory_to_loadout,
            height=36,
            fg_color=palette.BLUE,
            hover_color=palette.BLUE_HOVER,
            text_color=palette.ON_BLUE,
        ).pack(side="left", fill="x", expand=True, padx=2)
        ds.button(row3, "Add Loadout to Inventory", self.apply_loadout, height=36).pack(
            side="left", fill="x", expand=True, padx=2
        )

        editor._loadout_listeners.append(self.refresh)
        self.bind("<Destroy>", self._on_destroy, add="+")
        self.refresh()
        self.lift()
        self.focus_force()
        raise_after_ctk_refocus(self)

    def _on_destroy(self, event) -> None:
        if event.widget is self and self.refresh in self.editor._loadout_listeners:
            self.editor._loadout_listeners.remove(self.refresh)

    def raise_window(self) -> None:
        self.deiconify()
        self.lift()
        self.focus_force()

    # ---- display ------------------------------------------------------------

    def refresh(self) -> None:
        """Redraw both lists from the editor's working loadout."""
        if not self.winfo_exists():
            return
        editor = self.editor
        current = editor.loadout_name
        draft = (
            editor.loadout
            if current is None
            else _read_json(_loadout_draft_path(), list)
        )
        self._names = [None, *sorted(read_loadouts())]
        self.db_lb.delete(0, tk.END)
        for name in self._names:
            self.db_lb.insert(
                tk.END, name if name is not None else f"Unsaved draft ({len(draft)})"
            )
        row = self._names.index(current) if current in self._names else 0
        self.db_lb.selection_clear(0, tk.END)
        self.db_lb.selection_set(row)
        self.db_lb.see(row)

        count = len(editor.loadout)
        items = f"{count} item{'s' if count != 1 else ''}"
        if current is None:
            self._title_lbl.configure(text="Unsaved draft")
            self._info_lbl.configure(
                text=f"{items} - kept until you use Save as New Loadout"
            )
            self._rename_btn.configure(state="disabled")
            self._delete_btn.configure(state="disabled", fg_color=("gray70", "gray35"))
        else:
            self._title_lbl.configure(text=current)
            self._info_lbl.configure(text=f"{items} - changes are saved automatically")
            self._rename_btn.configure(state="normal")
            self._delete_btn.configure(state="normal", fg_color=_DELETE_COLOR)

        self.tree.delete(*self.tree.get_children())
        for index, it in enumerate(editor.loadout):
            self.tree.insert(
                "",
                "end",
                iid=str(index),
                values=(
                    str(it.get("location", "held")).capitalize(),
                    it.get("name_label", "?"),
                    it.get("qty", 1),
                    "x",
                ),
            )

    def _on_pick_loadout(self, _event=None) -> None:
        sel = self.db_lb.curselection()
        if not sel:
            return
        name = self._names[sel[0]]
        if name != self.editor.loadout_name:
            self.editor.open_loadout(name)

    def _ask_new_name(self, title: str, prompt: str) -> str | None:
        name = _ask_value(title, prompt, self)
        name = name.strip() if name else ""
        if not name:
            return None
        if name in read_loadouts():
            notify(
                self,
                f"A loadout named '{name}' already exists. Choose another name.",
                "warning",
            )
            return None
        return name

    # ---- loadout list actions -----------------------------------------------

    def _new_loadout(self) -> None:
        name = self._ask_new_name("New Loadout", "Name for the new, empty loadout:")
        if not name:
            return
        loadouts = read_loadouts()
        loadouts[name] = []
        write_loadouts(loadouts)
        self.editor.open_loadout(name)
        show_toast(self, f"Created loadout '{name}'.", type="success")

    def _save_as_new(self) -> None:
        editor = self.editor
        name = self._ask_new_name(
            "Save as New Loadout",
            f"Name for a new loadout with these {len(editor.loadout)} items:",
        )
        if not name:
            return
        loadouts = read_loadouts()
        loadouts[name] = list(editor.loadout)
        write_loadouts(loadouts)
        if editor.loadout_name is None:
            # The draft's items now live in the new loadout.
            _write_json(_loadout_draft_path(), [])
        editor.open_loadout(name)
        show_toast(self, f"Saved loadout '{name}'.", type="success")

    def _rename_loadout(self) -> None:
        old = self.editor.loadout_name
        if old is None:
            return
        name = _ask_value("Rename Loadout", f"New name for '{old}':", self, old)
        name = name.strip() if name else ""
        if not name or name == old:
            return
        if name in read_loadouts():
            notify(
                self,
                f"A loadout named '{name}' already exists. Choose another name.",
                "warning",
            )
            return
        # Rebuilt in order so the renamed entry keeps its place in the file.
        loadouts = {
            (name if key == old else key): items
            for key, items in read_loadouts().items()
        }
        write_loadouts(loadouts)
        self.editor.open_loadout(name)
        show_toast(self, f"Renamed loadout '{old}' to '{name}'.", type="success")

    def _delete_loadout(self) -> None:
        name = self.editor.loadout_name
        if name is None:
            return
        if not CTkMessageBox.askyesno(
            "Delete Loadout",
            f"Delete loadout '{name}'? This cannot be undone.",
            parent=self,
        ):
            return
        loadouts = read_loadouts()
        loadouts.pop(name, None)
        write_loadouts(loadouts)
        self.editor.open_loadout(None)
        show_toast(self, f"Deleted loadout '{name}'.", type="success")

    # ---- item actions -------------------------------------------------------

    def _remove_rows(self, indices: list[int]) -> None:
        for index in sorted(set(indices), reverse=True):
            if 0 <= index < len(self.editor.loadout):
                del self.editor.loadout[index]
        self.editor.loadout_changed()

    def _on_tree_click(self, event) -> None:
        """The last column removes its row."""
        if self.tree.identify_region(event.x, event.y) != "cell":
            return
        if self.tree.identify_column(event.x) != "#4":
            return
        row = self.tree.identify_row(event.y)
        if row:
            self._remove_rows([int(row)])

    def _remove_selected(self) -> None:
        rows = self.tree.selection()
        if not rows:
            show_toast(self, "Select items to remove first.", type="info")
            return
        self._remove_rows([int(r) for r in rows])

    def _remove_all(self) -> None:
        editor = self.editor
        if not editor.loadout:
            return
        if not CTkMessageBox.askyesno(
            "Remove All Items",
            f"Remove all {len(editor.loadout)} items from "
            f"'{editor.loadout_display_name()}'?",
            parent=self,
        ):
            return
        editor.loadout.clear()
        editor.loadout_changed()

    def _replace_items(self, data, source: str) -> None:
        """Replace the open loadout's items with imported ones, after asking
        when that would drop existing items. Entries that fail the item
        database check are dropped and listed."""
        editor = self.editor
        if not isinstance(data, list):
            CTkMessageBox.showerror(
                "Import Loadout",
                f"The loadout from {source} is not a list of items.",
                parent=self,
            )
            return
        data, dropped = editor._check_loadout(data)
        if not data:
            CTkMessageBox.showerror(
                "Import Loadout",
                f"No usable items in {source}:\n{_list_lines(dropped)}",
                parent=self,
            )
            return
        if editor.loadout and not CTkMessageBox.askyesno(
            "Replace Items",
            f"Replace the {len(editor.loadout)} items in "
            f"'{editor.loadout_display_name()}' with the {len(data)} items from "
            f"{source}?\n\nTo keep both, open another loadout or use New Loadout "
            "first.",
            parent=self,
        ):
            return
        editor.loadout = data
        editor.loadout_changed()
        if dropped:
            CTkMessageBox.showwarning(
                "Import Loadout",
                f"Imported {len(data)} items. Left out {len(dropped)}:\n"
                f"{_list_lines(dropped)}",
                parent=self,
            )
        else:
            show_toast(self, f"Imported {len(data)} items.", type="success")

    def save_json(self):
        if not self.editor.loadout:
            return
        path = pick_file(
            title="Save Loadout",
            save=True,
            defaultextension=".json",
            filetypes=[("JSON Files", "*.json")],
        )
        if path:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(self.editor.loadout, f, indent=4)
            show_toast(self, "Loadout exported.", type="success")

    def load_json(self):
        path = pick_file(title="Load Loadout", filetypes=[("JSON Files", "*.json")])
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            CTkMessageBox.showerror(
                "JSON Load Failed", f"Failed to load JSON:\n{e}", parent=self
            )
            return
        self._replace_items(data, "the file")

    def export_code(self):
        if not self.editor.loadout:
            notify(self, "This loadout is empty.", "warning")
            return

        from er_save_manager.data.inventory_loadout_sharing import share_loadout

        code = share_loadout(self.editor.loadout, name=self.editor.loadout_name or "")
        if not code:
            CTkMessageBox.showerror(
                "Upload Failed",
                "Failed to upload loadout. Check your connection.",
                parent=self,
            )
            return

        self._show_share_code(code)

    def import_code(self):
        code = _ask_value("Import from Code", "Enter share code:", self)
        if not code:
            return

        from er_save_manager.data.inventory_loadout_sharing import fetch_loadout

        data = fetch_loadout(code.strip())
        if not isinstance(data, list):
            CTkMessageBox.showerror(
                "Code Not Found",
                "Code not found, or failed to fetch. Check your connection.",
                parent=self,
            )
            return
        self._replace_items(data, "the share code")

    def _show_share_code(self, code: str):
        """Show a dialog with the generated share code and a copy button."""
        from er_save_manager.ui import dialog_style as ds

        ds.show_code(
            self,
            "Share Code",
            "Loadout shared",
            code,
            lambda: show_toast(self, "Code copied to clipboard.", type="success"),
        )

    # ---- loadout <-> save ---------------------------------------------------

    def _add_inventory_to_loadout(self) -> None:
        orig_parent = self.editor.parent
        self.editor.parent = self
        try:
            self.editor._add_inventory_to_loadout()
        finally:
            self.editor.parent = orig_parent

    def apply_loadout(self):
        editor = self.editor
        if not editor.loadout:
            notify(self, "This loadout is empty.", "warning")
            return

        save_file = editor.get_save_file()
        if not save_file:
            notify(self, "Load a save file first.", "warning")
            return

        slot_idx = editor.get_char_slot()
        try:
            slot = save_file.characters[slot_idx]
            character = slot.get_character_name() or "this character"
        except Exception:
            notify(self, "Load a character first.", "warning")
            return
        entries, dropped = editor._check_loadout(editor.loadout)
        if not entries:
            CTkMessageBox.showerror(
                "Add Loadout to Inventory",
                f"No usable items in this loadout:\n{_list_lines(dropped)}",
                parent=self,
            )
            return
        count = len(entries)
        skip_note = (
            f"\n\nLeft out ({len(dropped)}):\n{_list_lines(dropped, 5)}"
            if dropped
            else ""
        )
        if not CTkMessageBox.askyesno(
            "Add Loadout to Inventory",
            f"Add the {count} item{'s' if count != 1 else ''} of loadout "
            f"'{editor.loadout_display_name()}' to {character} "
            f"(slot {slot_idx + 1})?\n\n"
            "Items already in the inventory are kept; nothing is removed. "
            f"A backup of the save is made first.{skip_note}",
            parent=self,
        ):
            return

        try:
            editor.ensure_mutable()
            editor._create_backup(save_file, slot_idx, "apply_loadout")

            success_count = 0
            errors = []

            with _BatchProgress(
                self, "Apply Loadout", "Adding items", len(entries)
            ) as progress:
                for item_info in entries:
                    progress.tick(item_info.get("name_label", ""))
                    try:
                        location = editor._resolve_add_location(
                            save_file, slot_idx, item_info.get("location", "held")
                        )
                        to_add = item_info
                        if location != item_info.get("location"):
                            to_add = dict(item_info)
                            to_add["location"] = location
                        editor._process_single_add(save_file, slot_idx, slot, to_add)
                        success_count += 1
                    except Exception as ex:
                        errors.append(f"{item_info.get('name_label', 'item')}: {ex}")

            save_file.recalculate_checksums()
            save_path = editor.get_save_path()
            if save_path:
                save_file.to_file(Path(save_path))

            editor.refresh_inventory()
            if editor._on_inventory_changed:
                editor._on_inventory_changed()

            errors = dropped + errors
            if errors:
                CTkMessageBox.showwarning(
                    "Loadout Partly Added",
                    f"Added {success_count} items. Not added:\n{_list_lines(errors)}",
                    parent=self,
                )
            else:
                show_toast(
                    self,
                    f"Added {success_count} items to {character}.",
                    type="success",
                )
        except Exception as e:
            CTkMessageBox.showerror(
                "Add Loadout Failed", f"Failed to add the loadout:\n{e}", parent=self
            )
