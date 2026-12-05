"""Speech/Voice & Attachment Analysis integration helpers."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

from PIL import Image
import requests

from config import Config


LANGUAGE_CONFIG = {
    "en": {"label": "English", "bcp47": "en-IN"},
    "kn": {"label": "Kannada (ಕನ್ನಡ)", "bcp47": "kn-IN"},
    "hi": {"label": "Hindi (हिन्दी)", "bcp47": "hi-IN"},
    "tcy": {"label": "Tulu (ತುಳು)", "bcp47": "kn-IN"},
}


def inspect_uploaded_file(file_path: Path) -> dict[str, Any]:
    """Inspect uploaded image or CSV/text document for AI context."""
    ext = file_path.suffix.lower()
    if ext in (".png", ".jpg", ".jpeg", ".webp"):
        try:
            with Image.open(file_path) as img:
                return {
                    "type": "image",
                    "filename": file_path.name,
                    "format": img.format,
                    "dimensions": f"{img.width}x{img.height}",
                }
        except Exception as exc:
            return {"type": "image", "filename": file_path.name, "error": str(exc)}

    if ext in (".csv", ".txt", ".json"):
        preview = file_path.read_text(encoding="utf-8", errors="ignore")[:1500]
        return {"type": "document", "filename": file_path.name, "preview": preview}

    return {"type": "file", "filename": file_path.name}


def is_backend_stt_available() -> bool:
    if Config.LLM_API_KEY and Config.LLM_PROVIDER in ("gemini", "openai"):
        return True
    try:
        __import__("faster_whisper")
        return True
    except ImportError:
        return False


def transcribe_audio_file(audio_path: Path, language: str = "en") -> dict[str, Any]:
    """Transcribe recorded browser audio via faster-whisper (local) or Gemini/OpenAI API when configured."""
    # 1. Local offline Whisper if installed
    try:
        from faster_whisper import WhisperModel  # type: ignore

        model = WhisperModel("tiny", device="cpu", compute_type="int8")
        segments, _ = model.transcribe(str(audio_path), language=None if language == "tcy" else language)
        text = " ".join(seg.text.strip() for seg in segments).strip()
        if text:
            return {"ok": True, "provider": "faster_whisper_local", "transcript": text}
    except ImportError:
        pass
    except Exception as exc:
        return {"ok": False, "error": f"Local Whisper error: {exc}"}

    # 2. Gemini or OpenAI audio transcription when LLM_API_KEY is set
    if not Config.LLM_API_KEY:
        return {
            "ok": False,
            "offline_fallback": True,
            "error": "Backend audio transcription requires LLM_API_KEY in .env (or `pip install faster-whisper` for offline STT). You can use Windows Voice Typing (Win + H) or type in the Voice Copilot bar.",
        }

    ext = audio_path.suffix.lower()
    mime = "audio/wav" if ext == ".wav" else ("audio/ogg" if ext == ".ogg" else "audio/webm")
    if Config.LLM_PROVIDER == "openai":
        try:
            url = f"{Config.OPENAI_BASE_URL.rstrip('/')}/audio/transcriptions"
            with audio_path.open("rb") as fh:
                resp = requests.post(
                    url,
                    headers={"Authorization": f"Bearer {Config.LLM_API_KEY}"},
                    files={"file": (audio_path.name, fh, mime)},
                    data={"model": "whisper-1"},
                    timeout=20,
                )
            if resp.status_code != 200:
                return {"ok": False, "error": f"Whisper API HTTP {resp.status_code}"}
            txt = (resp.json().get("text") or "").strip()
            return {"ok": bool(txt), "provider": "openai_whisper", "transcript": txt} if txt else {"ok": False, "error": "No speech detected."}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    lang_label = LANGUAGE_CONFIG.get(language, LANGUAGE_CONFIG["en"])["label"]
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{Config.LLM_MODEL}:generateContent"
    payload = {
        "contents": [
            {
                "role": "user",
                "parts": [
                    {"text": f"Transcribe the spoken command accurately into plain text ({lang_label}). Output only the transcribed text."},
                    {"inlineData": {"mimeType": mime, "data": base64.b64encode(audio_path.read_bytes()).decode("ascii")}},
                ],
            }
        ],
        "generationConfig": {"temperature": 0.0},
    }
    try:
        resp = requests.post(url, params={"key": Config.LLM_API_KEY}, json=payload, timeout=20)
        if resp.status_code != 200:
            return {"ok": False, "error": f"Transcription API HTTP {resp.status_code}"}
        cand = (resp.json().get("candidates") or [{}])[0]
        parts = cand.get("content", {}).get("parts", [])
        transcript = " ".join(p.get("text", "") for p in parts if "text" in p).strip()
        if not transcript:
            return {"ok": False, "error": "No speech detected in audio."}
        return {"ok": True, "provider": "gemini", "transcript": transcript}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
