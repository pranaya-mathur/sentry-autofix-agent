from autofix_test_target.users import get_preference


def test_preference_missing_returns_none():
    assert get_preference({}, "theme") is None
