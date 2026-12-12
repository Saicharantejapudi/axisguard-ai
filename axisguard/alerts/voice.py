"""Integrity-verified offline Telugu and English voice alert loader."""

from __future__ import annotations

from pathlib import Path

from axisguard.config import get_resource_root
from axisguard.security import SecurityError, resolve_safe_path, verify_sha256_bytes

MAX_VOICE_CLIP_BYTES = 2 * 1024 * 1024


class VoiceIntegrityError(SecurityError):
    """Raised when a bundled voice clip fails SHA-256 verification."""


PINNED_VOICE_SHA256: dict[str, dict[str, str]] = {
    "te": {
        "head_left": "2abbda122356c3066dcb0a4fe8305e5223cacac7aa10f986a00c378a714baf8c",
        "head_right": "6ecb9350b28ce8b3661c9c98a7294e9285305cb8e471b4bf2598a0630abbcc7b",
        "leaning_forward": "859e5d8c95a888b75d051f6a951674b0c7a5dc980eb0eb4fb60e60c00b0457c6",
        "straighten_neck": "7272189ebd00920b227644871095c784a2a3fe77360937cedf6344c107377a38",
        "shoulder_imbalance": "4c9b510c875fb91131f497b7993f3697334a9509120f3e9ffe93556c387f208c",
        "break_reminder": "a2906331e74af53dd7db5d805d53ef9a947392a6c087b1fb1f4910f6e4774b00",
        "test_voice": "ef751e878b8d4bd069c5ad081ada2e1bcbad1d8fea9c2c4e47995c309f264b11",
    },
    "en": {
        "head_left": "63b58e6bd8ec6a22e9c5fedf9be3b6517600f29c4f0e42874f6faf42391875c9",
        "head_right": "9b21583f3aa4d5ddcc30cd926963b39047fd699782435abc68d2f01f08a2e45f",
        "leaning_forward": "40b6003fff084bb425a50a98533e1e951622fba27e3987401eb0bfb15f587675",
        "straighten_neck": "834d45010f917ea777f363dccf466dbc271a46d885d8b8bb2c316035eca32175",
        "shoulder_imbalance": "651e01d7c207c7e4735295f9576bbaceb166606bf3c97548bd27f71cd75a9433",
        "break_reminder": "c0166870ab8bfc0cf121117afd852a1bcbdb365167f0a9caace427bdec4445ab",
        "test_voice": "ce5b9d9a73e7b8a5d633cb8ece2a6258e6768dbabbc11c375105bc29274bffa3",
    },
}

ISSUE_TO_CLIP_ID: dict[str, str] = {
    "Head Tilted Left": "head_left",
    "Head Tilted Right": "head_right",
    "Leaning Forward": "leaning_forward",
    "Straighten Neck": "straighten_neck",
    "Shoulder Imbalance (Sustained)": "shoulder_imbalance",
    "Uneven Shoulders": "shoulder_imbalance",
    "Study Break Reminder": "break_reminder",
    "Test Voice": "test_voice",
}


def resolve_clip_id(issue: str) -> str:
    """Map an alert issue string to a verified voice clip identifier."""
    if issue in ISSUE_TO_CLIP_ID:
        return ISSUE_TO_CLIP_ID[issue]
    lower = (issue or "").lower()
    if "left" in lower:
        return "head_left"
    if "right" in lower:
        return "head_right"
    if "forward" in lower:
        return "leaning_forward"
    if "shoulder" in lower:
        return "shoulder_imbalance"
    if "break" in lower:
        return "break_reminder"
    return "straighten_neck"


def load_verified_voice_wav(
    clip_id: str,
    language: str = "te",
    voice_dir: Path | None = None,
) -> bytes:
    """Load and SHA-256 verify a local voice alert WAV clip from disk."""
    lang = language if language in PINNED_VOICE_SHA256 else "te"
    expected_map = PINNED_VOICE_SHA256[lang]
    if clip_id not in expected_map:
        raise KeyError(f"Unknown voice clip id: {clip_id!r}")

    base = voice_dir if voice_dir is not None else (get_resource_root() / "assets" / "voice")
    target = resolve_safe_path(base, f"{lang}/{clip_id}.wav")
    if target.is_symlink():
        raise VoiceIntegrityError(f"Refusing symlink voice clip: {target}")
    if not target.is_file():
        raise FileNotFoundError(f"Missing voice asset: {target}")

    size = target.stat().st_size
    if size <= 0 or size > MAX_VOICE_CLIP_BYTES:
        raise VoiceIntegrityError(f"Unexpected voice clip size ({size} bytes): {target}")

    data = target.read_bytes()
    if not verify_sha256_bytes(data, expected_map[clip_id]):
        raise VoiceIntegrityError(f"Voice clip failed SHA-256 verification: {lang}/{clip_id}.wav")
    return data
