"""Integrity-verified MediaPipe task model loader and downloader."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import ssl
import urllib.request

from axisguard.config import get_app_data_dir, get_resource_root
from axisguard.logger import get_logger
from axisguard.security import (
    SecurityError,
    resolve_safe_path,
    validate_https_url,
    verify_sha256_bytes,
)

_log = get_logger("vision.models")

MAX_MODEL_BYTES = 25 * 1024 * 1024  # 25 MB hard cap against unexpected payload sizes


class ModelIntegrityError(SecurityError):
    """Raised when a MediaPipe model file fails SHA-256 verification."""


@dataclass(frozen=True)
class ModelSpec:
    filename: str
    url: str
    sha256: str


MODEL_SPECS: dict[str, ModelSpec] = {
    "face": ModelSpec(
        filename="face_landmarker.task",
        url="https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task",
        sha256="64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff",
    ),
    "pose": ModelSpec(
        filename="pose_landmarker_lite.task",
        url="https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/latest/pose_landmarker_lite.task",
        sha256="59929e1d1ee95287735ddd833b19cf4ac46d29bc7afddbbf6753c459690d574a",
    ),
}


def _get_ssl_context() -> ssl.SSLContext:
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _download_verified_model(spec: ModelSpec, dest_dir: Path) -> bytes:
    """Download a MediaPipe model over TLS and verify its SHA-256 before saving."""
    url = validate_https_url(spec.url)
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = resolve_safe_path(dest_dir, spec.filename)

    _log.info("Downloading verified MediaPipe model: %s", spec.filename)
    req = urllib.request.Request(url, headers={"User-Agent": "AxisGuard/1.0"})
    ctx = _get_ssl_context()
    chunks: list[bytes] = []
    total = 0

    with urllib.request.urlopen(req, context=ctx, timeout=45) as resp:
        while True:
            chunk = resp.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_MODEL_BYTES:
                raise ModelIntegrityError(f"Model {spec.filename} exceeded maximum allowed size")
            chunks.append(chunk)

    data = b"".join(chunks)
    if not verify_sha256_bytes(data, spec.sha256):
        raise ModelIntegrityError(
            f"Downloaded model {spec.filename} failed SHA-256 verification; refusing to load."
        )

    # Write atomically into target directory using binary temp file
    import os
    import tempfile

    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_model_", suffix=".task", dir=str(dest_dir))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, target)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise

    _log.info("Verified and cached model %s (%d bytes)", spec.filename, len(data))
    return data


def load_verified_model_bytes(
    model_key: str,
    model_dir: Path | None = None,
    auto_download: bool = True,
) -> bytes:
    """Load and SHA-256 verify a MediaPipe ``.task`` model into memory.

    Loading bytes into ``model_asset_buffer`` avoids TOCTOU tampering on disk and
    prevents Windows Unicode/space path issues in MediaPipe's native loader.
    """
    if model_key not in MODEL_SPECS:
        raise KeyError(f"Unknown MediaPipe model key: {model_key!r}")

    spec = MODEL_SPECS[model_key]
    search_dirs: list[Path] = []
    if model_dir is not None:
        search_dirs.append(model_dir)
    else:
        search_dirs.append(get_resource_root() / "models")
        search_dirs.append(get_app_data_dir() / "models")

    for candidate_dir in search_dirs:
        if not candidate_dir.exists():
            continue
        candidate = resolve_safe_path(candidate_dir, spec.filename)
        if candidate.is_symlink():
            raise ModelIntegrityError(f"Refusing symlink model file: {candidate}")
        if candidate.is_file():
            size = candidate.stat().st_size
            if size <= 0 or size > MAX_MODEL_BYTES:
                raise ModelIntegrityError(f"Unexpected model file size for {spec.filename}: {size}")
            data = candidate.read_bytes()
            if not verify_sha256_bytes(data, spec.sha256):
                raise ModelIntegrityError(
                    f"Integrity check failed for {spec.filename}: SHA-256 mismatch. "
                    "Delete the corrupted file to re-download."
                )
            return data

    if not auto_download:
        raise FileNotFoundError(f"Verified model {spec.filename} not found locally")

    download_dir = model_dir if model_dir is not None else (get_app_data_dir() / "models")
    return _download_verified_model(spec, download_dir)
