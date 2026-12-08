from pathlib import Path

from app.validation.patch_normalize import git_apply_check, normalize_candidate_patch


def test_normalize_malformed_hunk_header(tmp_path: Path):
    src = tmp_path / "src"
    src.mkdir()
    target = src / "users.py"
    target.write_text(
        'def get_display_name(user):\n    return user["name"].strip()\n',
        encoding="utf-8",
    )
    # minimal git repo for apply check
    import subprocess

    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-m", "i"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
    )

    bad = """diff --git a/src/users.py b/src/users.py
--- a/src/users.py
+++ b/src/users.py
@@ def get_display_name(user):
-def get_display_name(user):
-    return user["name"].strip()
+def get_display_name(user):
+    if user is None:
+        return ""
+    return user["name"].strip()
"""
    assert not git_apply_check(tmp_path, bad)
    fixed = normalize_candidate_patch(tmp_path, bad)
    assert git_apply_check(tmp_path, fixed)
    assert "@@ -" in fixed
