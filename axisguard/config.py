"""Default settings, schema-validated threshold configuration, and secure persistence."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
from typing import Any

from axisguard.security import (
    SecurityError,
    atomic_write_text,
    clamp_finite_float,
    clamp_int,
    harden_windows_directory,
    read_bounded_json,
)

CONFIG_SCHEMA_VERSION = 3
VALID_AUDIO_MODES = ("voice_and_chime", "voice_only", "chime_only")
VALID_VOICE_LANGUAGES = ("te", "en")


def get_resource_root() -> Path:
    """Return the root directory for bundled assets and models (source or PyInstaller)."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    return Path(__file__).resolve().parent.parent


def get_app_data_dir() -> Path:
    """Return the private local application data directory for AxisGuard."""
    override = os.environ.get("AXISGUARD_DATA_DIR")
    if override:
        base = Path(override).expanduser()
    elif os.name == "nt":
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            base = Path(local_app_data) / "AxisGuard"
        else:
            base = Path.home() / "AppData" / "Local" / "AxisGuard"
    else:
        base = Path.home() / ".local" / "share" / "axisguard"

    harden_windows_directory(base)
    return base


@dataclass
class ThresholdConfig:
    """Posture geometry thresholds and anti-false-positive timings."""

    head_tilt_deg: float = 12.0
    slouch_sensitivity: float = 0.15
    shoulder_imbalance_threshold: float = 0.14
    grace_period_sec: float = 4.0
    shoulder_grace_period_sec: float = 9.0
    shoulder_hold_window_sec: float = 2.5
    shoulder_motion_dampening: bool = True
    writing_mode: bool = False
    writing_mode_slouch_relax: float = 0.06
    alert_cooldown_sec: float = 12.0

    @classmethod
    def from_dict(cls, data: dict[str, Any], schema_version: int = CONFIG_SCHEMA_VERSION) -> ThresholdConfig:
        defaults = cls()
        raw_shoulder = data.get("shoulder_imbalance_threshold")
        # Upgrade untouched v1.0.0 default (0.08) to v1.0.1 default (0.14) cleanly
        if schema_version < 2 and raw_shoulder == 0.08:
            raw_shoulder = defaults.shoulder_imbalance_threshold

        return cls(
            head_tilt_deg=clamp_finite_float(data.get("head_tilt_deg"), defaults.head_tilt_deg, 8.0, 25.0),
            slouch_sensitivity=clamp_finite_float(
                data.get("slouch_sensitivity"), defaults.slouch_sensitivity, 0.06, 0.35
            ),
            shoulder_imbalance_threshold=clamp_finite_float(
                raw_shoulder, defaults.shoulder_imbalance_threshold, 0.05, 0.30
            ),
            grace_period_sec=clamp_finite_float(
                data.get("grace_period_sec"), defaults.grace_period_sec, 2.0, 15.0
            ),
            shoulder_grace_period_sec=clamp_finite_float(
                data.get("shoulder_grace_period_sec"), defaults.shoulder_grace_period_sec, 3.0, 25.0
            ),
            shoulder_hold_window_sec=clamp_finite_float(
                data.get("shoulder_hold_window_sec"), defaults.shoulder_hold_window_sec, 1.0, 6.0
            ),
            shoulder_motion_dampening=data.get("shoulder_motion_dampening")
            if isinstance(data.get("shoulder_motion_dampening"), bool)
            else defaults.shoulder_motion_dampening,
            writing_mode=data.get("writing_mode")
            if isinstance(data.get("writing_mode"), bool)
            else defaults.writing_mode,
            writing_mode_slouch_relax=clamp_finite_float(
                data.get("writing_mode_slouch_relax"), defaults.writing_mode_slouch_relax, 0.0, 0.15
            ),
            alert_cooldown_sec=clamp_finite_float(
                data.get("alert_cooldown_sec"), defaults.alert_cooldown_sec, 3.0, 60.0
            ),
        )


@dataclass
class AlertConfig:
    """Toggleable alert delivery preferences."""

    audio_enabled: bool = True
    audio_volume: float = 0.6
    audio_mode: str = "voice_and_chime"
    voice_language: str = "te"
    break_reminder_enabled: bool = True
    break_interval_min: int = 45
    toast_enabled: bool = True
    pill_enabled: bool = True
    edge_glow_enabled: bool = False

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AlertConfig:
        defaults = cls()
        raw_mode = data.get("audio_mode")
        safe_mode = raw_mode if isinstance(raw_mode, str) and raw_mode in VALID_AUDIO_MODES else defaults.audio_mode
        raw_lang = data.get("voice_language")
        safe_lang = (
            raw_lang
            if isinstance(raw_lang, str) and raw_lang in VALID_VOICE_LANGUAGES
            else defaults.voice_language
        )
        return cls(
            audio_enabled=bool(data.get("audio_enabled", defaults.audio_enabled))
            if isinstance(data.get("audio_enabled"), bool)
            else defaults.audio_enabled,
            audio_volume=clamp_finite_float(data.get("audio_volume"), defaults.audio_volume, 0.0, 1.0),
            audio_mode=safe_mode,
            voice_language=safe_lang,
            break_reminder_enabled=data.get("break_reminder_enabled")
            if isinstance(data.get("break_reminder_enabled"), bool)
            else defaults.break_reminder_enabled,
            break_interval_min=clamp_int(
                data.get("break_interval_min"), defaults.break_interval_min, 15, 120
            ),
            toast_enabled=bool(data.get("toast_enabled", defaults.toast_enabled))
            if isinstance(data.get("toast_enabled"), bool)
            else defaults.toast_enabled,
            pill_enabled=bool(data.get("pill_enabled", defaults.pill_enabled))
            if isinstance(data.get("pill_enabled"), bool)
            else defaults.pill_enabled,
            edge_glow_enabled=bool(data.get("edge_glow_enabled", defaults.edge_glow_enabled))
            if isinstance(data.get("edge_glow_enabled"), bool)
            else defaults.edge_glow_enabled,
        )


@dataclass
class CameraConfig:
    """Webcam capture and CPU-efficiency configuration."""

    device_index: int = 0
    frame_width: int = 640
    frame_height: int = 480
    target_fps: int = 18
    preview_enabled: bool = True
    mirror_preview: bool = True

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CameraConfig:
        defaults = cls()
        return cls(
            device_index=clamp_int(data.get("device_index"), defaults.device_index, 0, 16),
            frame_width=640,
            frame_height=480,
            target_fps=clamp_int(data.get("target_fps"), defaults.target_fps, 5, 30),
            preview_enabled=data.get("preview_enabled")
            if isinstance(data.get("preview_enabled"), bool)
            else defaults.preview_enabled,
            mirror_preview=data.get("mirror_preview")
            if isinstance(data.get("mirror_preview"), bool)
            else defaults.mirror_preview,
        )


@dataclass
class BaselineConfig:
    """User-calibrated personal neutral posture baseline."""

    calibrated: bool = False
    head_roll_deg: float = 0.0
    nose_shoulder_ratio: float = 0.38
    face_scale: float = 0.22
    shoulder_tilt_ratio: float = 0.0
    calibrated_at: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BaselineConfig:
        defaults = cls()
        cal_at = data.get("calibrated_at")
        safe_cal_at = cal_at[:40] if isinstance(cal_at, str) else ""
        return cls(
            calibrated=data.get("calibrated") if isinstance(data.get("calibrated"), bool) else defaults.calibrated,
            head_roll_deg=clamp_finite_float(data.get("head_roll_deg"), defaults.head_roll_deg, -35.0, 35.0),
            nose_shoulder_ratio=clamp_finite_float(
                data.get("nose_shoulder_ratio"), defaults.nose_shoulder_ratio, 0.05, 1.50
            ),
            face_scale=clamp_finite_float(data.get("face_scale"), defaults.face_scale, 0.03, 0.90),
            shoulder_tilt_ratio=clamp_finite_float(
                data.get("shoulder_tilt_ratio"), defaults.shoulder_tilt_ratio, -0.40, 0.40
            ),
            calibrated_at=safe_cal_at,
        )


@dataclass
class AppConfig:
    """Root AxisGuard configuration container."""

    schema_version: int = CONFIG_SCHEMA_VERSION
    thresholds: ThresholdConfig = field(default_factory=ThresholdConfig)
    alerts: AlertConfig = field(default_factory=AlertConfig)
    camera: CameraConfig = field(default_factory=CameraConfig)
    baseline: BaselineConfig = field(default_factory=BaselineConfig)
    launch_on_startup: bool = False
    minimize_to_tray: bool = True
    smoothing_window: int = 5
    local_only_privacy: bool = True

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AppConfig:
        defaults = cls()
        raw_schema = data.get("schema_version")
        schema_ver = raw_schema if isinstance(raw_schema, int) and not isinstance(raw_schema, bool) else 1
        t_raw = data.get("thresholds") if isinstance(data.get("thresholds"), dict) else {}
        a_raw = data.get("alerts") if isinstance(data.get("alerts"), dict) else {}
        c_raw = data.get("camera") if isinstance(data.get("camera"), dict) else {}
        b_raw = data.get("baseline") if isinstance(data.get("baseline"), dict) else {}
        return cls(
            schema_version=CONFIG_SCHEMA_VERSION,
            thresholds=ThresholdConfig.from_dict(t_raw, schema_version=schema_ver),
            alerts=AlertConfig.from_dict(a_raw),
            camera=CameraConfig.from_dict(c_raw),
            baseline=BaselineConfig.from_dict(b_raw),
            launch_on_startup=data.get("launch_on_startup")
            if isinstance(data.get("launch_on_startup"), bool)
            else defaults.launch_on_startup,
            minimize_to_tray=data.get("minimize_to_tray")
            if isinstance(data.get("minimize_to_tray"), bool)
            else defaults.minimize_to_tray,
            smoothing_window=clamp_int(data.get("smoothing_window"), defaults.smoothing_window, 1, 15),
            local_only_privacy=True,
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ConfigManager:
    """Loads, validates, and atomically saves AxisGuard configuration on local disk."""

    def __init__(self, config_path: Path | None = None) -> None:
        self.path = config_path if config_path is not None else get_app_data_dir() / "settings.json"
        self.config = AppConfig()

    def load(self) -> AppConfig:
        """Load configuration from disk, returning sanitized defaults if missing or invalid."""
        if not self.path.exists():
            self.config = AppConfig()
            return self.config

        try:
            raw = read_bounded_json(self.path)
            self.config = AppConfig.from_dict(raw)
        except (OSError, ValueError, SecurityError):
            self.config = AppConfig()
        return self.config

    def save(self, config: AppConfig | None = None) -> Path:
        """Validate and atomically write configuration to ``self.path``."""
        if config is not None:
            self.config = AppConfig.from_dict(config.to_dict())
        else:
            self.config = AppConfig.from_dict(self.config.to_dict())

        payload = json.dumps(self.config.to_dict(), indent=2, sort_keys=False)
        atomic_write_text(self.path, payload)
        return self.path

    def reset_defaults(self, preserve_baseline: bool = True) -> AppConfig:
        """Reset thresholds and preferences to safe defaults."""
        existing_baseline = self.config.baseline if preserve_baseline else BaselineConfig()
        self.config = AppConfig(baseline=existing_baseline)
        self.save()
        return self.config

    def update_baseline(
        self,
        head_roll_deg: float,
        nose_shoulder_ratio: float,
        face_scale: float,
        shoulder_tilt_ratio: float,
    ) -> BaselineConfig:
        """Validate, store, and persist a newly calibrated posture baseline."""
        now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
        baseline = BaselineConfig.from_dict(
            {
                "calibrated": True,
                "head_roll_deg": head_roll_deg,
                "nose_shoulder_ratio": nose_shoulder_ratio,
                "face_scale": face_scale,
                "shoulder_tilt_ratio": shoulder_tilt_ratio,
                "calibrated_at": now_iso,
            }
        )
        self.config.baseline = baseline
        self.save()
        return baseline
