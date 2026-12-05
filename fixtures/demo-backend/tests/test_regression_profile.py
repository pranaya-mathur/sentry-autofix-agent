from demo_backend.profiles import build_profile_card


def test_profile_card_none_title():
    assert build_profile_card({"id": 1, "name": "Ada"}, None) == "PROFILE::1:Ada"
