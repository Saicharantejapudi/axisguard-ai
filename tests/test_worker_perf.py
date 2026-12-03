"""Performance regression tests verifying preview drawing is skipped when hidden."""

from __future__ import annotations

from pathlib import Path
import time
import numpy as np

from axisguard.config import ConfigManager
import axisguard.core.worker as worker_mod
from axisguard.core.worker import PostureWorker
from tests.test_metrics import make_landmarks


class _StubCam:
    def __init__(self) -> None:
        self._open = False
        self.mirrors: list[bool] = []

    @property
    def is_open(self) -> bool:
        return self._open

    def set_device_index(self, idx: int) -> None:
        pass

    def set_target_fps(self, fps: int) -> None:
        pass

    def open_or_raise(self) -> None:
        self._open = True

    def read_processed_frame(self, mirror: bool = True, stop_event=None):
        self.mirrors.append(mirror)
        time.sleep(0.01)
        return np.zeros((480, 640, 3), dtype=np.uint8)

    def release(self) -> None:
        self._open = False


class _StubLM:
    is_initialized = True

    def initialize(self) -> None:
        pass

    def detect(self, frame, mirrored: bool = True):
        return make_landmarks(mirrored=mirrored)

    def close(self) -> None:
        pass


def test_preview_overlay_and_flip_skipped_when_hidden(tmp_path: Path, monkeypatch) -> None:
    draw_calls = 0

    def spy_draw(*args, **kwargs):
        nonlocal draw_calls
        draw_calls += 1
        return args[0]

    monkeypatch.setattr(worker_mod, "draw_posture_overlay", spy_draw)

    cm = ConfigManager(tmp_path / "settings.json")
    cfg = cm.load()
    cfg.camera.preview_enabled = False
    cm.save(cfg)

    cam = _StubCam()
    w = PostureWorker(cm, camera=cam, landmarker=_StubLM())
    w.set_render_preview(False)
    w.start()
    try:
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            _, skipped_now = w.preview_stats
            if skipped_now >= 3:
                break
            time.sleep(0.02)
        snap = w.get_snapshot()
    finally:
        w.stop()

    rendered, skipped = w.preview_stats
    assert draw_calls == 0
    assert rendered == 0
    assert skipped >= 3
    assert snap.preview_image is None
    assert all(m is False for m in cam.mirrors)
