"""ER PlayerGameData online counters."""


def test_online_counters(sanitized_save_readonly):
    pgd = sanitized_save_readonly.characters[1].player_game_data
    assert (
        pgd.total_summon_count,
        pgd.coop_success_count,
        pgd.invasions_success_count,
        pgd.invaders_killed,
    ) == (47, 1, 0, 0)
    assert (
        sanitized_save_readonly.characters[5].player_game_data.total_summon_count == 166
    )
