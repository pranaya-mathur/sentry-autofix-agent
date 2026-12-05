from pathlib import Path

import pytest

from app.security.paths import PathEscapeError, normalize_relpath, resolve_safe_path


def test_normalize_rejects_traversal():
    with pytest.raises(PathEscapeError):
        normalize_relpath("../etc/passwd")


def test_normalize_rejects_absolute():
    with pytest.raises(PathEscapeError):
        normalize_relpath("/etc/passwd")


def test_resolve_safe_path(tmp_path: Path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("x")
    p = resolve_safe_path(tmp_path, "src/a.py")
    assert p.exists()
