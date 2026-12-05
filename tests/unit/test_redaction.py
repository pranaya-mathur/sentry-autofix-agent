from app.security.redaction import Redactor


def test_redacts_api_keys_and_tokens():
    r = Redactor()
    text = "Authorization: Bearer sk-abc1234567890 and ghp_abcdefghijklmnopqrstuv"
    out = r.redact_text(text)
    assert "sk-abc" not in out
    assert "ghp_" not in out
    assert "REDACTED" in out


def test_redacts_mapping_secrets():
    r = Redactor()
    out = r.redact_mapping({"password": "hunter2", "ok": "value"})
    assert out["password"] == "[REDACTED]"
    assert out["ok"] == "value"
