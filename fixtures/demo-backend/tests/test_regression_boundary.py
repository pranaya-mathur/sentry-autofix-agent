from demo_backend.users import clamp_percentage


def test_clamp_upper_bound():
    assert clamp_percentage(150) == 100
