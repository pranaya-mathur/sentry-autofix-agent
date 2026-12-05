import pytest
from demo_backend.users import parse_api_status


def test_malformed_api_payload():
    with pytest.raises(ValueError, match="missing status"):
        parse_api_status({"data": {}})
