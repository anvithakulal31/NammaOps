"""Admin Printing & Printer Integration REST APIs."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from flask import Blueprint, jsonify, request, session

from backend.auth import admin_required
from database.db import execute, execute_insert, fetch_all, fetch_one
from database.init_db import ensure_printing_tables
from integrations.pdf_service import generate_report_pdf
from integrations.printing_service import (
    build_print_document,
    detect_os_printers,
    get_business_header,
    submit_to_os_printer,
)


print_bp = Blueprint("print_api", __name__, url_prefix="/api/admin/print")


def _get_or_create_settings(admin_id: int) -> dict[str, Any]:
    ensure_printing_tables()
    row = fetch_one("SELECT * FROM printer_settings WHERE admin_id = %s", (admin_id,))
    if row:
        return row
    execute_insert(
        """INSERT INTO printer_settings
           (admin_id, selected_printer, printer_channel, paper_size, orientation, copies, color_mode, margins_mm)
           VALUES (%s, 'browser_native', 'browser_print', 'A4', 'portrait', 1, 'color', 12)""",
        (admin_id,),
    )
    return fetch_one("SELECT * FROM printer_settings WHERE admin_id = %s", (admin_id,)) or {
        "selected_printer": "browser_native",
        "printer_channel": "browser_print",
        "paper_size": "A4",
        "orientation": "portrait",
        "copies": 1,
        "color_mode": "color",
        "margins_mm": 12,
    }


def _record_print_job(
    admin_id: int,
    admin_name: str,
    doc_name: str,
    doc_type: str,
    ref_id: str,
    settings: dict[str, Any],
    selected_printer: str,
    channel: str,
    status: str,
    status_detail: str,
) -> int:
    ensure_printing_tables()
    return execute_insert(
        """INSERT INTO print_jobs
           (document_name, document_type, reference_id, copies, paper_size, orientation, color_mode, margins_mm,
            selected_printer, printer_channel, requested_by_admin_id, requested_by_name, status, status_detail)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (
            doc_name[:180],
            doc_type[:60],
            str(ref_id or "")[:64],
            int(settings.get("copies", 1) or 1),
            str(settings.get("paper_size", "A4")),
            str(settings.get("orientation", "portrait")),
            str(settings.get("color_mode", "color")),
            int(settings.get("margins_mm", 12) or 12),
            selected_printer[:150],
            channel[:40],
            admin_id,
            admin_name[:100],
            status[:40],
            status_detail,
        ),
    )


@print_bp.get("/printers")
@admin_required
def list_printers() -> Any:
    admin_id = int(session["actor_id"])
    settings = _get_or_create_settings(admin_id)
    os_info = detect_os_printers()
    return jsonify(
        {
            "ok": True,
            "os_detection": os_info,
            "os_printers": os_info.get("printers", []),
            "settings": settings,
        }
    )


@print_bp.post("/settings")
@admin_required
def save_settings() -> Any:
    admin_id = int(session["actor_id"])
    _get_or_create_settings(admin_id)
    data = request.get_json(silent=True) or {}

    paper_size = data.get("paper_size", "A4")
    if paper_size not in ("A4", "A5", "thermal_80mm"):
        paper_size = "A4"
    orientation = data.get("orientation", "portrait")
    if orientation not in ("portrait", "landscape"):
        orientation = "portrait"
    color_mode = data.get("color_mode", "color")
    if color_mode not in ("color", "bw"):
        color_mode = "color"
    copies = max(1, min(20, int(data.get("copies", 1) or 1)))
    margins_mm = max(2, min(35, int(data.get("margins_mm", 12) or 12)))
    channel = data.get("printer_channel", "browser_print")
    if channel not in ("browser_print", "os_spooler", "qz_tray"):
        channel = "browser_print"
    selected_printer = str(data.get("selected_printer") or "browser_native").strip()

    execute(
        """UPDATE printer_settings
           SET selected_printer = %s, printer_channel = %s, paper_size = %s, orientation = %s,
               copies = %s, color_mode = %s, margins_mm = %s
           WHERE admin_id = %s""",
        (selected_printer, channel, paper_size, orientation, copies, color_mode, margins_mm, admin_id),
    )
    return jsonify({"ok": True, "settings": _get_or_create_settings(admin_id)})


@print_bp.post("/preview")
@admin_required
def preview_document() -> Any:
    admin_id = int(session["actor_id"])
    data = request.get_json(silent=True) or {}
    saved = _get_or_create_settings(admin_id)
    merged = {**saved, **{k: v for k, v in data.items() if k in ("paper_size", "orientation", "copies", "color_mode", "margins_mm") and v}}
    res = build_print_document(
        doc_type=data.get("document_type", "gst_invoice"),
        admin_id=admin_id,
        reference_id=data.get("reference_id"),
        settings=merged,
    )
    return jsonify(res), (200 if res.get("ok") else 404)


@print_bp.post("/execute")
@admin_required
def execute_print() -> Any:
    admin_id = int(session["actor_id"])
    admin_name = str(session.get("username") or "Admin")
    data = request.get_json(silent=True) or {}
    saved = _get_or_create_settings(admin_id)
    settings = {**saved, **{k: v for k, v in data.items() if k in ("paper_size", "orientation", "copies", "color_mode", "margins_mm") and v}}
    channel = data.get("printer_channel") or saved.get("printer_channel", "browser_print")
    selected_printer = str(data.get("selected_printer") or saved.get("selected_printer") or "browser_native")

    if data.get("test_print"):
        biz = get_business_header(admin_id)
        doc_res = {
            "ok": True,
            "document_name": "NammaOps Test Print",
            "document_type": "test_print",
            "reference_id": "TEST-PRINT",
            "print_html": (
                f"<div style='font-family:Arial,sans-serif; padding:20px; border:2px solid #0a192f;'>"
                f"<h2>{biz['business_name']} — Printer Test Page</h2>"
                f"<p>Owner: {biz['owner_name']} | Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>"
                f"<p>Selected Printer: <strong>{selected_printer}</strong> ({channel})</p>"
                f"<p>Settings: {settings['paper_size']} / {settings['orientation']} / {settings['color_mode']} / {settings['copies']} copy(s)</p>"
                f"</div>"
            ),
            "summary_pairs": [("Business", biz["business_name"]), ("Printer", selected_printer), ("Mode", channel)],
            "headers": ["Check", "Status"],
            "rows": [["Print Spooler Formatting", "OK"], ["Paper & Margins", f"{settings['paper_size']} ({settings['margins_mm']}mm)"]],
        }
    else:
        doc_res = build_print_document(
            doc_type=data.get("document_type", "gst_invoice"),
            admin_id=admin_id,
            reference_id=data.get("reference_id"),
            settings=settings,
        )
        if not doc_res.get("ok"):
            return jsonify(doc_res), 404

    if channel == "os_spooler":
        spool = submit_to_os_printer(selected_printer, doc_res, settings)
        status = spool.get("status", "failed")
        detail = spool.get("message") or spool.get("error") or "OS Spooler attempt"
        job_id = _record_print_job(
            admin_id, admin_name, doc_res["document_name"], doc_res["document_type"],
            doc_res.get("reference_id", ""), settings, selected_printer, channel, status, detail,
        )
        return jsonify({"ok": bool(spool.get("ok")), "job_id": job_id, "status": status, "message": detail, "print_html": doc_res["print_html"]}), (200 if spool.get("ok") else 400)

    if channel == "qz_tray":
        qz_connected = bool(data.get("qz_connected", False))
        if not qz_connected:
            detail = "QZ Tray local printing agent is not connected. Start QZ Tray on localhost:8181/8182 or switch to Browser Print."
            job_id = _record_print_job(
                admin_id, admin_name, doc_res["document_name"], doc_res["document_type"],
                doc_res.get("reference_id", ""), settings, selected_printer, channel, "printer_unavailable", detail,
            )
            return jsonify({"ok": False, "job_id": job_id, "status": "printer_unavailable", "error": detail}), 400

        detail = f"Print payload prepared for QZ Tray printer '{selected_printer}'."
        job_id = _record_print_job(
            admin_id, admin_name, doc_res["document_name"], doc_res["document_type"],
            doc_res.get("reference_id", ""), settings, selected_printer, channel, "submitted_to_qz_tray", detail,
        )
        return jsonify({"ok": True, "job_id": job_id, "status": "submitted_to_qz_tray", "message": detail, "print_html": doc_res["print_html"]})

    # Browser native fallback (honestly distinguishes opening print dialog vs physical completion)
    detail = "Browser print dialog requested via window.print(). Physical print completion depends on your OS/browser print dialog."
    job_id = _record_print_job(
        admin_id, admin_name, doc_res["document_name"], doc_res["document_type"],
        doc_res.get("reference_id", ""), settings, selected_printer or "Browser Native (window.print)", "browser_print",
        "browser_dialog_opened", detail,
    )
    return jsonify(
        {
            "ok": True,
            "job_id": job_id,
            "status": "browser_dialog_opened",
            "message": detail,
            "document_name": doc_res["document_name"],
            "print_html": doc_res["print_html"],
            "copies": int(settings.get("copies", 1) or 1),
        }
    )


@print_bp.post("/download-pdf")
@admin_required
def download_print_pdf() -> Any:
    """Generate a downloadable PDF directly for any Print Center document type."""
    admin_id = int(session["actor_id"])
    data = request.get_json(silent=True) or {}
    saved = _get_or_create_settings(admin_id)
    doc_res = build_print_document(
        doc_type=data.get("document_type", "gst_invoice"),
        admin_id=admin_id,
        reference_id=data.get("reference_id"),
        settings=saved,
    )
    if not doc_res.get("ok"):
        return jsonify(doc_res), 404
    pdf_path = generate_report_pdf(
        doc_res["document_name"],
        doc_res.get("summary_pairs", []),
        doc_res.get("headers", []),
        doc_res.get("rows", []),
    )
    return jsonify(
        {
            "ok": True,
            "filename": pdf_path.name,
            "download_url": f"/api/files/reports/{pdf_path.name}",
            "document_name": doc_res["document_name"],
        }
    )


@print_bp.get("/history")
@admin_required
def print_history() -> Any:
    ensure_printing_tables()
    rows = fetch_all("SELECT * FROM print_jobs ORDER BY id DESC LIMIT 50")
    return jsonify({"ok": True, "history": rows})
