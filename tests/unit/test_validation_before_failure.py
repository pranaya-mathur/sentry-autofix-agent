from app.validation.engine import ValidationEngine


def test_nonzero_exit_without_defect_evidence_rejected():
    ok, reason = ValidationEngine._assess_before_failure(
        {
            "exit_code": 2,
            "stdout": "ERROR: file not found",
            "stderr": "",
            "timed_out": False,
        },
        "tests/test_regression_null.py",
    )
    assert ok is False


def test_typeerror_failure_accepted():
    ok, reason = ValidationEngine._assess_before_failure(
        {
            "exit_code": 1,
            "stdout": "FAILED tests/test_regression_null.py::test_display_name_none - TypeError: 'NoneType' object is not subscriptable",
            "stderr": "",
            "timed_out": False,
        },
        "tests/test_regression_null.py",
    )
    assert ok is True
    assert reason == "ok"


def test_no_tests_collected_rejected():
    ok, reason = ValidationEngine._assess_before_failure(
        {
            "exit_code": 5,
            "stdout": "collected 0 items\nno tests collected",
            "stderr": "",
            "timed_out": False,
        },
        "tests/test_regression_null.py",
    )
    assert ok is False
