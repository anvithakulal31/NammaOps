"""Payment gateway sandbox integration (never stores raw card numbers or sensitive credentials)."""

from __future__ import annotations

import hmac
import hashlib
import secrets
from typing import Any

import requests

from config import Config


def is_gateway_configured() -> bool:
    return bool(Config.RAZORPAY_KEY_ID and Config.RAZORPAY_KEY_SECRET)


def create_sandbox_payment_order(amount_inr: float, order_number: str) -> dict[str, Any]:
    """Create a sandbox payment intent/order. Uses Razorpay test API when credentials exist, else local sandbox."""
    paise = int(round(amount_inr * 100))
    if is_gateway_configured():
        try:
            resp = requests.post(
                "https://api.razorpay.com/v1/orders",
                auth=(Config.RAZORPAY_KEY_ID, Config.RAZORPAY_KEY_SECRET),
                json={"amount": paise, "currency": "INR", "receipt": order_number, "payment_capture": 1},
                timeout=10,
            )
            if resp.status_code in (200, 201):
                data = resp.json()
                return {
                    "ok": True,
                    "demo_mode": False,
                    "gateway": "razorpay_sandbox",
                    "gateway_order_id": data["id"],
                    "key_id": Config.RAZORPAY_KEY_ID,
                    "amount_inr": amount_inr,
                }
        except Exception:
            pass

    return {
        "ok": True,
        "demo_mode": True,
        "gateway": Config.PAYMENT_GATEWAY or "razorpay_sandbox",
        "gateway_order_id": f"order_sandbox_{secrets.token_hex(6)}",
        "amount_inr": round(amount_inr, 2),
        "note": "Sandbox payment mode (no live card credentials processed or stored).",
    }


def verify_sandbox_payment(
    gateway_order_id: str,
    payment_method: str,
    simulate_outcome: str = "paid",
    signature: str | None = None,
    gateway_payment_id: str | None = None,
) -> dict[str, Any]:
    """Verify sandbox payment without ever accepting or storing card numbers/CVV."""
    allowed_methods = {"upi_sandbox", "card_sandbox", "netbanking_sandbox", "cash_on_pickup"}
    if payment_method not in allowed_methods:
        payment_method = "upi_sandbox"

    if is_gateway_configured() and signature and gateway_payment_id:
        expected = hmac.new(
            Config.RAZORPAY_KEY_SECRET.encode("utf-8"),
            f"{gateway_order_id}|{gateway_payment_id}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        if hmac.compare_digest(expected, signature):
            return {
                "ok": True,
                "demo_mode": False,
                "status": "paid",
                "transaction_ref": gateway_payment_id,
                "payment_method": payment_method,
            }
        return {"ok": False, "demo_mode": False, "status": "failed", "error": "Invalid sandbox signature"}

    outcome = "failed" if simulate_outcome == "failed" else "paid"
    return {
        "ok": outcome == "paid",
        "demo_mode": True,
        "status": outcome,
        "transaction_ref": f"SBX-{secrets.token_hex(5).upper()}",
        "payment_method": payment_method,
    }
