"""Tests for verified Telugu/English voice alerts, break reminder, CSV security, and mutex."""

from __future__ import annotations

from pathlib import Path
import shutil

import pytest

from axisguard.alerts.audio import AudioAlertPlayer
from axisguard.alerts.engine import AlertState
from axisguard.alerts.voice import (
    PINNED_VOICE_SHA256,
    VoiceIntegrityError,
    load_verified_voice_wav,
    resolve_clip_id,
)
from axisguard.config import AlertConfig
from axisguard.core.analytics import BreakReminder
from axisguard.security import SecurityError
from axisguard.storage.database import PostureDatabase
from axisguard.utils.single_instance import SingleInstanceGuard


def test_all_telugu_and_english_voice_assets_verify_sha256() -> None:
    for lang, clips in PINNED_VOICE_SHA256.items():
        for clip_id in clips:
            data = load_verified_voice_wav(clip_id, language=lang)
            assert data[:4] == b"RIFF"
            assert len(data) > 1024


def test_tampered_voice_asset_and_traversal_rejected(tmp_path: Path) -> None:
    voice_dir = tmp_path / "voice"
    (voice_dir / "te").mkdir(parents=True)
    (voice_dir / "te" / "head_left.wav").write_bytes(b"corrupted-audio-payload")

    with pytest.raises(VoiceIntegrityError):
        load_verified_voice_wav("head_left", language="te", voice_dir=voice_dir)

    with pytest.raises((KeyError, SecurityError)):
        load_verified_voice_wav("../evil", language="te", voice_dir=voice_dir)


def test_voice_clip_mapping_and_player_modes() -> None:
    assert resolve_clip_id("Head Tilted Left") == "head_left"
    assert resolve_clip_id("Head Tilted Right") == "head_right"
    assert resolve_clip_id("Leaning Forward") == "leaning_forward"
    assert resolve_clip_id("Straighten Neck") == "straighten_neck"
    assert resolve_clip_id("Shoulder Imbalance (Sustained)") == "shoulder_imbalance"
    assert resolve_clip_id("Study Break Reminder") == "break_reminder"

    cfg = AlertConfig.from_dict({"audio_mode": "invalid", "voice_language": "fr", "break_interval_min": 999})
    assert cfg.audio_mode == "voice_and_chime"
    assert cfg.voice_language == "te"
    assert cfg.break_interval_min == 120

    player = AudioAlertPlayer(volume=0.05, audio_mode="voice_only", voice_language="te")
    try:
        player.play_alert("Head Tilted Left")
        player.set_voice_language("en")
        player.play_test_voice()
    finally:
        player.close()


def test_break_reminder_fires_and_auto_resets_when_away() -> None:
    br = BreakReminder(auto_reset_away_sec=60.0)
    triggered = False
    for _ in range(15 * 60):
        if br.observe(AlertState.GOOD, 1.0, enabled=True, interval_min=15):
            triggered = True
            break
    assert triggered is True
    assert br.study_streak_sec == 0.0

    # Accumulate 5 minutes, then step away >= 60s -> streak resets automatically
    for _ in range(300):
        br.observe(AlertState.GOOD, 1.0, enabled=True, interval_min=15)
    assert br.study_streak_sec == pytest.approx(300.0)

    for _ in range(60):
        br.observe(AlertState.NO_SUBJECT, 1.0, enabled=True, interval_min=15)
    assert br.study_streak_sec == 0.0


def test_csv_export_neutralizes_formula_injection(tmp_path: Path) -> None:
    db = PostureDatabase(tmp_path / "axisguard.db")
    try:
        sid = db.create_session()
        db.update_session(
            sid,
            active_seconds=120.0,
            good_seconds=100.0,
            warning_seconds=10.0,
            alert_seconds=10.0,
            alert_count=2,
            top_issue="=HYPERLINK(\"http://evil\",\"bad\")",
            ended=True,
        )
        out_dir = tmp_path / "exports"
        csv_file = db.export_sessions_csv(out_dir)
        text = csv_file.read_text(encoding="utf-8")
        assert "'=HYPERLINK" in text
    finally:
        db.close()
        shutil.rmtree(tmp_path / "exports", ignore_errors=True)


def test_single_instance_mutex_blocks_duplicate_process() -> None:
    name = "Local\\AxisGuard_Test_Mutex_v011"
    g1 = SingleInstanceGuard(name)
    g2 = SingleInstanceGuard(name)
    assert g1.acquire() is True
    try:
        assert g2.acquire() is False
        assert g2.already_running is True
    finally:
        g1.release()
    assert g2.acquire() is True
    g2.release()
