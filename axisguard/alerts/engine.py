"""Anti-false-positive posture alert state machine with independent shoulder grace period."""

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
    writing_mode: bool = False


def _is_shoulder_issue(issue: str) -> bool:
    return issue.startswith("Shoulder") or issue == "Uneven Shoulders"


class AlertEngine:
    """Tracks sustained bad posture across frames with independent head vs shoulder grace."""

    def __init__(self, clock: Callable[[], float] | None = None) -> None:
        self._clock = clock or time.monotonic
        self._state = AlertState.GOOD
        self._head_bad_since: Optional[float] = None
        self._shoulder_bad_since: Optional[float] = None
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
        self._clear_streaks()
        self._state = AlertState.PAUSED

    def resume(self) -> None:
        """Resume active posture monitoring immediately."""
        self._paused = False
        self._paused_until = None
        self._clear_streaks()
        self._state = AlertState.GOOD

    def reset(self, clear_cooldown: bool = False) -> None:
        """Reset transient timers without changing pause state."""
        self._clear_streaks()
        if clear_cooldown:
            self._last_notified_at = None
        if not self._paused:
            self._state = AlertState.GOOD

    def _clear_streaks(self) -> None:
        self._head_bad_since = None
        self._shoulder_bad_since = None
        self._active_issue = ""
        self._episode_counted = False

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
        writing_mode = bool(thresholds.writing_mode)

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
                writing_mode=writing_mode,
            )

        if evaluation is None:
            self._clear_streaks()
            self._state = AlertState.NO_SUBJECT
            return AlertDecision(
                state=AlertState.NO_SUBJECT,
                issue="",
                bad_duration_sec=0.0,
                grace_remaining_sec=thresholds.grace_period_sec,
                trigger_notification=False,
                new_alert_episode=False,
                writing_mode=writing_mode,
            )

        if not evaluation.is_bad_posture:
            self._clear_streaks()
            self._state = AlertState.GOOD
            return AlertDecision(
                state=AlertState.GOOD,
                issue="",
                bad_duration_sec=0.0,
                grace_remaining_sec=thresholds.grace_period_sec,
                trigger_notification=False,
                new_alert_episode=False,
                writing_mode=writing_mode,
            )

        issues = evaluation.active_issues or (evaluation.primary_issue or "Check Posture",)
        head_issues = [iss for iss in issues if not _is_shoulder_issue(iss)]
        shoulder_issues = [iss for iss in issues if _is_shoulder_issue(iss)]

        if head_issues:
            if self._head_bad_since is None:
                self._head_bad_since = now
        else:
            self._head_bad_since = None

        if shoulder_issues:
            if self._shoulder_bad_since is None:
                self._shoulder_bad_since = now
        else:
            self._shoulder_bad_since = None

        head_grace = max(1.0, float(thresholds.grace_period_sec))
        shoulder_grace = max(1.0, float(thresholds.shoulder_grace_period_sec))

        head_dur = max(0.0, now - self._head_bad_since) if self._head_bad_since is not None else 0.0
        shoulder_dur = (
            max(0.0, now - self._shoulder_bad_since) if self._shoulder_bad_since is not None else 0.0
        )

        head_alerting = bool(head_issues) and head_dur >= head_grace
        shoulder_alerting = bool(shoulder_issues) and shoulder_dur >= shoulder_grace

        if head_alerting or shoulder_alerting:
            if head_alerting and (not shoulder_alerting or not _is_shoulder_issue(evaluation.primary_issue)):
                chosen_issue = head_issues[0]
                bad_duration = head_dur
            else:
                chosen_issue = shoulder_issues[0] if shoulder_issues else head_issues[0]
                bad_duration = shoulder_dur if shoulder_alerting else head_dur

            self._active_issue = chosen_issue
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
                writing_mode=writing_mode,
            )

        # In grace period: choose the active issue with less grace time remaining
        if head_issues and not shoulder_issues:
            chosen_issue = head_issues[0]
            bad_duration = head_dur
            grace_rem = max(0.0, head_grace - head_dur)
        elif shoulder_issues and not head_issues:
            chosen_issue = shoulder_issues[0]
            bad_duration = shoulder_dur
            grace_rem = max(0.0, shoulder_grace - shoulder_dur)
        else:
            head_rem = max(0.0, head_grace - head_dur)
            sh_rem = max(0.0, shoulder_grace - shoulder_dur)
            if head_rem <= sh_rem:
                chosen_issue = head_issues[0]
                bad_duration = head_dur
                grace_rem = head_rem
            else:
                chosen_issue = shoulder_issues[0]
                bad_duration = shoulder_dur
                grace_rem = sh_rem

        self._active_issue = chosen_issue
        self._state = AlertState.GRACE_PERIOD
        return AlertDecision(
            state=AlertState.GRACE_PERIOD,
            issue=self._active_issue,
            bad_duration_sec=bad_duration,
            grace_remaining_sec=grace_rem,
            trigger_notification=False,
            new_alert_episode=False,
            writing_mode=writing_mode,
        )
