# Changelog

## v1.0.0 — 2026-12-03

Initial production release of **AxisGuard**, a local-first, privacy-hardened Windows desktop posture monitor.

### Highlights
- **Real-Time MediaPipe Detection:** On-device `FaceLandmarker` and `PoseLandmarker` tracking lateral head tilt, forward neck slouch/screen proximity, and left-right shoulder balance at ~15–20 FPS (`640×480`).
- **1-Click Baseline Calibration:** 3-second countdown capturing personal neutral head angle, nose-to-shoulder ratio, face scale, and shoulder balance, plus re-calibration drift hints.
- **Anti-False-Positive Alerts:** Configurable 2s–15s grace delay, alert cooldowns, soft non-blocking harmonic chime with volume slider, sanitized Windows toast notifications, click-through top-center floating warning pill, and optional screen-edge glow overlay.
- **Dark-Mode Dashboard & System Tray:** Responsive background worker thread, live overlay preview toggle (zero drawing when hidden), dynamic status tray icon (Green/Yellow/Red/Gray), close/minimize-to-tray lifecycle, and keyboard shortcuts.
- **Local Session Analytics:** Parameterized SQLite session/event tracking (`PRAGMA secure_delete = ON`) with live Good Posture %, alert counts, top posture issue, and one-click history wipe.
- **Defense-in-Depth Security:** Zero frame disk writes, camera hardware release on pause/exit, SHA-256 verified MediaPipe `model_asset_buffer` loading, private Windows user SID ACLs, bounded JSON config parsing with atomic writes, and non-elevated PyInstaller `.exe` packaging.
