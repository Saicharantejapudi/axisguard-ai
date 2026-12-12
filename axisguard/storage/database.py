"""Hardened local SQLite persistence for AxisGuard posture sessions and events."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime, timezone
import io
from pathlib import Path
import sqlite3
import threading
from typing import Optional

from axisguard.config import get_app_data_dir
from axisguard.logger import get_logger
from axisguard.security import (
    SecurityError,
    atomic_write_text,
    clamp_finite_float,
    clamp_int,
    harden_windows_directory,
    resolve_safe_path,
)

_log = get_logger("storage.database")


@dataclass(frozen=True)
class SessionRecord:
    id: int
    started_at: str
    ended_at: Optional[str]
    active_seconds: float
    good_seconds: float
    warning_seconds: float
    alert_seconds: float
    alert_count: int
    top_issue: str

    @property
    def good_posture_pct(self) -> float:
        if self.active_seconds <= 0.0:
            return 100.0
        return max(0.0, min(100.0, (self.good_seconds / self.active_seconds) * 100.0))


@dataclass(frozen=True)
class AggregateStats:
    total_sessions: int
    total_active_seconds: float
    total_good_seconds: float
    total_alerts: int
    most_common_issue: str

    @property
    def overall_good_pct(self) -> float:
        if self.total_active_seconds <= 0.0:
            return 100.0
        return max(0.0, min(100.0, (self.total_good_seconds / self.total_active_seconds) * 100.0))


class PostureDatabase:
    """Thread-safe local SQLite storage with parameterized queries and secure_delete."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.path = db_path if db_path is not None else (get_app_data_dir() / "axisguard.db")
        if self.path.is_symlink():
            raise SecurityError(f"Refusing symlink SQLite database: {self.path}")
        harden_windows_directory(self.path.parent)
        self._lock = threading.Lock()
        self._conn = self._open_connection()
        self._init_schema()

    def _open_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), check_same_thread=False, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA secure_delete = ON;")
        conn.execute("PRAGMA busy_timeout = 5000;")
        return conn

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    started_at TEXT NOT NULL,
                    ended_at TEXT,
                    active_seconds REAL NOT NULL DEFAULT 0.0,
                    good_seconds REAL NOT NULL DEFAULT 0.0,
                    warning_seconds REAL NOT NULL DEFAULT 0.0,
                    alert_seconds REAL NOT NULL DEFAULT 0.0,
                    alert_count INTEGER NOT NULL DEFAULT 0,
                    top_issue TEXT NOT NULL DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS posture_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                    timestamp TEXT NOT NULL,
                    issue_type TEXT NOT NULL,
                    severity REAL NOT NULL DEFAULT 0.0,
                    roll_deg REAL NOT NULL DEFAULT 0.0,
                    slouch_score REAL NOT NULL DEFAULT 0.0,
                    shoulder_delta REAL NOT NULL DEFAULT 0.0
                );

                CREATE INDEX IF NOT EXISTS idx_events_session_id ON posture_events(session_id);
                """
            )
            self._conn.commit()

    @staticmethod
    def _utc_now_iso() -> str:
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    def create_session(self, started_at: Optional[str] = None) -> int:
        ts = started_at[:40] if isinstance(started_at, str) and started_at else self._utc_now_iso()
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO sessions (started_at) VALUES (?)",
                (ts,),
            )
            self._conn.commit()
            assert cur.lastrowid is not None
            return int(cur.lastrowid)

    def update_session(
        self,
        session_id: int,
        *,
        active_seconds: float,
        good_seconds: float,
        warning_seconds: float,
        alert_seconds: float,
        alert_count: int,
        top_issue: str,
        ended: bool = False,
    ) -> None:
        safe_active = clamp_finite_float(active_seconds, 0.0, 0.0, 86400.0 * 30)
        safe_good = clamp_finite_float(good_seconds, 0.0, 0.0, safe_active)
        safe_warn = clamp_finite_float(warning_seconds, 0.0, 0.0, safe_active)
        safe_alert = clamp_finite_float(alert_seconds, 0.0, 0.0, safe_active)
        safe_count = clamp_int(alert_count, 0, 0, 1_000_000)
        safe_issue = (top_issue or "")[:80]
        ended_at = self._utc_now_iso() if ended else None

        with self._lock:
            self._conn.execute(
                """
                UPDATE sessions
                SET active_seconds = ?,
                    good_seconds = ?,
                    warning_seconds = ?,
                    alert_seconds = ?,
                    alert_count = ?,
                    top_issue = ?,
                    ended_at = COALESCE(?, ended_at)
                WHERE id = ?
                """,
                (
                    safe_active,
                    safe_good,
                    safe_warn,
                    safe_alert,
                    safe_count,
                    safe_issue,
                    ended_at,
                    int(session_id),
                ),
            )
            self._conn.commit()

    def record_event(
        self,
        session_id: int,
        *,
        issue_type: str,
        severity: float = 1.0,
        roll_deg: float = 0.0,
        slouch_score: float = 0.0,
        shoulder_delta: float = 0.0,
        timestamp: Optional[str] = None,
    ) -> int:
        ts = timestamp[:40] if isinstance(timestamp, str) and timestamp else self._utc_now_iso()
        safe_issue = (issue_type or "Check Posture")[:80]
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO posture_events (
                    session_id, timestamp, issue_type, severity, roll_deg, slouch_score, shoulder_delta
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(session_id),
                    ts,
                    safe_issue,
                    clamp_finite_float(severity, 1.0, 0.0, 100.0),
                    clamp_finite_float(roll_deg, 0.0, -90.0, 90.0),
                    clamp_finite_float(slouch_score, 0.0, 0.0, 10.0),
                    clamp_finite_float(shoulder_delta, 0.0, 0.0, 5.0),
                ),
            )
            self._conn.commit()
            assert cur.lastrowid is not None
            return int(cur.lastrowid)

    def get_recent_sessions(self, limit: int = 10) -> list[SessionRecord]:
        safe_limit = clamp_int(limit, 10, 1, 100)
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, started_at, ended_at, active_seconds, good_seconds,
                       warning_seconds, alert_seconds, alert_count, top_issue
                FROM sessions
                ORDER BY id DESC
                LIMIT ?
                """,
                (safe_limit,),
            ).fetchall()

        return [
            SessionRecord(
                id=int(r["id"]),
                started_at=str(r["started_at"]),
                ended_at=str(r["ended_at"]) if r["ended_at"] else None,
                active_seconds=float(r["active_seconds"]),
                good_seconds=float(r["good_seconds"]),
                warning_seconds=float(r["warning_seconds"]),
                alert_seconds=float(r["alert_seconds"]),
                alert_count=int(r["alert_count"]),
                top_issue=str(r["top_issue"]),
            )
            for r in rows
        ]

    def get_aggregate_stats(self) -> AggregateStats:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT COUNT(*) AS cnt,
                       COALESCE(SUM(active_seconds), 0.0) AS act,
                       COALESCE(SUM(good_seconds), 0.0) AS good,
                       COALESCE(SUM(alert_count), 0) AS alerts
                FROM sessions
                """
            ).fetchone()
            top_row = self._conn.execute(
                """
                SELECT issue_type, COUNT(*) AS freq
                FROM posture_events
                GROUP BY issue_type
                ORDER BY freq DESC
                LIMIT 1
                """
            ).fetchone()

        return AggregateStats(
            total_sessions=int(row["cnt"]) if row else 0,
            total_active_seconds=float(row["act"]) if row else 0.0,
            total_good_seconds=float(row["good"]) if row else 0.0,
            total_alerts=int(row["alerts"]) if row else 0,
            most_common_issue=str(top_row["issue_type"]) if top_row else "None",
        )

    def clear_all_history(self) -> None:
        """Securely wipe all recorded posture sessions and events."""
        with self._lock:
            self._conn.execute("DELETE FROM posture_events")
            self._conn.execute("DELETE FROM sessions")
            self._conn.commit()
            try:
                self._conn.execute("VACUUM")
            except sqlite3.OperationalError:
                pass
        _log.info("Cleared local posture history database")

    @staticmethod
    def sanitize_csv_cell(value: object) -> str:
        """Neutralize CSV formula injection (leading =, +, -, @, tab, CR)."""
        text = "" if value is None else str(value)
        if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
            return "'" + text
        return text

    def export_sessions_csv(self, export_dir: Path | None = None, limit: int = 100) -> Path:
        """Export recent posture sessions to a formula-safe local CSV file."""
        target_dir = export_dir if export_dir is not None else (get_app_data_dir() / "exports")
        harden_windows_directory(target_dir)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        out_path = resolve_safe_path(target_dir, f"axisguard_sessions_{stamp}.csv")

        sessions = self.get_recent_sessions(limit=limit)
        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\n")
        writer.writerow(
            [
                "session_id",
                "started_at",
                "ended_at",
                "active_seconds",
                "good_seconds",
                "warning_seconds",
                "alert_seconds",
                "good_posture_pct",
                "alert_count",
                "top_issue",
            ]
        )
        for rec in sessions:
            writer.writerow(
                [
                    rec.id,
                    self.sanitize_csv_cell(rec.started_at),
                    self.sanitize_csv_cell(rec.ended_at or ""),
                    f"{rec.active_seconds:.1f}",
                    f"{rec.good_seconds:.1f}",
                    f"{rec.warning_seconds:.1f}",
                    f"{rec.alert_seconds:.1f}",
                    f"{rec.good_posture_pct:.1f}",
                    rec.alert_count,
                    self.sanitize_csv_cell(rec.top_issue or "None"),
                ]
            )
        atomic_write_text(out_path, buf.getvalue())
        _log.info("Exported %d study sessions to CSV", len(sessions))
        return out_path

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except Exception:
                pass
