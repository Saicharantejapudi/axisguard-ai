"""Download and SHA-256 verify official MediaPipe task models into ./models."""

from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from axisguard.vision.model_manager import MODEL_SPECS, load_verified_model_bytes


def main() -> int:
    models_dir = ROOT / "models"
    for key, spec in MODEL_SPECS.items():
        data = load_verified_model_bytes(key, model_dir=models_dir, auto_download=True)
        print(f"Verified {spec.filename} ({len(data)} bytes, sha256={spec.sha256[:12]}...)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
