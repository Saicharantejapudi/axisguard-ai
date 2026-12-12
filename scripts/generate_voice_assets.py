"""Build-time generator for offline SHA-256-verified Telugu and English voice alert clips.

Run with a Python environment that has ``gTTS`` and ``av`` installed (only needed when
regenerating static voice assets; runtime AxisGuard is 100% offline with zero network calls).
"""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
import wave

import av
from gtts import gTTS

ROOT = Path(__file__).resolve().parent.parent
VOICE_DIR = ROOT / "assets" / "voice"
SAMPLE_RATE = 22050

VOICE_PHRASES: dict[str, dict[str, str]] = {
    "te": {
        "head_left": "తల ఎడమవైపు వంగింది, సరిగా కూర్చోండి.",
        "head_right": "తల కుడివైపు వంగింది, సరిగా కూర్చోండి.",
        "leaning_forward": "ముందుకు వంగారు, వెనక్కి జరగండి.",
        "straighten_neck": "మెడ వంగింది, నిటారుగా కూర్చోండి.",
        "shoulder_imbalance": "భుజాలు సమానంగా ఉంచండి.",
        "break_reminder": "చదువుతూ చాలా సేపైంది, ఒక నిమిషం బ్రేక్ తీసుకోండి.",
        "test_voice": "యాక్సిస్ గార్డ్ తెలుగు వాయిస్ అలర్ట్ సిద్ధంగా ఉంది.",
    },
    "en": {
        "head_left": "Head tilted left. Please straighten up.",
        "head_right": "Head tilted right. Please straighten up.",
        "leaning_forward": "Leaning forward. Sit back slightly.",
        "straighten_neck": "Straighten your neck and lift your head.",
        "shoulder_imbalance": "Your shoulders are uneven. Level up.",
        "break_reminder": "Study break time. Stand up and stretch.",
        "test_voice": "AxisGuard English voice alerts are ready.",
    },
}


def synthesize_wav_bytes(text: str, lang: str) -> bytes:
    """Synthesize ``text`` to 16-bit mono 22.05 kHz RIFF WAV bytes."""
    mp3_buf = io.BytesIO()
    gTTS(text=text, lang=lang, tld="co.in").write_to_fp(mp3_buf)
    mp3_buf.seek(0)

    container = av.open(mp3_buf, format="mp3")
    resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)
    pcm = bytearray()
    for frame in container.decode(audio=0):
        for resampled in resampler.resample(frame):
            pcm.extend(resampled.to_ndarray().tobytes())
    for resampled in resampler.resample(None):
        pcm.extend(resampled.to_ndarray().tobytes())

    wav_buf = io.BytesIO()
    with wave.open(wav_buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(bytes(pcm))
    return wav_buf.getvalue()


def main() -> int:
    manifest: dict[str, dict[str, dict[str, object]]] = {"te": {}, "en": {}}
    for lang, items in VOICE_PHRASES.items():
        lang_dir = VOICE_DIR / lang
        lang_dir.mkdir(parents=True, exist_ok=True)
        for clip_id, text in items.items():
            wav_bytes = synthesize_wav_bytes(text, lang=lang)
            out_path = lang_dir / f"{clip_id}.wav"
            out_path.write_bytes(wav_bytes)
            digest = hashlib.sha256(wav_bytes).hexdigest()
            manifest[lang][clip_id] = {
                "filename": f"{lang}/{clip_id}.wav",
                "sha256": digest,
                "bytes": len(wav_bytes),
            }
            print(f"Generated {lang}/{clip_id}.wav ({len(wav_bytes)} bytes, sha256={digest[:12]}...)")

    manifest_path = VOICE_DIR / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote manifest: {manifest_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
