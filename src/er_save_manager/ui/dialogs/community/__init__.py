"""Community appearance preset and character browsers."""

from __future__ import annotations


def open_appearance_browser(parent, appearance_tab, contribute_face=False) -> None:
    """contribute_face opens the Contribute tab with the current face selected."""
    from er_save_manager.ui.dialogs.community.appearance import ERAppearanceAdapter
    from er_save_manager.ui.dialogs.community.browser import CommunityBrowser

    adapter = ERAppearanceAdapter(appearance_tab)
    browser = CommunityBrowser(parent, adapter)
    browser.show()
    if contribute_face:
        browser.tabview.set(adapter.contribute_tab_name)
        adapter.contrib_slot_var.set(adapter.current_face_label)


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
