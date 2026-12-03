# AxisGuard

**Local-first, privacy-preserving real-time posture monitor for Windows.**

AxisGuard uses your laptop webcam and on-device **MediaPipe** face and pose landmarkers to detect lateral head tilting, forward neck slouching, and uneven shoulders in real time—without ever recording video, saving frames to disk, or sending data over the network.

---

## Core Capabilities

- **On-Device Vision (Zero Cloud):** All inference runs locally via MediaPipe (`FaceLandmarker` & `PoseLandmarker`) in memory. No images or telemetry leave your machine.
- **1-Click Personal Baseline Calibration:** Adapts to your seating height, laptop screen angle, and distance with a 3-second calibration countdown.
- **Smart Anti-False-Positive Alerts:** Configurable grace period (default 4s) and cooldown logic prevent false alarms during brief movements (sipping water, reading notes).
- **Low-CPU Background & System Tray Mode:** Processes downscaled `640x480` frames at ~15–20 FPS and continues silently from the Windows System Tray with dynamic status colors.
- **Local Analytics & Hardened Storage:** Session scores, duration, and posture event counts are stored locally in a restricted-permission SQLite database and JSON configuration under `%LOCALAPPDATA%\AxisGuard`.

---

## Quick Setup (Windows, Python 3.13)

```powershell
# 1. Create and activate a virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install pinned dependencies
pip install -r requirements.txt

# 3. Launch AxisGuard
python -m axisguard
```

---

## Project Structure

```text
axisguard/
  core/       # Posture geometry metrics, smoothing, calibration, worker, analytics
  vision/     # Webcam capture wrapper, MediaPipe pipelines, SHA-256 verified model loader
  alerts/     # Grace-period state machine, audio chime, sanitized Windows toast alerts
  ui/         # Dark-mode CustomTkinter dashboard, warning pill, edge glow, system tray
  storage/    # Parameterized local SQLite database & atomic config persistence
  utils/      # Hardened Windows startup registration helpers
  security.py # Input validation, path containment, Windows ACL & integrity checks
tests/        # Unit and security regression tests
```
