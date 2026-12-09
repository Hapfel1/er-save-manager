"""Flag range page: range input limits and staging claims."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from er_save_manager.games.DSR.save import DSRCharacter
from er_save_manager.ui import pending
from er_save_manager.ui.flag_range import MAX_SPAN, StagedFlagRange, parse_range
from er_save_manager.ui.pending import PendingBar, PendingPage


def test_parse_range():
    assert parse_range(" 100 ", "102") == range(100, 103)
    assert len(parse_range("0", str(MAX_SPAN - 1))) == MAX_SPAN
    for first, last, message in (
        ("", "5", "Type the first and last flag id."),
        ("-1", "5", "From is not a flag id."),
        ("1", "x", "To is not a flag id."),
        ("9", "5", "To is lower than From."),
        ("0", str(MAX_SPAN), f"The range holds {MAX_SPAN + 1:,} ids."),
    ):
        with pytest.raises(ValueError, match=message):
            parse_range(first, last)


def test_dsr_range_edit_claims_the_flags_page_bits(monkeypatch):
    char = DSRCharacter(slot_index=0, _data=bytearray(0x40000))
    char._flag_base_cache = 0x1000
    # Group 0 area 100 and group 1 area 0 share their storage
    assert char.flag_bits([1000000]) == char.flag_bits([10000000])

    # The Flags page claims the bits of its staged ids
    flags_staged = {10000000: True, 1460: True}

    def drop(keys: set) -> None:
        for flag in list(flags_staged):
            if char.flag_bits([flag]) & keys:
                del flags_staged[flag]

    flags_page = PendingPage(
        "Event flags",
        changes=lambda: len(flags_staged),
        prepare=lambda: lambda: None,
        discard=flags_staged.clear,
        details=lambda: [(f"Flag {f}", "Off", "On") for f in flags_staged],
        claims=lambda: char.flag_bits(flags_staged),
        drop_claims=drop,
    )
    page = StagedFlagRange(
        None, "Flag range", lambda: char, {}, keys=lambda c, ids: c.flag_bits(ids)
    )
    range_page = PendingPage(
        "Flag range",
        page.changes,
        page.prepare,
        page.discard,
        details=page.details,
        claims=page.claims,
        drop_claims=page.drop_claims,
    )
    toasts = []
    bar = SimpleNamespace(
        _pages=[flags_page, range_page],
        _update=lambda: None,
        _field_names=PendingBar._field_names,
        _show_toast=lambda text, **_k: toasts.append(text),
    )
    monkeypatch.setitem(
        pending._hooks, "claim", lambda name, keys: PendingBar._claim(bar, name, keys)
    )

    # 30000000 is in no stored group: listed, never staged
    page.stage([1000000, 30000000], True)
    assert page._staged == {1000000: True}
    assert page.claims() == char.flag_bits([10000000])
    assert flags_staged == {1460: True}
    assert toasts == [
        "Unstaged on Event flags: Flag 10000000. The edit on Flag range "
        "changes the same data."
    ]

    page.prepare()()
    assert char.get_flag(10000000) and not char.get_flag(1460)
