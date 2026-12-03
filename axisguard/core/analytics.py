"""Real-time study session duration and good-posture percentage tracker."""

from __future__ import annotations

from dataclasses import dataclass
import time
from typing import Callable, Optional

from axisguard.alerts.engine import AlertDecision, AlertState
from axisguard.storage.database import PostureDatabase

_MAX_FRAME_DT_SEC = 1.5


@dataclass(frozen=True)
class SessionSummary:
    session_id: Optional[int]
    active_seconds: float
    good_seconds: float
    warning_seconds: float
    alert_seconds: float
    good_posture_pct: float
    alert_count: int = 0
    top_issue: str = "None"


class SessionTracker:
    """Tracks active study duration and posture quality percentage with periodic DB checkpoints."""

    def __init__(
        self,
        db: Optional[PostureDatabase] = None,
        clock: Callable[[], float] | None = None,
        flush_interval_sec: float = 15.0,
    ) -> None:
        self._db = db
        self._clock = clock or time.monotonic
        self._flush_interval = max(2.0, float(flush_interval_sec))
        self._session_id: Optional[int] = db.create_session() if db is not None else None

        now = self._clock()
        self._last_tick = now
        self._last_flush = now

        self._active_seconds = 0.0
        self._good_seconds = 0.0
        self._warning_seconds = 0.0
        self._alert_seconds = 0.0
        self._alert_count = 0
        self._top_issue = "None"

    @property
    def session_id(self) -> Optional[int]:
        return self._session_id

    def observe(self, decision: AlertDecision) -> SessionSummary:
        """Update session durations for the current worker cycle."""
        now = self._clock()
        dt = max(0.0, min(_MAX_FRAME_DT_SEC, now - self._last_tick))
        self._last_tick = now

        if decision.state in (AlertState.GOOD, AlertState.GRACE_PERIOD, AlertState.ALERTING):
            self._active_seconds += dt
            if decision.state == AlertState.GOOD:
                self._good_seconds += dt
            elif decision.state == AlertState.GRACE_PERIOD:
                self._warning_seconds += dt
            else:
                self._alert_seconds += dt

        if self._db is not None and (now - self._last_flush) >= self._flush_interval:
            self.flush(ended=False)

        return self.summary()

    def summary(self) -> SessionSummary:
        pct = (
            max(0.0, min(100.0, (self._good_seconds / self._active_seconds) * 100.0))
            if self._active_seconds > 0.0
            else 100.0
        )
        return SessionSummary(
            session_id=self._session_id,
            active_seconds=self._active_seconds,
            good_seconds=self._good_seconds,
            warning_seconds=self._warning_seconds,
            alert_seconds=self._alert_seconds,
            good_posture_pct=pct,
            alert_count=self._alert_count,
            top_issue=self._top_issue,
        )

    def flush(self, ended: bool = False) -> None:
        """Persist current session totals to local SQLite database."""
        if self._db is None or self._session_id is None:
            return
        self._last_flush = self._clock()
        self._db.update_session(
            self._session_id,
            active_seconds=self._active_seconds,
            good_seconds=self._good_seconds,
            warning_seconds=self._warning_seconds,
            alert_seconds=self._alert_seconds,
            alert_count=self._alert_count,
            top_issue=self._top_issue if self._top_issue != "None" else "",
            ended=ended,
        )

    def reset_for_new_session(self) -> None:
        """Start a fresh session row (e.g. after clearing history)."""
        self._active_seconds = 0.0
        self._good_seconds = 0.0
        self._warning_seconds = 0.0
        self._alert_seconds = 0.0
        self._alert_count = 0
        self._top_issue = "None"
        now = self._clock()
        self._last_tick = now
        self._last_flush = now
        if self._db is not None:
            self._session_id = self._db.create_session()

    def finalize(self) -> None:
        self.flush(ended=True)
