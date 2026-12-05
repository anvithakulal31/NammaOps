"""Authentication, secure admin registration, OTP password recovery, and RBAC decorators."""

from __future__ import annotations

from datetime import datetime, timedelta
from functools import wraps
import hmac
import secrets
from typing import Any, Callable

from flask import Blueprint, jsonify, request, session
from werkzeug.security import check_password_hash, generate_password_hash

from backend.validators import is_valid_email, missing_fields, validate_password
from config import Config
from database.db import execute, execute_insert, fetch_one
from database.init_db import ensure_admin_reg_otp_table
from integrations.email_service import send_email


auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")


def login_required(fn: Callable[..., Any]) -> Callable[..., Any]:
    @wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        if not session.get("actor_id") or not session.get("actor_role"):
            return jsonify({"ok": False, "error": "Authentication required."}), 401
        return fn(*args, **kwargs)

    return wrapper


def admin_required(fn: Callable[..., Any]) -> Callable[..., Any]:
    @wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        if not session.get("actor_id"):
            return jsonify({"ok": False, "error": "Authentication required."}), 401
        if session.get("actor_role") != "admin":
            return jsonify({"ok": False, "error": "Admin privileges required."}), 403
        return fn(*args, **kwargs)

    return wrapper


def customer_required(fn: Callable[..., Any]) -> Callable[..., Any]:
    @wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        if not session.get("actor_id"):
            return jsonify({"ok": False, "error": "Authentication required."}), 401
        if session.get("actor_role") != "customer":
            return jsonify({"ok": False, "error": "Customer account required."}), 403
        return fn(*args, **kwargs)

    return wrapper


@auth_bp.post("/login")
def login() -> Any:
    data = request.get_json(silent=True) or {}
    identifier = (data.get("identifier") or data.get("email") or data.get("username") or "").strip()
    password = data.get("password") or ""
    if not identifier or not password:
        return jsonify({"ok": False, "error": "Email/Username and password are required."}), 400

    # Check admin first, then customer user
    admin = fetch_one(
        "SELECT * FROM admins WHERE LOWER(email) = LOWER(%s) OR LOWER(username) = LOWER(%s)",
        (identifier, identifier),
    )
    if admin and check_password_hash(admin["password_hash"], password):
        if admin["approval_status"] != "approved":
            return jsonify({"ok": False, "error": "Admin account is pending approval by an existing administrator."}), 403
        if not admin["is_active"]:
            return jsonify({"ok": False, "error": "Admin account is deactivated."}), 403
        # Guarantee every admin owns at least one isolated shop/branch
        if not fetch_one("SELECT id FROM shops WHERE admin_id = %s LIMIT 1", (admin["id"],)):
            execute_insert(
                """INSERT INTO shops (admin_id, name, category, address, city, latitude, longitude, phone, is_verified_inventory)
                   VALUES (%s, %s, 'General MSME', 'Bengaluru, India', 'Bengaluru', '', 1)""",
                (admin["id"], f"{admin['username']}'s Store"),
            )
        session.clear()
        session["actor_role"] = "admin"
        session["actor_id"] = admin["id"]
        session["username"] = admin["username"]
        session["email"] = admin["email"]
        session["language"] = admin.get("preferred_language") or "en"
        return jsonify(
            {
                "ok": True,
                "role": "admin",
                "redirect": "/admin",
                "user": {"id": admin["id"], "username": admin["username"], "email": admin["email"], "language": session["language"]},
            }
        )

    user = fetch_one(
        "SELECT * FROM users WHERE LOWER(email) = LOWER(%s) OR LOWER(username) = LOWER(%s)",
        (identifier, identifier),
    )
    if user and check_password_hash(user["password_hash"], password):
        if not user["is_active"]:
            return jsonify({"ok": False, "error": "User account is deactivated."}), 403
        cust = fetch_one("SELECT id FROM customers WHERE user_id = %s", (user["id"],))
        if not cust:
            cust_id = execute_insert(
                "INSERT INTO customers (user_id, name, email) VALUES (%s, %s, %s)",
                (user["id"], user["username"], user["email"]),
            )
        else:
            cust_id = cust["id"]
        session.clear()
        session["actor_role"] = "customer"
        session["actor_id"] = user["id"]
        session["customer_id"] = cust_id
        session["username"] = user["username"]
        session["email"] = user["email"]
        session["language"] = user.get("preferred_language") or "en"
        return jsonify(
            {
                "ok": True,
                "role": "customer",
                "redirect": "/customer",
                "user": {
                    "id": user["id"],
                    "customer_id": cust_id,
                    "username": user["username"],
                    "email": user["email"],
                    "language": session["language"],
                },
            }
        )

    return jsonify({"ok": False, "error": "Invalid email/username or password."}), 401


@auth_bp.post("/register-user")
def register_user() -> Any:
    data = request.get_json(silent=True) or {}
    missing = missing_fields(data, ["username", "email", "password", "confirm_password"])
    if missing:
        return jsonify({"ok": False, "error": f"Missing fields: {', '.join(missing)}"}), 400

    username = data["username"].strip()
    email = data["email"].strip().lower()
    password = data["password"]
    confirm_password = data["confirm_password"]

    if not is_valid_email(email):
        return jsonify({"ok": False, "error": "Invalid email format."}), 400
    if password != confirm_password:
        return jsonify({"ok": False, "error": "Password and Confirm Password do not match."}), 400
    ok_pw, err_pw = validate_password(password)
    if not ok_pw:
        return jsonify({"ok": False, "error": err_pw}), 400

    if fetch_one("SELECT id FROM users WHERE LOWER(email) = %s OR LOWER(username) = LOWER(%s)", (email, username)):
        return jsonify({"ok": False, "error": "Username or Email already exists."}), 409
    if fetch_one("SELECT id FROM admins WHERE LOWER(email) = %s OR LOWER(username) = LOWER(%s)", (email, username)):
        return jsonify({"ok": False, "error": "Email or Username is already registered."}), 409

    pw_hash = generate_password_hash(password)
    uid = execute_insert(
        "INSERT INTO users (username, email, password_hash, role, preferred_language) VALUES (%s, %s, %s, 'customer', 'en')",
        (username, email, pw_hash),
    )
    execute_insert(
        "INSERT INTO customers (user_id, name, email, phone, address) VALUES (%s, %s, %s, %s, %s)",
        (uid, username, email, data.get("phone", ""), data.get("address", "Bengaluru")),
    )
    return jsonify({"ok": True, "message": "User account created successfully. Please log in."}), 201


@auth_bp.post("/register-admin/send-otp")
def register_admin_send_otp() -> Any:
    """Generate and email a time-limited OTP during Admin Registration (never exposes OTP to frontend)."""
    ensure_admin_reg_otp_table()
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    username = (data.get("username") or "").strip()

    if not is_valid_email(email):
        return jsonify({"ok": False, "error": "Please enter a valid Admin Email ID first."}), 400
    if fetch_one("SELECT id FROM admins WHERE LOWER(email) = %s", (email,)):
        return jsonify({"ok": False, "error": "Admin email already exists."}), 409
    if username and fetch_one("SELECT id FROM admins WHERE LOWER(username) = LOWER(%s)", (username,)):
        return jsonify({"ok": False, "error": "Admin username already exists."}), 409
    if fetch_one("SELECT id FROM users WHERE LOWER(email) = %s", (email,)):
        return jsonify({"ok": False, "error": "Email already belongs to a customer account."}), 409

    otp = f"{secrets.randbelow(900000) + 100000}"
    otp_hash = generate_password_hash(otp)
    expires_at = (datetime.now() + timedelta(minutes=Config.OTP_EXPIRY_MINUTES)).strftime("%Y-%m-%d %H:%M:%S")

    execute("DELETE FROM admin_registration_otps WHERE LOWER(email) = %s", (email,))
    execute_insert(
        "INSERT INTO admin_registration_otps (email, otp_hash, expires_at, attempts) VALUES (%s, %s, %s, 0)",
        (email, otp_hash, expires_at),
    )

    email_res = send_email(
        email,
        "NammaOps - Admin Registration Verification OTP",
        (
            f"Hello {username or 'Admin Applicant'},\n\n"
            f"Your one-time password (OTP) to complete NammaOps Admin account creation is: {otp}\n"
            f"This code expires in {Config.OTP_EXPIRY_MINUTES} minutes.\n"
        ),
    )
    if not email_res.get("sent"):
        return jsonify({"ok": False, "error": email_res.get("error", "Failed to send OTP email.")}), 502
    return jsonify(
        {
            "ok": True,
            "demo_mode": bool(email_res.get("demo_mode")),
            "message": f"Admin registration OTP sent to {email}."
            + (" (Demo Mode: SMTP unconfigured — check server mail log.)" if email_res.get("demo_mode") else ""),
        }
    )


@auth_bp.post("/register-admin")
def register_admin() -> Any:
    """Admin registration verified via Email OTP."""
    ensure_admin_reg_otp_table()
    data = request.get_json(silent=True) or {}
    missing = missing_fields(data, ["username", "email", "password", "confirm_password", "otp"])
    if missing:
        return jsonify({"ok": False, "error": f"Missing fields: {', '.join(missing)}"}), 400

    username = data["username"].strip()
    email = data["email"].strip().lower()
    password = data["password"]
    confirm_password = data["confirm_password"]
    otp = str(data.get("otp") or "").strip()

    if not is_valid_email(email):
        return jsonify({"ok": False, "error": "Invalid email format."}), 400
    if password != confirm_password:
        return jsonify({"ok": False, "error": "Password and Confirm Password do not match."}), 400
    ok_pw, err_pw = validate_password(password)
    if not ok_pw:
        return jsonify({"ok": False, "error": err_pw}), 400

    if fetch_one("SELECT id FROM admins WHERE LOWER(email) = %s OR LOWER(username) = LOWER(%s)", (email, username)):
        return jsonify({"ok": False, "error": "Admin username or email already exists."}), 409
    if fetch_one("SELECT id FROM users WHERE LOWER(email) = %s OR LOWER(username) = LOWER(%s)", (email, username)):
        return jsonify({"ok": False, "error": "Username or email already belongs to a customer account."}), 409

    # Verify Admin Registration OTP
    otp_row = fetch_one("SELECT * FROM admin_registration_otps WHERE LOWER(email) = %s", (email,))
    if not otp_row:
        return jsonify({"ok": False, "error": "Please generate and enter the Email OTP before registering as Admin."}), 400
    if int(otp_row.get("attempts") or 0) >= 5:
        return jsonify({"ok": False, "error": "Too many invalid OTP attempts. Please request a new Admin OTP."}), 429
    exp_dt = datetime.strptime(str(otp_row["expires_at"])[:19], "%Y-%m-%d %H:%M:%S")
    if datetime.now() > exp_dt:
        return jsonify({"ok": False, "error": "Registration OTP has expired. Please request a new one."}), 400
    if not check_password_hash(otp_row["otp_hash"], otp):
        execute("UPDATE admin_registration_otps SET attempts = attempts + 1 WHERE id = %s", (otp_row["id"],))
        return jsonify({"ok": False, "error": "Invalid Admin Registration OTP."}), 401

    execute("DELETE FROM admin_registration_otps WHERE id = %s", (otp_row["id"],))

    pw_hash = generate_password_hash(password)
    approval_status = "approved"
    verification_mode = "email_otp"
    aid = execute_insert(
        """INSERT INTO admins (username, email, password_hash, role, approval_status, verification_method, preferred_language)
           VALUES (%s, %s, %s, 'admin', %s, %s, 'en')""",
        (username, email, pw_hash, approval_status, verification_mode),
    )

    business_name = (data.get("business_name") or "").strip() or f"{username}'s Store"
    execute_insert(
        """INSERT INTO shops (admin_id, name, category, address, city, latitude, longitude, phone, is_verified_inventory)
           VALUES (%s, %s, %s, %s, %s, 12.9716, 77.5946, %s, 1)""",
        (
            aid,
            business_name,
            (data.get("business_category") or "General MSME").strip(),
            (data.get("business_address") or "Bengaluru, India").strip(),
            "Bengaluru",
            (data.get("business_phone") or "").strip(),
        ),
    )

    if approval_status == "pending":
        execute_insert(
            """INSERT INTO notifications (target_role, target_id, notif_type, title, message, is_read)
               VALUES ('admin', NULL, 'admin_approval', 'New Admin Approval Request', %s, 0)""",
            (f"Admin account request from {username} ({email}) awaits approval.",),
        )
        return jsonify(
            {
                "ok": True,
                "approval_status": "pending",
                "message": "Admin registration submitted and awaiting approval by an existing administrator.",
            }
        ), 202

    return jsonify({"ok": True, "admin_id": aid, "approval_status": "approved", "message": "Admin account registered successfully."}), 201


@auth_bp.post("/admin/forgot-password/send-otp")
def admin_send_otp() -> Any:
    """Generate a time-limited OTP, store its hash, and email it via SMTP (never return real OTP to frontend)."""
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    if not is_valid_email(email):
        return jsonify({"ok": False, "error": "Please enter a valid registered admin email address."}), 400

    admin = fetch_one("SELECT id, username, email FROM admins WHERE LOWER(email) = %s", (email,))
    if not admin:
        return jsonify({"ok": False, "error": "No admin account found with that email address."}), 404

    otp = f"{secrets.randbelow(900000) + 100000}"
    otp_hash = generate_password_hash(otp)
    expires_at = (datetime.now() + timedelta(minutes=Config.OTP_EXPIRY_MINUTES)).strftime("%Y-%m-%d %H:%M:%S")
    execute(
        "UPDATE admins SET otp_hash = %s, otp_expires_at = %s, otp_attempts = 0 WHERE id = %s",
        (otp_hash, expires_at, admin["id"]),
    )

    email_res = send_email(
        admin["email"],
        "NammaOps - Admin Password Reset OTP",
        (
            f"Hello {admin['username']},\n\n"
            f"Your one-time password (OTP) for NammaOps Admin password reset is: {otp}\n"
            f"This code expires in {Config.OTP_EXPIRY_MINUTES} minutes.\n\n"
            "If you did not request this, please ignore this message."
        ),
    )
    if not email_res.get("sent"):
        return jsonify({"ok": False, "error": email_res.get("error", "Failed to send OTP email.")}), 502
    # Security guarantee: never include the OTP value in the JSON payload.
    return jsonify(
        {
            "ok": True,
            "demo_mode": bool(email_res.get("demo_mode")),
            "message": f"A verification OTP has been sent to {admin['email']}."
            + (" (Demo Mode: check server mail log because SMTP is unconfigured.)" if email_res.get("demo_mode") else ""),
        }
    )


@auth_bp.post("/admin/forgot-password/verify-otp")
def admin_verify_otp() -> Any:
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    otp = (data.get("otp") or "").strip()
    if not email or not otp:
        return jsonify({"ok": False, "error": "Email and OTP are required."}), 400

    admin = fetch_one("SELECT * FROM admins WHERE LOWER(email) = %s", (email,))
    if not admin or not admin.get("otp_hash") or not admin.get("otp_expires_at"):
        return jsonify({"ok": False, "error": "No active OTP found for this email."}), 400

    if int(admin.get("otp_attempts") or 0) >= 5:
        return jsonify({"ok": False, "error": "Too many invalid OTP attempts. Request a new OTP."}), 429

    exp_str = str(admin["otp_expires_at"])[:19]
    exp_dt = datetime.strptime(exp_str, "%Y-%m-%d %H:%M:%S")
    if datetime.now() > exp_dt:
        return jsonify({"ok": False, "error": "OTP has expired. Please request a new one."}), 400

    if not check_password_hash(admin["otp_hash"], otp):
        execute("UPDATE admins SET otp_attempts = otp_attempts + 1 WHERE id = %s", (admin["id"],))
        return jsonify({"ok": False, "error": "Invalid OTP code."}), 401

    reset_token = secrets.token_urlsafe(24)
    session["pw_reset_email"] = admin["email"]
    session["pw_reset_token"] = reset_token
    return jsonify({"ok": True, "reset_token": reset_token, "message": "OTP verified. You may now set a new password."})


@auth_bp.post("/admin/forgot-password/reset")
def admin_reset_password() -> Any:
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    reset_token = (data.get("reset_token") or "").strip()
    new_pw = data.get("new_password") or ""
    confirm_pw = data.get("confirm_password") or ""

    if not session.get("pw_reset_token") or session.get("pw_reset_email") != email:
        return jsonify({"ok": False, "error": "OTP verification required before resetting password."}), 403
    if not hmac.compare_digest(session["pw_reset_token"], reset_token):
        return jsonify({"ok": False, "error": "Invalid password reset session token."}), 403
    if new_pw != confirm_pw:
        return jsonify({"ok": False, "error": "New password and confirm password do not match."}), 400
    ok_pw, err_pw = validate_password(new_pw)
    if not ok_pw:
        return jsonify({"ok": False, "error": err_pw}), 400

    execute(
        "UPDATE admins SET password_hash = %s, otp_hash = NULL, otp_expires_at = NULL, otp_attempts = 0 WHERE LOWER(email) = %s",
        (generate_password_hash(new_pw), email),
    )
    session.pop("pw_reset_token", None)
    session.pop("pw_reset_email", None)
    return jsonify({"ok": True, "message": "Password updated successfully. Redirecting to login."})


@auth_bp.post("/logout")
def logout() -> Any:
    session.clear()
    return jsonify({"ok": True, "redirect": "/login"})


@auth_bp.get("/me")
def me() -> Any:
    if not session.get("actor_id"):
        return jsonify({"ok": False, "authenticated": False}), 401
    return jsonify(
        {
            "ok": True,
            "authenticated": True,
            "role": session.get("actor_role"),
            "actor_id": session.get("actor_id"),
            "customer_id": session.get("customer_id"),
            "username": session.get("username"),
            "email": session.get("email"),
            "language": session.get("language", "en"),
        }
    )
