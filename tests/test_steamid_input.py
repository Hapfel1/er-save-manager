from er_save_manager.ui.tabs.steamid_patcher_tab import parse_steam_input, to_steamid64

ACCOUNT_64 = "76561198000233116"


def test_every_format_converts_to_the_same_steamid64():
    for text in (
        ACCOUNT_64,
        "[U:1:39967388]",
        "U:1:39967388",
        "39967388",
        "STEAM_0:0:19983694",
        "STEAM_1:0:19983694",
    ):
        assert to_steamid64(text, "F") == (ACCOUNT_64, None), text


def test_steamid2_low_bit():
    assert to_steamid64("STEAM_0:1:19983694", "F")[0] == "76561198000233117"


def test_invalid_input_is_refused_with_the_field_name():
    for text in (
        "",
        "0",
        "4294967296",
        "00000000000000000",
        "[U:0:5]",
        "STEAM_0:2:5",
        "765611980000000012",
        "name",
    ):
        value, error = to_steamid64(text, "New SteamID")
        assert value is None and error.startswith("New SteamID:"), text


def test_profile_links_and_friend_codes():
    friend = str(76561197960265728 + 0x3DA06EA1)
    for text, expected in (
        (f"https://steamcommunity.com/profiles/{ACCOUNT_64}/", ACCOUNT_64),
        ("steamcommunity.com/profiles/%5BU:1:39967388%5D", ACCOUNT_64),
        (f"  <HTTP://STEAMCOMMUNITY.COM/Profiles/{ACCOUNT_64}?l=en>", ACCOUNT_64),
        ("https://s.team/p/ftpb-jvpc", friend),
        ("https://steamcommunity.com/user/ftpb-jvpc/TOKEN", friend),
        ("FTPB-JVPC", friend),
    ):
        assert parse_steam_input(text, "F") == (expected, None, None), text
    for text in (
        "https://steamcommunity.com/id/Some_Name/",
        "steamcommunity.com/id/Some_Name/home",
        "Some_Name",
    ):
        assert parse_steam_input(text, "F") == (None, "Some_Name", None), text
    for text in ("https://example.com/", "steamcommunity.com/id/a b", "a"):
        steamid, vanity, error = parse_steam_input(text, "F")
        assert steamid is None and vanity is None and error, text


def test_ds3_hex_steamid_folder_resolves_to_steamid64(tmp_path):
    from er_save_manager.games.game_profiles import PROFILES_BY_KEY
    from er_save_manager.ui.dialogs.steamid_mismatch import folder_steam64

    folder = tmp_path / f"{int(ACCOUNT_64):016x}"
    folder.mkdir()
    save = folder / "DS30000.sl2"
    profile = PROFILES_BY_KEY["dark_souls_3"]
    assert folder_steam64(save, profile) == int(ACCOUNT_64)
