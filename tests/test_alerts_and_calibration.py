"""Unit tests for calibration countdown, grace period, alert cooldown, and toast safety."""

from __future__ import annotations

from pathlib import Path
import time

import pytest

from axisguard.alerts.engine import AlertEngine, AlertState
from axisguard.alerts.toast import WindowsToastNotifier, build_safe_toast_payload
from axisguard.config import ConfigManager, ThresholdConfig
from axisguard.core.calibration import CalibrationManager, CalibrationState
from axisguard.core.metrics import PostureEvaluation
from tests.test_metrics import make_landmarks


class FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> float:
        self.now += seconds
        return self.now


def _eval(bad: bool, issue: str = "Head Tilted Left") -> PostureEvaluation:
    return PostureEvaluation(
        roll_deg=-18.0 if bad else 0.0,
        roll_delta_deg=-18.0 if bad else 0.0,
        nose_shoulder_ratio=0.35,
        face_scale=0.22,
        slouch_score=0.0,
        shoulder_tilt_ratio=0.0,
        shoulder_delta=0.0,
        is_bad_posture=bad,
        primary_issue=issue if bad else "",
        active_issues=(issue,) if bad else (),
    )


def test_grace_period_ignores_brief_movement() -> None:
    clk = FakeClock()
    engine = AlertEngine(clock=clk)
    th = ThresholdConfig(grace_period_sec=4.0, alert_cooldown_sec=12.0)

    d1 = engine.update(_eval(True), th)
    assert d1.state == AlertState.GRACE_PERIOD
    assert not d1.trigger_notification

    clk.advance(2.5)
    d2 = engine.update(_eval(True), th)
    assert d2.state == AlertState.GRACE_PERIOD
    assert not d2.trigger_notification

    # Recover before 4.0s expires
    clk.advance(0.5)
    d3 = engine.update(_eval(False), th)
    assert d3.state == AlertState.GOOD
    assert not d3.trigger_notification
    assert not d3.new_alert_episode


def test_cooldown_prevents_notification_spam_during_sustained_slouch() -> None:
    clk = FakeClock()
    engine = AlertEngine(clock=clk)
    th = ThresholdConfig(grace_period_sec=4.0, alert_cooldown_sec=10.0)

    engine.update(_eval(True, "Straighten Neck"), th)
    clk.advance(4.1)
    first = engine.update(_eval(True, "Straighten Neck"), th)
    assert first.state == AlertState.ALERTING
    assert first.trigger_notification is True
    assert first.new_alert_episode is True

    # 3 seconds later -> still alerting, but cooldown blocks repeated audio/toast
    clk.advance(3.0)
    second = engine.update(_eval(True, "Straighten Neck"), th)
    assert second.state == AlertState.ALERTING
    assert second.trigger_notification is False
    assert second.new_alert_episode is False

    # After 10s cooldown elapses -> reminder notification triggers once more
    clk.advance(7.5)
    third = engine.update(_eval(True, "Straighten Neck"), th)
    assert third.state == AlertState.ALERTING
    assert third.trigger_notification is True


def test_timed_pause_auto_resumes() -> None:
    clk = FakeClock()
    engine = AlertEngine(clock=clk)
    th = ThresholdConfig(grace_period_sec=4.0, alert_cooldown_sec=10.0)

    engine.pause(duration_sec=900.0)
    d_paused = engine.update(_eval(True), th)
    assert d_paused.state == AlertState.PAUSED
    assert d_paused.paused_remaining_sec == pytest.approx(900.0)

    clk.advance(901.0)
    d_resumed = engine.update(_eval(False), th)
    assert d_resumed.state == AlertState.GOOD


def test_calibration_countdown_computes_median_and_persists(tmp_path: Path) -> None:
    clk = FakeClock()
    cm = ConfigManager(tmp_path / "settings.json")
    cal = CalibrationManager(countdown_sec=3.0, sample_window_sec=1.0, min_samples=3, clock=clk, config_manager=cm)

    cal.start()
    lm = make_landmarks(left_eye=(0.45, 0.30), right_eye=(0.55, 0.305))
    clk.advance(1.5)
    assert cal.update(lm).state == CalibrationState.COUNTDOWN

    clk.advance(0.7)  # t = 2.2s (inside sample window)
    cal.update(lm)
    clk.advance(0.3)
    cal.update(lm)
    clk.advance(0.3)
    cal.update(lm)
    clk.advance(0.3)  # t = 3.1s -> finish
    prog = cal.update(lm)
    assert prog.state == CalibrationState.COMPLETED
    assert prog.baseline is not None
    assert prog.baseline.calibrated is True

    reloaded = cm.load()
    assert reloaded.baseline.calibrated is True
    assert reloaded.baseline.head_roll_deg == pytest.approx(prog.baseline.head_roll_deg, abs=1e-4)


def test_toast_payload_sanitizes_powershell_and_xml_metacharacters() -> None:
    app, title, msg = build_safe_toast_payload(
        'Alert $(Start-Process calc)',
        'Slouch detected "]]>@`whoami`; rm -rf /',
        app_id='AxisGuard"$(id)',
    )
    for field in (app, title, msg):
        for forbidden in ("$", "`", '"', "'", "@", "<", ">", ";", "|", "&", "]"):
            assert forbidden not in field

    sent = []
    notifier = WindowsToastNotifier(sender=lambda a, t, m, i: sent.append((a, t, m, i)))
    notifier.notify("Tilt $(evil)", "Fix neck")
    time.sleep(0.1)
    notifier.close()
    assert len(sent) == 1
    assert "$" not in sent[0][1]


def test_shoulder_grace_period_is_independent_from_head_tilt() -> None:
    clk = FakeClock()
    engine = AlertEngine(clock=clk)
    th = ThresholdConfig(grace_period_sec=4.0, shoulder_grace_period_sec=9.0, alert_cooldown_sec=10.0)

    shoulder_eval = _eval(True, "Shoulder Imbalance (Sustained)")
    engine.update(shoulder_eval, th)

    # At 5.0s: head tilt would alert (>4s), but shoulders remain in grace period (<9s)
    clk.advance(5.0)
    mid = engine.update(shoulder_eval, th)
    assert mid.state == AlertState.GRACE_PERIOD
    assert mid.grace_remaining_sec == pytest.approx(4.0, abs=1e-6)
    assert not mid.trigger_notification

    # At 9.2s: sustained shoulder imbalance triggers alert
    clk.advance(4.2)
    alert = engine.update(shoulder_eval, th)
    assert alert.state == AlertState.ALERTING
    assert alert.issue == "Shoulder Imbalance (Sustained)"
    assert alert.trigger_notification is True


def test_v1_schema_migrates_old_shoulder_default_safely(tmp_path: Path) -> None:
    cfg_path = tmp_path / "settings.json"
    cfg_path.write_text(
        '{"schema_version": 1, "thresholds": {"shoulder_imbalance_threshold": 0.08}}',
        encoding="utf-8",
    )
    loaded = ConfigManager(cfg_path).load()
    assert loaded.thresholds.shoulder_imbalance_threshold == pytest.approx(0.14)
    assert loaded.thresholds.shoulder_grace_period_sec == pytest.approx(9.0)
