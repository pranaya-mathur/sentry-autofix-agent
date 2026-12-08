from app.integrations.sentry.normalize import _normalize_release


def test_release_string():
    assert _normalize_release("autofix-test-target@1.0.0") == "autofix-test-target@1.0.0"


def test_release_object():
    assert (
        _normalize_release({"version": "autofix-test-target@1.0.0", "id": 1})
        == "autofix-test-target@1.0.0"
    )


def test_release_none():
    assert _normalize_release(None) is None
