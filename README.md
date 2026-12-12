# AxisGuard (v0.1.1)

**Local-first, privacy-preserving real-time posture monitor for Windows.**

AxisGuard uses your laptop webcam and on-device **MediaPipe** face and pose landmarkers to detect lateral head tilting, forward neck slouching, and uneven shoulders in real time—without ever recording video, saving frames to disk, or sending data over the network.

---

## Core Capabilities

- **On-Device Vision (Zero Cloud):** All inference runs locally via MediaPipe (`FaceLandmarker` & `PoseLandmarker`) in memory. No images or telemetry leave your machine.
- **1-Click Personal Baseline Calibration:** Adapts to your seating height, laptop screen angle, and distance with a 3-second calibration countdown.
- **Smart Anti-False-Positive Alerts:** Independent grace periods (4s for head/neck, 9s for shoulders), rolling shoulder stability hold checks, motion dampening for writing/mouse micro-movements, and cooldown logic prevent false alarms.
- **Writing / Note-Taking Mode:** One-click toggle (`Ctrl+Shift+W` or tray menu) that suppresses uneven shoulder alerts while writing or resting an arm on the desk, while keeping head tilt & forward slouch protection active.
- **Spoken Voice Alerts (Telugu & English, 100% Offline):** Announces exact posture corrections out loud in **Telugu (default)** or **English** (`Voice + Chime`, `Voice Only`, or `Chime Only`) from SHA-256-verified local WAV clips.
- **Smart Study Break & Stretch Timer:** Tracks continuous active study streaks (`15m–120m`, default `45m`), speaks a gentle stretch break reminder, and resets automatically if you step away for 60+ seconds.
- **Low-CPU Background & System Tray Mode:** Processes downscaled `640×480` frames at ~15–20 FPS and skips overlay rendering whenever the live preview or dashboard is hidden.
- **Hardened Local Persistence & CSV Export:** Session metrics, alert counts, and preferences are stored under `%LOCALAPPDATA%\AxisGuard` with private user ACLs, formula-safe CSV export, and single-instance mutex protection.

---

## Quick Setup (Windows, Python 3.13)

```powershell
# 1. Create and activate a virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install pinned dependencies
pip install -r requirements.txt

# 3. Verify & cache MediaPipe models (also auto-verified on first run)
python .\scripts\download_models.py

# 4. Launch AxisGuard
python -m axisguard
```

---

## Keyboard Shortcuts

When the AxisGuard dashboard window is focused:

| Shortcut | Action |
| :--- | :--- |
| `Ctrl + Shift + C` | Start 3-second **Calibrate Good Posture** countdown |
| `Ctrl + Shift + P` | Toggle **Pause 15 mins / Resume** monitoring |
| `Ctrl + Shift + W` | Toggle **Writing / Note-Taking Mode** ON/OFF |
| `Ctrl + Shift + V` | Toggle **Live Webcam Preview** ON/OFF |

---

## System Tray Controls & Status Colors

Closing (`×`) or minimizing the dashboard sends AxisGuard smoothly to the Windows System Tray while continuing background posture tracking.

### Tray Icon Colors
- **Green:** Good posture (within your calibrated thresholds).
- **Yellow / Amber:** Grace period active (brief movement detected; waiting for grace delay before alerting).
- **Red:** Posture alert active (sustained tilt, forward slouch, or uneven shoulders past grace delay).
- **Gray:** Monitoring paused (camera hardware released and LED off) or no face currently in frame.

### Right-Click Tray Menu
- **Open Dashboard** *(also triggered by double-clicking the tray icon)*
- **Calibrate Good Posture**
- **Writing / Note-Taking Mode** *(checkable toggle to suppress shoulder false positives while writing)*
- **Voice: Telugu / English** *(switch spoken voice alert language directly from the tray)*
- **Reset Study Break Timer**
- **Pause 15 mins** / **Pause 30 mins**
- **Resume Monitoring**
- **Quit** *(cleanly shuts down worker, releases webcam, saves settings, and exits)*

---

## Calibration Tips

1. **Frame Your Head & Upper Shoulders:** Position your laptop screen so your face and top of both shoulders sit comfortably in frame.
2. **Sit Naturally Upright:** Click **Calibrate Good Posture** (`Ctrl+Shift+C`) while looking directly at the center of your study window—don't hold an unnatural rigid pose.
3. **Re-Calibrate After Hardware Shifts:** If you raise/lower your chair or tilt your laptop lid significantly, run calibration again so your baseline adapts.
4. **Even Front Lighting:** Avoid strong backlighting behind your chair; soft front screen light gives the most stable landmark tracking.
5. **Use Writing Mode for Desk Notes:** Toggle **Writing / Note-Taking Mode** (`Ctrl+Shift+W` or via the System Tray menu) when writing on paper or leaning on one elbow—head tilt and forward slouch alerts stay active while shoulder alerts are suppressed.
6. **Save Battery During Long Sessions:** Toggle **Live Preview** OFF or minimize to the tray once calibrated to skip UI frame drawing while keeping full posture alerts active.

---

## Security & Privacy Architecture

AxisGuard is designed for strict local privacy and defense-in-depth:

- **Zero Frame Persistence & Hardware Release:** Camera frames live strictly in RAM (`640×480` in-memory buffers), are never written to disk, and the webcam handle is released immediately whenever monitoring is paused or exited.
- **SHA-256 Verified Models & Voice Assets:** Official MediaPipe `.task` models and offline Telugu/English `.wav` voice clips are verified against pinned SHA-256 digests (`hmac.compare_digest`) before loading into memory.
- **Single-Instance Guard & CSV Injection Defense:** Named Windows user mutex prevents webcam contention from duplicate launches; local CSV exports neutralize formula prefixes (`=`, `+`, `-`, `@`).
- **Windows Private Directory ACLs:** `%LOCALAPPDATA%\AxisGuard` is restricted to the current Windows user SID (`icacls` inheritance removed).
- **Injection-Resistant Persistence & Notifications:**
  - All SQLite queries are 100% parameterized with `PRAGMA secure_delete = ON` and symlink checks.
  - Configuration files use bounded JSON reads (`256 KB` cap, rejecting `NaN`/`Infinity` and symlinks), strict range clamping, and atomic `os.replace` writes.
  - Windows toast text passes strict allowlist sanitization before invoking `winotify`.
  - Optional HKCU startup registration strictly quotes executable paths, rejects temp-directory executables, and never requests admin elevation (`uac_admin=False`).

---

## Build & Run Standalone Windows `.exe`

You can package AxisGuard into a standalone Windows application (`dist\AxisGuard\AxisGuard.exe`) that requires no Python installation to run and launches directly from your Start Menu.

### 1. Install Build Dependencies
```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
```

### 2. Verify Models & Build with PyInstaller
Run the bundled build script (which SHA-256 verifies the MediaPipe `.task` models before bundling):
```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\build_exe.ps1
```
Or run the commands manually:
```powershell
python .\scripts\download_models.py
pyinstaller --noconfirm --clean .\axisguard.spec
```

### 3. Run & Pin to Windows Start Menu
1. Launch `dist\AxisGuard\AxisGuard.exe` (optionally pass `--minimized` to start directly in the system tray).
2. To add AxisGuard to your Windows Start Menu:
   - Right-click `dist\AxisGuard\AxisGuard.exe` -> **Create shortcut** (or **Pin to Start**).
   - Move the shortcut into `%APPDATA%\Microsoft\Windows\Start Menu\Programs\` so pressing the Windows key and typing **AxisGuard** launches it immediately.
3. Optional: enable **Launch on Windows Startup** inside the System Preferences card (writes a quoted `HKCU\...\Run` entry with `--minimized` without needing admin rights).

### Troubleshooting
- **Webcam Busy / Unavailable:** Close other apps actively using the camera (Zoom, Teams, OBS, Browser tabs) and switch devices using the **Webcam Device** dropdown.
- **Model Integrity Error:** Delete any partially downloaded file in `models\` or `%LOCALAPPDATA%\AxisGuard\models\` and run `python .\scripts\download_models.py` to fetch a clean verified copy.
- **Logs Location:** Diagnostic logs (username-redacted, rotating 2 MB cap) are saved in `%LOCALAPPDATA%\AxisGuard\logs\axisguard.log`.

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
scripts/      # Model verification downloader and PyInstaller build automation
tests/        # Unit, performance, edge-case, and security regression tests
```
