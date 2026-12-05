"""Operations Copilot - Main Flask Application Entry Point."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from flask import Flask, jsonify, redirect, render_template, request, send_from_directory, session, url_for
from flask_cors import CORS
from werkzeug.exceptions import HTTPException

from agents.tools import ToolContext, execute_tool_securely
from backend.admin_routes import admin_bp
from backend.assistant_routes import assistant_bp
from backend.auth import auth_bp, login_required
from backend.customer_routes import customer_bp
from backend.print_routes import print_bp
from config import Config
from database.db import fetch_all, fetch_one, test_db_connection
from database.init_db import ensure_initialized
from integrations.llm_client import is_live_llm_enabled
from integrations.maps_service import is_google_maps_configured
from integrations.pdf_service import generate_invoice_pdf
from integrations.speech_service import is_backend_stt_available


def create_app() -> Flask:
    Config.ensure_directories()
    app = Flask(
        __name__,
        template_folder=str(Config.BASE_DIR / "frontend" / "templates"),
        static_folder=str(Config.BASE_DIR / "frontend" / "static"),
    )
    app.secret_key = Config.SECRET_KEY
    app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024  # 10 MB upload cap
    app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 86400
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_SECURE"] = Config.IS_VERCEL
    CORS(app, supports_credentials=True)

    @app.before_request
    def _vercel_bootstrap_once() -> None:
        if request.path.startswith("/static/"):
            return
        if Config.IS_VERCEL and not app.config.get("_VERCEL_BOOTSTRAPPED"):
            ensure_initialized()
            app.config["_VERCEL_BOOTSTRAPPED"] = True

    app.register_blueprint(auth_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(customer_bp)
    app.register_blueprint(assistant_bp)
    app.register_blueprint(print_bp)

    @app.get("/")
    def index() -> Any:
        if session.get("actor_role") == "admin":
            return redirect(url_for("admin_page"))
        if session.get("actor_role") == "customer":
            return redirect(url_for("customer_page"))
        return redirect(url_for("login_page"))

    @app.get("/login")
    def login_page() -> Any:
        return render_template("login.html")

    @app.get("/admin")
    def admin_page() -> Any:
        if session.get("actor_role") != "admin":
            return redirect(url_for("login_page"))
        return render_template(
            "admin_dashboard.html",
            username=session.get("username", "Admin"),
            language=session.get("language", "en"),
            llm_live=is_live_llm_enabled(),
            backend_stt_available=is_backend_stt_available(),
        )

    @app.get("/customer")
    def customer_page() -> Any:
        if session.get("actor_role") != "customer":
            return redirect(url_for("login_page"))
        return render_template(
            "customer_dashboard.html",
            username=session.get("username", "Customer"),
            language=session.get("language", "en"),
            llm_live=is_live_llm_enabled(),
            google_maps_key=Config.GOOGLE_MAPS_API_KEY if is_google_maps_configured() else "",
        )

    @app.get("/api/files/invoices/<path:filename>")
    @login_required
    def download_invoice(filename: str) -> Any:
        Config.ensure_directories()
        safe = Path(filename).name
        target = Config.INVOICE_DIR / safe
        if not target.exists():
            # Stateless serverless fallback: regenerate invoice PDF on cold instances from DB records
            inv_num = Path(safe).stem
            inv = fetch_one(
                """SELECT i.*, o.order_number, c.name AS customer_name, c.email AS customer_email,
                          s.name AS shop_name, s.address AS shop_address, s.gstin AS shop_gstin, s.admin_id
                   FROM invoices i
                   JOIN orders o ON o.id = i.order_id
                   JOIN customers c ON c.id = i.customer_id
                   JOIN shops s ON s.id = i.shop_id
                   WHERE i.pdf_filename = %s OR i.invoice_number = %s
                   LIMIT 1""",
                (safe, inv_num),
            )
            if not inv:
                return jsonify({"ok": False, "error": "Invoice PDF not found."}), 404
            if session.get("actor_role") == "customer" and int(inv["customer_id"]) != int(session.get("customer_id") or -1):
                return jsonify({"ok": False, "error": "Access denied."}), 403
            if session.get("actor_role") == "admin" and inv.get("admin_id") and int(inv["admin_id"]) != int(session["actor_id"]):
                return jsonify({"ok": False, "error": "Access denied."}), 403
            items = fetch_all(
                """SELECT oi.*, p.name AS product_name
                   FROM order_items oi JOIN products p ON p.id = oi.product_id
                   WHERE oi.order_id = %s""",
                (inv["order_id"],),
            )
            pdf_path = generate_invoice_pdf(
                {
                    "invoice_number": inv["invoice_number"],
                    "order_number": inv["order_number"],
                    "issued_at": str(inv.get("issued_at") or ""),
                    "customer_name": inv["customer_name"],
                    "customer_email": inv["customer_email"],
                    "shop_name": inv["shop_name"],
                    "shop_address": inv["shop_address"],
                    "shop_gstin": inv.get("shop_gstin") or "Unregistered MSME",
                    "subtotal": inv["subtotal"],
                    "gst_amount": inv["gst_amount"],
                    "discount_amount": inv["discount_amount"],
                    "total_amount": inv["total_amount"],
                    "status": inv.get("status") or "issued",
                },
                items,
            )
            safe = pdf_path.name
        return send_from_directory(str(Config.INVOICE_DIR), safe, as_attachment=True)

    @app.get("/api/files/reports/<path:filename>")
    @login_required
    def download_report(filename: str) -> Any:
        if session.get("actor_role") != "admin":
            return jsonify({"ok": False, "error": "Admin privileges required."}), 403
        Config.ensure_directories()
        safe = Path(filename).name
        target = Config.REPORT_DIR / safe
        if not target.exists():
            # Stateless serverless fallback: regenerate report on cold instances from DB records
            low = safe.lower()
            fmt = "excel" if low.endswith(".xlsx") else "pdf"
            rtype = "daily_sales"
            if "inventory" in low:
                rtype = "inventory"
            elif "payment" in low:
                rtype = "payments"
            elif "order" in low:
                rtype = "orders"
            elif "customer" in low:
                rtype = "customers"
            elif "week" in low:
                rtype = "weekly_business"
            elif "month" in low:
                rtype = "monthly_turnover"
            res = execute_tool_securely(
                "generate_business_report",
                ToolContext(actor_role="admin", actor_id=int(session["actor_id"]), confirmed=True),
                {"report_type": rtype, "export_format": fmt},
            )
            if not res.get("ok") or not res.get("filename"):
                return jsonify({"ok": False, "error": "Report file not found."}), 404
            return send_from_directory(str(Config.REPORT_DIR), res["filename"], as_attachment=True, download_name=safe)
        return send_from_directory(str(Config.REPORT_DIR), safe, as_attachment=True)

    @app.get("/api/health")
    def health() -> Any:
        db_ok, db_msg = test_db_connection()
        return jsonify(
            {
                "ok": db_ok,
                "database": db_msg,
                "db_mode": Config.DB_MODE,
                "vercel": Config.IS_VERCEL,
                "llm_live": is_live_llm_enabled(),
                "google_maps_live": is_google_maps_configured(),
            }
        ), (200 if db_ok else 500)

    @app.errorhandler(Exception)
    def handle_api_exception(exc: Exception) -> Any:
        if isinstance(exc, HTTPException):
            if request.path.startswith("/api/"):
                return jsonify({"ok": False, "error": exc.description, "path": request.path}), exc.code
            return exc
        if request.path.startswith("/api/"):
            return jsonify({"ok": False, "error": f"Server/Database error: {exc}"}), 500
        raise exc

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=Config.PORT, debug=Config.DEBUG)
