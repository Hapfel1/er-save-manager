from er_save_manager.ui.tree_sort import _key


def test_sort_key_orders_numbers_and_text():
    texts = ["Set *", "10/12", "1,200", "3/10", "Clear", "90", "Item 10", "Item 9"]
    assert sorted(texts, key=_key) == [
        "90",
        "1,200",
        "3/10",
        "10/12",
        "Clear",
        "Item 9",
        "Item 10",
        "Set *",
    ]
