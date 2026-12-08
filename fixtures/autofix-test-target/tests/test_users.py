from autofix_test_target.users import get_display_name


def test_display_name_ok():
    assert get_display_name({"name": " Ada "}) == "Ada"
