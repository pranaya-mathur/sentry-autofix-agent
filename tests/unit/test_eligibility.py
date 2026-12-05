from app.integrations.sentry.normalize import NormalizedIssue, StackFrame
from app.workflow.eligibility import EligibilityEngine


def test_operational_ineligible():
    eng = EligibilityEngine()
    issue = NormalizedIssue(
        issue_id="1",
        exception_type="ConnectionError",
        exception_value="payment gateway connection timed out",
        in_app_frames=[StackFrame(filename="ops.py", function="x", in_app=True)],
    )
    result = eng.evaluate(issue)
    assert not result.eligible


def test_typeerror_eligible():
    eng = EligibilityEngine()
    issue = NormalizedIssue(
        issue_id="1",
        exception_type="TypeError",
        exception_value="NoneType",
        in_app_frames=[StackFrame(filename="users.py", function="f", in_app=True)],
    )
    result = eng.evaluate(issue)
    assert result.eligible
