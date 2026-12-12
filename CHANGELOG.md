# Changelog

## v0.1.1 — 2026-12-12

Spoken Telugu & English voice alerts, study break reminders, formula-safe CSV export, and single-instance protection.

### Highlights
- **Offline Spoken Voice Alerts (Telugu & English):** Added pre-synthesized, SHA-256-verified Telugu (`te`, default) and English (`en`) voice guidance (`Voice + Chime`, `Voice Only`, `Chime Only`) with a live **Test** button and tray language switch.
- **Study Break & Stretch Reminder:** Added configurable `15m–120m` break timer (`BreakReminder`) that speaks/notifies when a continuous study streak reaches the interval and auto-resets after 60s away from desk.
- **CSV Session Export & Single-Instance Mutex:** Added **Export CSV** in Session History with OWASP formula-injection escaping and a Windows per-user named mutex (`SingleInstanceGuard`) preventing duplicate launches from contending over the webcam.

## v1.0.1 — 2026-12-03

Anti-false-positive update reducing shoulder alerts during handwriting, resting an arm on the desk, and mouse usage.

### Improvements & Fixes
- **Smarter Shoulder Imbalance Detection:** Raised default shoulder imbalance threshold from 8% to 14%, added an independent **Shoulder Grace Delay** (default 9s vs 4s for head/neck), and added `ShoulderStabilityTracker` requiring continuous same-side asymmetry over a rolling window (`2.5s`) while dampening rapid writing/mouse micro-movements.
- **Writing / Note-Taking Mode:** Added a dedicated **Writing Mode** switch in the dashboard (`Ctrl+Shift+W`) and checkable toggle in the Windows System Tray menu, suppressing shoulder imbalance alerts and slightly easing downward-note slouch sensitivity while keeping lateral head tilt active.
- **Independent Controls & Clearer Alerts:** Added dedicated **Shoulder Grace Delay** (`3s–25s`) and **Auto-Dampen Writing/Mouse Motion** controls, updated status/pill text (`"Shoulder Imbalance (Sustained)"`, `"Writing Mode Active"`), and cleanly migrated `schema_version=1` default shoulder config to `v1.0.1`.

## v1.0.0 — 2026-12-03

Initial production release of **AxisGuard**, a local-first, privacy-hardened Windows desktop posture monitor.

### Highlights
- **Real-Time MediaPipe Detection:** On-device `FaceLandmarker` and `PoseLandmarker` tracking lateral head tilt, forward neck slouch/screen proximity, and left-right shoulder balance at ~15–20 FPS (`640×480`).
- **1-Click Baseline Calibration:** 3-second countdown capturing personal neutral head angle, nose-to-shoulder ratio, face scale, and shoulder balance, plus re-calibration drift hints.
- **Anti-False-Positive Alerts:** Configurable 2s–15s grace delay, alert cooldowns, soft non-blocking harmonic chime with volume slider, sanitized Windows toast notifications, click-through top-center floating warning pill, and optional screen-edge glow overlay.
- **Dark-Mode Dashboard & System Tray:** Responsive background worker thread, live overlay preview toggle (zero drawing when hidden), dynamic status tray icon (Green/Yellow/Red/Gray), close/minimize-to-tray lifecycle, and keyboard shortcuts.
- **Local Session Analytics:** Parameterized SQLite session/event tracking (`PRAGMA secure_delete = ON`) with live Good Posture %, alert counts, top posture issue, and one-click history wipe.
- **Defense-in-Depth Security:** Zero frame disk writes, camera hardware release on pause/exit, SHA-256 verified MediaPipe `model_asset_buffer` loading, private Windows user SID ACLs, bounded JSON config parsing with atomic writes, and non-elevated PyInstaller `.exe` packaging.
