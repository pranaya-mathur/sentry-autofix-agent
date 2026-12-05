from demo_backend.users import get_display_name


def test_display_name_none():
    assert get_display_name(None) == ""
