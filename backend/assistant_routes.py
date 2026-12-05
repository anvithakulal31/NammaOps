"""AI Assistant API routes: chat, voice/language prefs, file/image upload, confirmation workflow, history."""

from __future__ import annotations

from pathlib import Path
import secrets
from typing import Any

from flask import Blueprint, jsonify, request, session
from werkzeug.utils import secure_filename

from agents.orchestrator import AIOrchestrator
from agents.tools import confirm_pending_action
from backend.auth import admin_required, login_required
from config import Config
from database.db import execute, fetch_all
from integrations.speech_service import LANGUAGE_CONFIG, transcribe_audio_file


assistant_bp = Blueprint("assistant_api", __name__, url_prefix="/api/assistant")
_orchestrator = AIOrchestrator()


@assistant_bp.post("/chat")
@login_required
def chat() -> Any:
    Config.ensure_directories()
    attachment_path: Path | None = None

    if request.content_type and "multipart/form-data" in request.content_type:
        message = (request.form.get("message") or "").strip()
        language = (request.form.get("language") or session.get("language") or "en").strip()
        session_id = (request.form.get("session_id") or "default").strip()
        lat = float(request.form.get("lat") or 12.9716)
        lng = float(request.form.get("lng") or 77.5946)
        file = request.files.get("file")
        if file and file.filename:
            safe_name = f"{secrets.token_hex(4)}_{secure_filename(file.filename)}"
            attachment_path = Config.UPLOAD_DIR / safe_name
            file.save(str(attachment_path))
    else:
        data = request.get_json(silent=True) or {}
        message = (data.get("message") or "").strip()
        language = (data.get("language") or session.get("language") or "en").strip()
        session_id = (data.get("session_id") or "default").strip()
        lat = float(data.get("lat") or 12.9716)
        lng = float(data.get("lng") or 77.5946)

    res = _orchestrator.handle_message(
        actor_role=session["actor_role"],
        actor_id=int(session["actor_id"]),
        customer_id=session.get("customer_id"),
        message=message,
        language=language,
        session_id=session_id,
        user_lat=lat,
        user_lng=lng,
        attachment_path=attachment_path,
    )
    return jsonify(res), (200 if res.get("ok") else 400)


@assistant_bp.post("/confirm")
@admin_required
def confirm_action() -> Any:
    data = request.get_json(silent=True) or {}
    token = (data.get("action_token") or "").strip()
    approve = bool(data.get("approve", True))
    if not token:
        return jsonify({"ok": False, "error": "action_token is required."}), 400
    res = confirm_pending_action(token, int(session["actor_id"]), approve)
    return jsonify(res), (200 if res.get("ok") else 400)


@assistant_bp.get("/history")
@login_required
def history() -> Any:
    session_id = (request.args.get("session_id") or "default").strip()
    rows = fetch_all(
        """SELECT id, sender, message, language, agent_used, created_at
           FROM conversations
           WHERE actor_role = %s AND actor_id = %s AND session_id = %s
           ORDER BY id ASC LIMIT 60""",
        (session["actor_role"], int(session["actor_id"]), session_id),
    )
    return jsonify({"ok": True, "messages": rows})


@assistant_bp.post("/language")
@login_required
def set_language() -> Any:
    data = request.get_json(silent=True) or {}
    lang = (data.get("language") or "en").strip()
    if lang not in LANGUAGE_CONFIG:
        return jsonify({"ok": False, "error": "Unsupported language."}), 400
    session["language"] = lang
    table = "admins" if session["actor_role"] == "admin" else "users"
    execute(f"UPDATE {table} SET preferred_language = %s WHERE id = %s", (lang, int(session["actor_id"])))
    return jsonify({"ok": True, "language": lang, "config": LANGUAGE_CONFIG[lang]})


@assistant_bp.post("/transcribe")
@login_required
def transcribe_audio() -> Any:
    """Transcribe recorded microphone audio when browser Web Speech API encounters a network error."""
    Config.ensure_directories()
    audio = request.files.get("audio")
    if not audio or not audio.filename:
        return jsonify({"ok": False, "error": "Audio file is required."}), 400
    language = (request.form.get("language") or session.get("language") or "en").strip()
    safe_name = f"voice_{secrets.token_hex(4)}_{secure_filename(audio.filename)}"
    audio_path = Config.UPLOAD_DIR / safe_name
    audio.save(str(audio_path))
    res = transcribe_audio_file(audio_path, language=language)
    return jsonify(res), (200 if res.get("ok") else 400)
