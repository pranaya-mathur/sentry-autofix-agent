from demo_backend.users import clamp_percentage, get_display_name, get_preference, parse_age


def test_display_name_ok():
    assert get_display_name({"name": " Ada "}) == "Ada"


def test_preference_ok():
    assert get_preference({"theme": "dark"}, "theme") == "dark"


def test_parse_age_ok():
    assert parse_age("42") == 42


def test_clamp_mid():
    assert clamp_percentage(50) == 50
