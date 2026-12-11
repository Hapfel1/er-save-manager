"""Leaked Dagger records: detected only where a later load would overflow
the gaitem table, removed without touching the inventory."""

from er_save_manager.fixes.structural_scan import (
    LeakedGaitemRecordsFix,
    leaked_gaitem_indices,
)
from er_save_manager.parser.save import Save


def test_leaked_records_removed(sanitized_save_copy):
    save = Save.from_file(str(sanitized_save_copy))
    fix = LeakedGaitemRecordsFix()
    # 1950 leaked of 2694 live: overflows; 650 of 1636: fits
    assert fix.detect(save, 4) and not fix.detect(save, 5)
    held = list(save.character_slots[4].inventory_held.common_items)

    assert fix.apply(save, 4).applied
    save.recalculate_checksums()
    save.to_file(str(sanitized_save_copy))

    reloaded = Save.from_file(str(sanitized_save_copy))
    slot = reloaded.character_slots[4]
    assert leaked_gaitem_indices(slot) == []
    assert not fix.detect(reloaded, 4)
    assert [
        (i.gaitem_handle, i.quantity) for i in slot.inventory_held.common_items
    ] == [(i.gaitem_handle, i.quantity) for i in held]
