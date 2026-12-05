from pathlib import Path

from app.validation.policy import analyze_unified_diff, load_repair_policy


def test_rejects_protected_path():
    policy = load_repair_policy(Path("policies"))
    patch = """diff --git a/.env b/.env
--- a/.env
+++ b/.env
@@ -1 +1 @@
-a
+b
"""
    stats = analyze_unified_diff(patch, policy)
    assert any("Protected path" in v for v in stats.violations)


def test_accepts_minimal_source_patch():
    policy = load_repair_policy(Path("policies"))
    patch = """diff --git a/src/demo_backend/users.py b/src/demo_backend/users.py
--- a/src/demo_backend/users.py
+++ b/src/demo_backend/users.py
@@ -1,3 +1,4 @@
+x = 1
 def foo():
     pass
"""
    stats = analyze_unified_diff(patch, policy)
    assert stats.source_files == ["src/demo_backend/users.py"]
    assert not any("Protected path" in v for v in stats.violations)
