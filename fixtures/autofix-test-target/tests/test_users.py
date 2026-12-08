from autofix_test_target.users import get_display_name, get_preference


def test_display_name_ok():
    assert get_display_name({"name": " Ada "}) == "Ada"


def test_preference_present():
    assert get_preference({"theme": "dark"}, "theme") == "dark"
