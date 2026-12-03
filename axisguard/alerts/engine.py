"""Anti-false-positive posture alert state machine with grace period and pause timers."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import time
from typing import Callable, Optional

from axisguard.config import ThresholdConfig
from axisguard.core.metrics import PostureEvaluation


class AlertState(str, Enum):
    GOOD = "good"
    GRACE_PERIOD = "grace_period"
    ALERTING = "alerting"
    PAUSED = "paused"
    NO_SUBJECT = "no_subject"


@dataclass(frozen=True)
class AlertDecision:
    """Output of the alert state machine for the current frame."""

    state: AlertState
    issue: str
    bad_duration_sec: float
    grace_remaining_sec: float
    trigger_notification: bool
    new_alert_episode: bool
    paused_remaining_sec: Optional[float] = None


class AlertEngine:
    """Tracks sustained bad posture across frames with a configurable grace period."""

    def __init__(self, clock: Callable[[], float] | None = None) -> None:
        self._clock = clock or time.monotonic
        self._state = AlertState.GOOD
        self._bad_since: Optional[float] = None
        self._paused = False
        self._paused_until: Optional[float] = None
        self._active_issue = ""
        self._episode_counted = False
        self._last_notified_at: Optional[float] = None

    @property
    def state(self) -> AlertState:
        return self._state

    @property
    def is_paused(self) -> bool:
        self._check_pause_expiry(self._clock())
        return self._paused

    def pause(self, duration_sec: Optional[float] = None) -> None:
        """Pause monitoring indefinitely or for ``duration_sec`` seconds."""
        now = self._clock()
        self._paused = True
        self._paused_until = (now + max(1.0, float(duration_sec))) if duration_sec is not None else None
        self._bad_since = None
        self._active_issue = ""
        self._episode_counted = False
        self._state = AlertState.PAUSED

    def resume(self) -> None:
        """Resume active posture monitoring immediately."""
        self._paused = False
        self._paused_until = None
        self._bad_since = None
        self._active_issue = ""
        self._episode_counted = False
        self._state = AlertState.GOOD

    def reset(self, clear_cooldown: bool = False) -> None:
        """Reset transient timers without changing pause state."""
        self._bad_since = None
        self._active_issue = ""
        self._episode_counted = False
        if clear_cooldown:
            self._last_notified_at = None
        if not self._paused:
            self._state = AlertState.GOOD

    def _check_pause_expiry(self, now: float) -> None:
        if self._paused and self._paused_until is not None and now >= self._paused_until:
            self.resume()

    def update(
        self,
        evaluation: Optional[PostureEvaluation],
        thresholds: ThresholdConfig,
    ) -> AlertDecision:
        """Advance alert state machine for a new posture evaluation."""
        now = self._clock()
        self._check_pause_expiry(now)

        if self._paused:
            rem = max(0.0, self._paused_until - now) if self._paused_until is not None else None
            self._state = AlertState.PAUSED
            return AlertDecision(
                state=AlertState.PAUSED,
                issue="",
                bad_duration_sec=0.0,
                grace_remaining_sec=thresholds.grace_period_sec,
                trigger_notification=False,
                new_alert_episode=False,
                paused_remaining_sec=rem,
            )

        if evaluation is None:
            self._bad_since = None
            self._active_issue = ""
            self._episode_counted = False
            self._state = AlertState.NO_SUBJECT
            return AlertDecision(
                state=AlertState.NO_SUBJECT,
                issue="",
                bad_duration_sec=0.0,
                grace_remaining_sec=thresholds.grace_period_sec,
                trigger_notification=False,
                new_alert_episode=False,
            )

        if not evaluation.is_bad_posture:
            self._bad_since = None
            self._active_issue = ""
            self._episode_counted = False
            self._state = AlertState.GOOD
            return AlertDecision(
                state=AlertState.GOOD,
                issue="",
                bad_duration_sec=0.0,
                grace_remaining_sec=thresholds.grace_period_sec,
                trigger_notification=False,
                new_alert_episode=False,
            )

        if self._bad_since is None:
            self._bad_since = now

        self._active_issue = evaluation.primary_issue or "Check Posture"
        bad_duration = max(0.0, now - self._bad_since)
        grace_sec = max(1.0, float(thresholds.grace_period_sec))

        if bad_duration < grace_sec:
            self._state = AlertState.GRACE_PERIOD
            return AlertDecision(
                state=AlertState.GRACE_PERIOD,
                issue=self._active_issue,
                bad_duration_sec=bad_duration,
                grace_remaining_sec=max(0.0, grace_sec - bad_duration),
                trigger_notification=False,
                new_alert_episode=False,
            )

        self._state = AlertState.ALERTING
        new_episode = not self._episode_counted
        self._episode_counted = True

        cooldown_sec = max(3.0, float(thresholds.alert_cooldown_sec))
        cooldown_elapsed = (
            self._last_notified_at is None or (now - self._last_notified_at) >= cooldown_sec
        )
        should_notify = cooldown_elapsed
        if should_notify:
            self._last_notified_at = now

        return AlertDecision(
            state=AlertState.ALERTING,
            issue=self._active_issue,
            bad_duration_sec=bad_duration,
            grace_remaining_sec=0.0,
            trigger_notification=should_notify,
            new_alert_episode=new_episode,
        )
