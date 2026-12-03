"""Non-blocking soft chime audio player with safe volume control."""

from __future__ import annotations

import io
import math
from pathlib import Path
import struct
import threading
import wave

from axisguard.logger import get_logger
from axisguard.security import SecurityError, clamp_finite_float, resolve_safe_path

_log = get_logger("alerts.audio")

_MAX_WAV_BYTES = 1024 * 1024


def synthesize_chime_wav(sample_rate: int = 44100) -> bytes:
    """Synthesize a gentle two-note harmonic posture chime in memory (no disk I/O)."""
    notes = [
        (523.25, 0.14),  # C5
        (783.99, 0.24),  # G5
    ]
    pcm_samples: list[int] = []
    for freq_hz, duration_sec in notes:
        total_frames = int(sample_rate * duration_sec)
        attack = max(1, int(0.015 * sample_rate))
        for i in range(total_frames):
            t = i / float(sample_rate)
            env = min(1.0, i / float(attack)) * math.exp(-5.5 * (t / duration_sec))
            tone = 0.72 * math.sin(2.0 * math.pi * freq_hz * t) + 0.28 * math.sin(
                2.0 * math.pi * (freq_hz * 2.0) * t
            )
            sample = int(max(-1.0, min(1.0, tone * env * 0.45)) * 32767)
            pcm_samples.append(sample)

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(struct.pack(f"<{len(pcm_samples)}h", *pcm_samples))
    return buf.getvalue()


class AudioAlertPlayer:
    """Thread-safe, non-blocking chime player powered by ``pygame.mixer``."""

    def __init__(
        self,
        volume: float = 0.6,
        enabled: bool = True,
        assets_dir: Path | None = None,
        sound_filename: str | None = None,
    ) -> None:
        self._volume = clamp_finite_float(volume, 0.6, 0.0, 1.0)
        self._enabled = bool(enabled)
        self._assets_dir = assets_dir
        self._sound_filename = sound_filename
        self._lock = threading.Lock()
        self._initialized = False
        self._unavailable = False
        self._sound = None

    @property
    def volume(self) -> float:
        return self._volume

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_volume(self, volume: float) -> None:
        self._volume = clamp_finite_float(volume, self._volume, 0.0, 1.0)
        with self._lock:
            if self._sound is not None:
                try:
                    self._sound.set_volume(self._volume)
                except Exception:
                    pass

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)

    def _load_wav_bytes(self) -> bytes:
        if self._assets_dir is not None and self._sound_filename:
            try:
                safe_path = resolve_safe_path(self._assets_dir, self._sound_filename)
                if safe_path.suffix.lower() == ".wav" and safe_path.is_file():
                    if safe_path.stat().st_size <= _MAX_WAV_BYTES:
                        return safe_path.read_bytes()
            except (SecurityError, OSError) as exc:
                _log.warning("Rejected custom sound asset (%s); using built-in chime", exc)
        return synthesize_chime_wav()

    def _ensure_mixer(self) -> bool:
        if self._initialized:
            return self._sound is not None
        if self._unavailable:
            return False

        try:
            import os

            os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
            import pygame

            if not pygame.mixer.get_init():
                pygame.mixer.init(frequency=44100, size=-16, channels=1, buffer=512)
            wav_bytes = self._load_wav_bytes()
            sound = pygame.mixer.Sound(file=io.BytesIO(wav_bytes))
            sound.set_volume(self._volume)
            self._sound = sound
            self._initialized = True
            return True
        except Exception as exc:
            self._unavailable = True
            _log.warning("Audio mixer unavailable (%s); audio alerts muted", exc)
            return False

    def play_chime(self) -> bool:
        """Play the posture alert chime asynchronously; returns True if playback started."""
        if not self._enabled or self._volume <= 0.0:
            return False

        with self._lock:
            if not self._ensure_mixer() or self._sound is None:
                return False
            try:
                self._sound.set_volume(self._volume)
                self._sound.play()
                return True
            except Exception as exc:
                _log.warning("Failed to play chime: %s", exc)
                return False

    def close(self) -> None:
        """Release mixer resources cleanly."""
        with self._lock:
            self._sound = None
            if self._initialized:
                try:
                    import pygame

                    if pygame.mixer.get_init():
                        pygame.mixer.quit()
                except Exception:
                    pass
                self._initialized = False
