"""Security and persistence regression tests for AxisGuard."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from axisguard.config import ConfigManager
from axisguard.security import (
    SecurityError,
    read_bounded_json,
    resolve_safe_path,
    verify_sha256_bytes,
)
from axisguard.storage.database import PostureDatabase


def test_path_traversal_blocked(tmp_path: Path) -> None:
    base = tmp_path / "safe"
    base.mkdir()
    ok = resolve_safe_path(base, "sub/file.txt")
    assert ok.is_relative_to(base.resolve())

    with pytest.raises(SecurityError):
        resolve_safe_path(base, "../secret.txt")

    with pytest.raises(SecurityError):
        resolve_safe_path(base, str(tmp_path / "outside.txt"))


def test_config_rejects_nan_oversized_and_out_of_range_values(tmp_path: Path) -> None:
    cfg_path = tmp_path / "settings.json"
    # NaN injection must fall back safely to defaults
    cfg_path.write_text('{"thresholds": {"head_tilt_deg": NaN}}', encoding="utf-8")
    cm = ConfigManager(cfg_path)
    loaded = cm.load()
    assert loaded.thresholds.head_tilt_deg == 12.0

    # Oversized config (>256KB) rejected by bounded reader
    cfg_path.write_text("{" + ('"x":"' + "a" * 300_000 + '"}'), encoding="utf-8")
    with pytest.raises(SecurityError):
        read_bounded_json(cfg_path)

    # Out-of-range values clamped strictly
    cfg_path.write_text(
        '{"thresholds": {"head_tilt_deg": 999, "grace_period_sec": -5}, "camera": {"device_index": true}}',
        encoding="utf-8",
    )
    clamped = cm.load()
    assert clamped.thresholds.head_tilt_deg == 25.0
    assert clamped.thresholds.grace_period_sec == 2.0
    assert clamped.camera.device_index == 0  # bool rejected for int field


def test_sha256_constant_time_verification() -> None:
    payload = b"axisguard-verified-model-bytes"
    import hashlib

    digest = hashlib.sha256(payload).hexdigest()
    assert verify_sha256_bytes(payload, digest) is True
    assert verify_sha256_bytes(payload + b"!", digest) is False
    assert verify_sha256_bytes(payload, "not-a-hex-digest") is False


def test_sqlite_parameterized_queries_and_secure_wipe(tmp_path: Path) -> None:
    db = PostureDatabase(tmp_path / "axisguard.db")
    try:
        sid = db.create_session()
        malicious_issue = "Tilt'); DROP TABLE sessions;--"
        db.record_event(sid, issue_type=malicious_issue, roll_deg=14.2)
        db.update_session(
            sid,
            active_seconds=120.0,
            good_seconds=90.0,
            warning_seconds=15.0,
            alert_seconds=15.0,
            alert_count=1,
            top_issue=malicious_issue,
            ended=True,
        )
        sessions = db.get_recent_sessions()
        assert len(sessions) == 1
        assert sessions[0].top_issue == malicious_issue
        assert math.isclose(sessions[0].good_posture_pct, 75.0)

        db.clear_all_history()
        assert db.get_recent_sessions() == []
        stats = db.get_aggregate_stats()
        assert stats.total_sessions == 0
        assert stats.total_alerts == 0
    finally:
        db.close()
