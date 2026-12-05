import pytest
from demo_backend.users import parse_age


def test_blank_age_raises():
    with pytest.raises(ValueError, match="age is required"):
        parse_age("")
