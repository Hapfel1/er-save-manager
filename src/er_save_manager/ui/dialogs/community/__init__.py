"""Community appearance preset and character browsers."""

from __future__ import annotations


def open_appearance_browser(parent, appearance_tab) -> None:
    from er_save_manager.ui.dialogs.community.appearance import ERAppearanceAdapter
    from er_save_manager.ui.dialogs.community.browser import CommunityBrowser

    CommunityBrowser(parent, ERAppearanceAdapter(appearance_tab)).show()


def open_character_browser(parent, character_tab, save_file) -> None:
    from er_save_manager.ui.dialogs.community.browser import CommunityBrowser
    from er_save_manager.ui.dialogs.community.characters import ERCharacterAdapter

    CommunityBrowser(parent, ERCharacterAdapter(character_tab, save_file)).show()


def open_ds_browser(parent, kind: str, game: str, host) -> None:
    """kind "appearance" or "character"; game ds1, ds2 or ds3; host a ds.DSHost."""
    from er_save_manager.ui.dialogs.community.browser import CommunityBrowser
    from er_save_manager.ui.dialogs.community.ds import (
        DSAppearanceAdapter,
        DSCharacterAdapter,
    )

    cls = DSAppearanceAdapter if kind == "appearance" else DSCharacterAdapter
    CommunityBrowser(parent, cls(host, game)).show()
