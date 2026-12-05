from demo_backend.users import get_preference


def test_missing_preference():
    assert get_preference({}, "theme") is None
