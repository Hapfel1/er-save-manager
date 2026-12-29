"""Online ban warning shown before a vanilla (.sl2) save is loaded.

The ban rules differ per game, so each game key maps to its own text. The
lists summarize community testing (The Grand Archives for Elden Ring and
DS3, Atvaark's DS2 guide, player reports and the 1.05 patch notes for
Armored Core VI); none of it is official.
"""

import tkinter as tk
from pathlib import Path

import customtkinter as ctk

from er_save_manager.ui import dialog_style as ds
from er_save_manager.ui import palette

# Extensions of saves that reach the official servers: .sl2 on PC, the
# PlayStation memory.dat export for Elden Ring and Nightreign. PS4 userdata
# files (DS3, DSR, DS2) and Elden Ring Switch 2 and Xbox files have no extension and
# are matched by name and size (ps_userdata). Seamless Co-op (.co2) saves
# never connect to them.
VANILLA_SUFFIXES = (".sl2", ".dat")

_GUARANTEE_NOTE = (
    "Nothing here is a 100% guarantee. These lists come from community "
    "testing, not from FromSoftware or Bandai Namco, and detection can change "
    "with any patch. If you think an edit might get you banned, it probably will."
)

# A bullet is its text, or (text, how the editor's validation blocks it)
# when the save manager cannot produce that edit.
_Bullet = str | tuple[str, str]

# (intro, [(section heading, [bullets])]) per game key.
_GAME_TEXT: dict[str, tuple[str, list[tuple[str, list[_Bullet]]]]] = {
    "elden_ring": (
        "Vanilla saves are the ones used on the official servers. Edits that "
        "stay in the save are checked once you play online with it.",
        [
            (
                "Generally safe",
                [
                    "Corruption fixes and teleports",
                    "Spawning normally obtainable items (key items included) "
                    "at any quantity, and runes",
                    "NG+ cycle, gestures, last grace, event flags and invasion zones",
                ],
            ),
            (
                "Known to ban",
                [
                    (
                        "Attributes that do not fit your level or starting class",
                        "attributes are limited to the class minimum and 99, "
                        "and the level is recalculated from them",
                    ),
                    (
                        "Equipping or using cut or unused content online",
                        "cut items and gestures are not offered",
                    ),
                    (
                        "Character names longer than 16 characters",
                        "names are limited to 16 characters",
                    ),
                ],
            ),
            (
                "Offline",
                ["Playing only offline with an edited save carries no ban risk."],
            ),
        ],
    ),
    "nightreign": (
        "Nightreign uses Easy Anti-Cheat like Elden Ring, but there is no "
        "confirmed list of what gets a save banned.",
        [
            (
                "Reported",
                [
                    (
                        "Relics with effect combinations the game cannot roll "
                        "(an effect the relic's slot cannot roll, duplicate or "
                        "mixed character-specific effects)",
                        "spawned relics must fit the game's own roll tables "
                        "(the effect pool of each slot, no duplicate or second "
                        "character-specific effect, curses only where the game "
                        "adds them), edits cannot add such problems, imported "
                        "relics that break them are skipped (unknown effects "
                        "and rolls of older game versions ask first), and a "
                        "relic of another color in a chalice slot asks first",
                    ),
                ],
            ),
            (
                "Offline",
                ["Playing only offline with an edited save carries no ban risk."],
            ),
        ],
    ),
    "dark_souls_3": (
        "The game checks stats, world flags and inventory when the save "
        "loads and every time it saves, offline included. A flagged save is "
        "soft banned on the next weekly wave (Wednesday 2:00 UTC) with no "
        "warning beforehand. The ban is tied to the Steam account, not the "
        "save, and can only be lifted by appealing to Bandai Namco support.",
        [
            (
                "Generally safe",
                [
                    "Spawning items, at any quantity or upgrade level (item "
                    "bans were disabled in early 2020)",
                    "Reviving bosses and changing character flags",
                ],
            ),
            (
                "Known to ban",
                [
                    (
                        "Attributes that do not fit your starting class",
                        "attributes are limited to the class minimum and 99",
                    ),
                    "A level that does not match your attributes",
                    "Attuning DLC spells without owning that DLC",
                    "Risky: world flags such as restoring fog walls",
                ],
            ),
        ],
    ),
    "dark_souls_2": (
        "The save is checked the next time you go online, so editing offline "
        "does not avoid a ban. Soft bans in Dark Souls II are permanent and "
        "apply to the whole Steam account: you only match with other banned "
        "players.",
        [
            (
                "Known to ban",
                [
                    "Editing attributes",
                    (
                        "Changing soul memory, or a soul level that does not "
                        "match soul memory",
                        "soul memory cannot be edited directly and is raised "
                        "to match the level when stats are saved",
                    ),
                    (
                        "Items with invalid infusions or upgrade levels",
                        "upgrades are capped at each item's maximum and only "
                        "infusions the weapon allows can be applied",
                    ),
                    "Items from areas you have not reached yet",
                ],
            ),
            (
                "Generally safe",
                ["No edit is confirmed safe for online play."],
            ),
        ],
    ),
    "armored_core_6": (
        "There is no confirmed list of what gets an Armored Core VI save "
        "banned. Since patch 1.05 the game penalizes altered program or "
        "character data, and players report 180 day bans from online play "
        "(NEST, co-op and versus). Single player stays available.",
        [
            (
                "Reported to ban",
                [
                    "Loading a save with edited COAM, parts or OS tuning online",
                    "Replacing the save with an edited one or one from another "
                    "player (player reports, not confirmed)",
                ],
            ),
            (
                "Generally safe",
                [
                    "No edit is confirmed safe for online play. Seamless Co-op "
                    "(.co2) saves never reach the official servers.",
                ],
            ),
        ],
    ),
    "dark_souls_remastered": (
        "Save data is checked when you go online. A soft ban limits "
        "matchmaking to other banned players.",
        [
            (
                "Reported to ban",
                [
                    (
                        "Attributes that do not fit your level or starting class",
                        "attributes are limited to the class minimum and 99, "
                        "and the level is recalculated from them",
                    ),
                    "Cut content and other items that cannot be obtained "
                    "in normal play",
                    (
                        "Upgrade levels above an item's maximum",
                        "upgrades are capped at each item's maximum",
                    ),
                    (
                        "Quantities above the in-game maximum",
                        "quantities are capped at the in-game maximum",
                    ),
                ],
            ),
            (
                "Generally safe",
                [
                    "Normally obtainable items within their maximum quantity",
                ],
            ),
        ],
    ),
}


# Same checks on PS4; the ban lands on the PlayStation Network account.
_GAME_TEXT["dark_souls_3_ps4"] = (
    "The game checks stats, world flags and inventory when the save "
    "loads and every time it saves, offline included. A flagged save is "
    "soft banned with no warning beforehand. The ban is tied to the "
    "PlayStation Network account, not the save, and can only be lifted "
    "by appealing to Bandai Namco support.",
    _GAME_TEXT["dark_souls_3"][1],
)

_GAME_TEXT["dark_souls_2_ps4"] = (
    "The save is checked the next time you go online, so editing offline "
    "does not avoid a ban. Soft bans in Dark Souls II are permanent and "
    "apply to the whole PlayStation Network account: you only match with "
    "other banned players.",
    _GAME_TEXT["dark_souls_2"][1],
)

_GAME_TEXT["dark_souls_remastered_ps4"] = (
    "Save data is checked when you go online. A soft ban limits "
    "matchmaking to other banned players and applies to the whole "
    "PlayStation Network account, not only this save.",
    _GAME_TEXT["dark_souls_remastered"][1],
)

_GAME_TEXT["dark_souls_remastered_xbox"] = (
    "Save data is checked when you go online. A soft ban limits "
    "matchmaking to other banned players and applies to the whole Xbox "
    "account, not only this save.",
    _GAME_TEXT["dark_souls_remastered"][1],
)


# PlayStation has no Easy Anti-Cheat; the relic rules are the same.
_GAME_TEXT["nightreign_ps"] = (
    "There is no confirmed list of what gets a PlayStation Nightreign save banned.",
    _GAME_TEXT["nightreign"][1],
)


# No ban list is confirmed for the Elden Ring consoles; the PC findings are
# the closest guide and the ban lands on the console account.
_GAME_TEXT["elden_ring_ps"] = (
    "There is no confirmed list of what gets a PlayStation Elden Ring save "
    "banned. The findings below come from PC; a ban applies to the "
    "PlayStation Network account, not only this save.",
    _GAME_TEXT["elden_ring"][1],
)

_GAME_TEXT["elden_ring_switch2"] = (
    "There is no confirmed list of what gets a Switch 2 Elden Ring save "
    "banned. The findings below come from PC; a ban applies to the "
    "Nintendo Account, not only this save.",
    _GAME_TEXT["elden_ring"][1],
)

_GAME_TEXT["elden_ring_xbox"] = (
    "There is no confirmed list of what gets an Xbox Elden Ring save "
    "banned. The findings below come from PC; a ban applies to the "
    "Xbox account, not only this save.",
    _GAME_TEXT["elden_ring"][1],
)


def _nr_save_name(save_path: str) -> str:
    """File name of the save a Nightreign file belongs to: the save named by
    its .backups folder, else the file name without .bak suffixes."""
    path = Path(save_path)
    if path.parent.name.lower().endswith(".backups"):
        return path.parent.name[: -len(".backups")]
    name = path.name
    while name.lower().endswith(".bak"):
        name = name[: -len(".bak")]
    return name


def _is_nr_ps_save(save_path: str) -> bool:
    from er_save_manager.games.save_identify import _NR_PS_SIZE

    path = Path(save_path)
    try:
        with path.open("rb") as f:
            magic = f.read(4)
        return magic != b"BND4" and path.stat().st_size == _NR_PS_SIZE
    except OSError:
        return False


def _is_er_ps_save(save_path: str) -> bool:
    from er_save_manager.parser.platform import PS_MAGIC

    try:
        with Path(save_path).open("rb") as f:
            return f.read(4) == PS_MAGIC
    except OSError:
        return False


def is_vanilla_save(save_path: str) -> bool:
    from er_save_manager.games.ps_userdata import is_userdata_file
    from er_save_manager.games.save_identify import identify_game

    if identify_game(save_path) == "nightreign":
        # Seamless Co-op, Daybreak and vanilla Nightreign saves hold the same
        # data, so only a .co2 or .db2 name marks a save that never reaches
        # the official servers. Backups and renamed copies count as vanilla.
        return not _nr_save_name(save_path).lower().endswith((".co2", ".db2"))
    return save_path.lower().endswith(VANILLA_SUFFIXES) or is_userdata_file(save_path)


def warning_key(game_key: str, save_path: str) -> str:
    """_GAME_TEXT key for a save: PS4 userdata files, PlayStation saves of
    Elden Ring and Nightreign and Elden Ring Switch 2 and Xbox files and Dark
    Souls Remastered Xbox files get their own text."""
    from er_save_manager.games.ps_userdata import er_folder_platform, is_ps_userdata

    if is_ps_userdata(save_path, game_key):
        if game_key == "dark_souls_remastered":
            from er_save_manager.games.DSR.save import is_xbox_userdata

            if is_xbox_userdata(save_path):
                return "dark_souls_remastered_xbox"
        return f"{game_key}_ps4"
    if game_key == "nightreign" and _is_nr_ps_save(save_path):
        return "nightreign_ps"
    if game_key == "elden_ring":
        folder_platform = er_folder_platform(save_path)
        if folder_platform is not None:
            return f"elden_ring_{folder_platform}"
        if _is_er_ps_save(save_path):
            return "elden_ring_ps"
    return game_key


class VanillaSaveWarningDialog(ctk.CTkToplevel):
    """Per-game ban warning. show() returns True when the user continues."""

    def __init__(self, parent, game_key: str, game_name: str, file_name: str):
        super().__init__(parent)
        # Hidden until built to prevent a white flash on Windows.
        self.withdraw()
        self.attributes("-alpha", 0)
        self.title("Vanilla Save File")
        self.resizable(False, False)
        self.transient(parent)

        self._continue = False
        self.dont_show_again = False
        self._dont_show_var = tk.BooleanVar(value=False)

        self.protocol("WM_DELETE_WINDOW", self._on_cancel)
        self._build_ui(game_key, game_name, file_name)

        ds.finish(self, parent)

    def _build_ui(self, game_key: str, game_name: str, file_name: str):
        intro, sections = _GAME_TEXT.get(game_key, ("", []))
        wrap = 520

        main = ctk.CTkFrame(self, fg_color="transparent")
        main.pack(fill=tk.BOTH, expand=True, padx=20, pady=16)

        ds.button_row(
            main,
            [
                {"text": "Continue", "command": self._on_continue},
                {"text": "Cancel", "command": self._on_cancel, "primary": False},
            ],
        )
        ctk.CTkCheckBox(
            main,
            text="Don't show this warning again",
            font=ds.FONT,
            variable=self._dont_show_var,
        ).pack(side=tk.BOTTOM, anchor="w", pady=(12, 0))

        ds.header(
            main, f"Vanilla {game_name} save", icon=".", icon_color=palette.PURPLE_TEXT
        )
        ctk.CTkLabel(
            main,
            text=f"{file_name} - edits can get your account banned online.",
            font=ds.FONT,
            text_color=ds.MUTED,
            anchor="w",
            wraplength=wrap,
            justify=tk.LEFT,
        ).pack(fill=tk.X, pady=(4, 0))

        def build(body):
            if intro:
                ctk.CTkLabel(
                    body,
                    text=intro,
                    font=ds.FONT,
                    wraplength=wrap,
                    justify=tk.LEFT,
                    anchor="w",
                ).pack(fill=tk.X, pady=(0, 4))

            for heading, bullets in sections:
                ctk.CTkLabel(body, text=heading, font=ds.BOLD, anchor="w").pack(
                    fill=tk.X, pady=(8, 2)
                )
                group = ctk.CTkFrame(body, fg_color=ds.BOX, corner_radius=8)
                group.pack(fill=tk.X)
                for i, bullet in enumerate(bullets):
                    text, blocked = (
                        (bullet, None) if isinstance(bullet, str) else bullet
                    )
                    top = 8 if i == 0 else 2
                    bottom = 8 if i == len(bullets) - 1 else 2
                    ctk.CTkLabel(
                        group,
                        text=f"•  {text}",
                        font=ds.FONT,
                        wraplength=wrap - 24,
                        justify=tk.LEFT,
                        anchor="w",
                    ).pack(fill=tk.X, padx=12, pady=(top, 0 if blocked else bottom))
                    if blocked:
                        ctk.CTkLabel(
                            group,
                            text=f"Not possible with the save manager: {blocked}.",
                            font=ds.SMALL,
                            text_color=palette.PURPLE_TEXT,
                            wraplength=wrap - 48,
                            justify=tk.LEFT,
                            anchor="w",
                        ).pack(fill=tk.X, padx=(28, 12), pady=(0, bottom))

            ctk.CTkLabel(
                body,
                text=_GUARANTEE_NOTE,
                font=ds.SMALL,
                text_color=palette.PURPLE_TEXT,
                wraplength=wrap,
                justify=tk.LEFT,
                anchor="w",
            ).pack(fill=tk.X, pady=(12, 0))

        ds.content(main, build, max_height=460, width=wrap + 10, pady=(12, 0))

    def _on_continue(self):
        self._continue = True
        self.dont_show_again = self._dont_show_var.get()
        self.destroy()

    def _on_cancel(self):
        self._continue = False
        self.destroy()

    def show(self) -> bool:
        self.wait_window()
        return self._continue
