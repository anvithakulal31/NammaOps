"""Customer Dashboard REST APIs: AI product search, nearby shops, bookings, orders, sandbox payments, feedback & ratings."""

from __future__ import annotations

from datetime import datetime
import secrets
from typing import Any

from flask import Blueprint, jsonify, request, session

from agents.tools import ToolContext, execute_tool_securely
from backend.auth import customer_required
from config import Config
from database.db import execute, execute_insert, fetch_all, fetch_one
from integrations.maps_service import haversine_km, is_google_maps_configured
from integrations.payment_service import create_sandbox_payment_order, verify_sandbox_payment


customer_bp = Blueprint("customer_api", __name__, url_prefix="/api/customer")


def _cust_ctx() -> ToolContext:
    return ToolContext(
        actor_role="customer",
        actor_id=int(session["actor_id"]),
        customer_id=int(session["customer_id"]),
        language=session.get("language", "en"),
    )


@customer_bp.get("/stocks")
@customer_required
def list_available_stocks() -> Any:
    """List all live product stocks across registered shops for customers (no internal cost/margin fields)."""
    q = (request.args.get("q") or "").strip()
    category = (request.args.get("category") or "").strip()
    shop_id = (request.args.get("shop_id") or "").strip()
    in_stock_only = request.args.get("in_stock_only", "").lower() in ("1", "true", "yes")
    lat = float(request.args.get("lat") or 12.9716)
    lng = float(request.args.get("lng") or 77.5946)

    sql = """SELECT p.id AS product_id, p.sku, p.name AS product_name, p.category, p.description,
                    p.selling_price, p.gst_rate, p.unit,
                    i.available_quantity, i.stock_status, i.shop_location_bin,
                    s.id AS shop_id, s.name AS shop_name, s.address AS shop_address,
                    s.latitude, s.longitude, s.avg_rating, s.opening_hours
             FROM products p
             JOIN inventory i ON i.product_id = p.id
             JOIN shops s ON s.id = p.shop_id
             WHERE p.is_active = 1"""
    params: list[Any] = []
    if q:
        sql += " AND (LOWER(p.name) LIKE LOWER(%s) OR LOWER(p.category) LIKE LOWER(%s))"
        like = f"%{q}%"
        params.extend([like, like])
    if category:
        sql += " AND LOWER(p.category) = LOWER(%s)"
        params.append(category)
    if shop_id and shop_id.isdigit():
        sql += " AND s.id = %s"
        params.append(int(shop_id))
    if in_stock_only:
        sql += " AND i.available_quantity > 0"
    sql += " ORDER BY i.available_quantity DESC, p.name ASC"

    rows = fetch_all(sql, tuple(params))
    stocks = []
    for r in rows:
        stocks.append(
            {
                "product_id": r["product_id"],
                "sku": r["sku"],
                "product_name": r["product_name"],
                "category": r["category"],
                "description": r["description"],
                "price": float(r["selling_price"]),
                "gst_rate": float(r["gst_rate"]),
                "unit": r["unit"],
                "available_quantity": int(r["available_quantity"]),
                "stock_status": r["stock_status"],
                "shop_id": r["shop_id"],
                "shop_name": r["shop_name"],
                "shop_address": r["shop_address"],
                "distance_km": haversine_km(lat, lng, float(r["latitude"]), float(r["longitude"])),
                "avg_rating": float(r["avg_rating"]),
                "opening_hours": r["opening_hours"],
                "is_verified_inventory": True,
            }
        )
    shops = fetch_all("SELECT id, name, category FROM shops ORDER BY id ASC")
    return jsonify({"ok": True, "count": len(stocks), "stocks": stocks, "shops": shops})


@customer_bp.get("/search-products")
@customer_required
def search_products() -> Any:
    q = (request.args.get("q") or "").strip()
    lat = float(request.args.get("lat") or 12.9716)
    lng = float(request.args.get("lng") or 77.5946)
    min_qty = int(request.args.get("min_qty") or 1)
    res = execute_tool_securely(
        "search_products_nearby",
        _cust_ctx(),
        {"query": q, "user_lat": lat, "user_lng": lng, "min_qty": min_qty},
    )
    res["google_maps_enabled"] = is_google_maps_configured()
    res["google_maps_api_key"] = Config.GOOGLE_MAPS_API_KEY if is_google_maps_configured() else ""
    return jsonify(res)


@customer_bp.get("/nearby-shops")
@customer_required
def nearby_shops() -> Any:
    category = (request.args.get("category") or "").strip()
    lat = float(request.args.get("lat") or 12.9716)
    lng = float(request.args.get("lng") or 77.5946)
    res = execute_tool_securely(
        "find_nearby_shops",
        _cust_ctx(),
        {"category": category, "user_lat": lat, "user_lng": lng},
    )
    res["google_maps_enabled"] = is_google_maps_configured()
    res["google_maps_api_key"] = Config.GOOGLE_MAPS_API_KEY if is_google_maps_configured() else ""
    return jsonify(res)


@customer_bp.get("/bookings")
@customer_required
def list_bookings() -> Any:
    res = execute_tool_securely("get_my_orders_and_bookings", _cust_ctx(), {})
    return jsonify(res)


@customer_bp.post("/bookings")
@customer_required
def create_booking() -> Any:
    data = request.get_json(silent=True) or {}
    res = execute_tool_securely(
        "create_customer_booking",
        _cust_ctx(),
        {
            "product_name": data.get("product_name", ""),
            "quantity": int(data.get("quantity", 1)),
            "shop_name": data.get("shop_name", ""),
            "user_lat": float(data.get("lat", 12.9716)),
            "user_lng": float(data.get("lng", 77.5946)),
        },
    )
    return jsonify(res), (201 if res.get("ok") else 400)


@customer_bp.post("/bookings/<booking_code>/cancel")
@customer_required
def cancel_booking(booking_code: str) -> Any:
    res = execute_tool_securely("cancel_my_booking", _cust_ctx(), {"booking_code": booking_code})
    return jsonify(res), (200 if res.get("ok") else 400)


@customer_bp.post("/orders")
@customer_required
def place_order() -> Any:
    """Create a real customer order from a shop product, deduct stock, and create pending payment."""
    data = request.get_json(silent=True) or {}
    product_id = int(data.get("product_id") or 0)
    quantity = int(data.get("quantity") or 1)
    if product_id <= 0 or quantity <= 0:
        return jsonify({"ok": False, "error": "Valid product and positive quantity required."}), 400

    prod = fetch_one(
        """SELECT p.*, i.available_quantity, i.reorder_threshold, s.name AS shop_name
           FROM products p JOIN inventory i ON i.product_id = p.id JOIN shops s ON s.id = p.shop_id
           WHERE p.id = %s AND p.is_active = 1""",
        (product_id,),
    )
    if not prod:
        return jsonify({"ok": False, "error": "Product not found."}), 404
    if int(prod["available_quantity"]) < quantity:
        return jsonify({"ok": False, "error": f"Insufficient stock. Available: {prod['available_quantity']}."}), 400

    new_qty = int(prod["available_quantity"]) - quantity
    new_status = "out_of_stock" if new_qty == 0 else ("low_stock" if new_qty <= int(prod["reorder_threshold"]) else "in_stock")
    execute("UPDATE inventory SET available_quantity = %s, stock_status = %s WHERE product_id = %s", (new_qty, new_status, product_id))

    subtotal = round(float(prod["selling_price"]) * quantity, 2)
    gst_amt = round(subtotal * (float(prod["gst_rate"]) / 100.0), 2)
    total = round(subtotal + gst_amt, 2)
    order_num = f"ORD-{secrets.randbelow(900) + 200}"
    cust_id = int(session["customer_id"])
    oid = execute_insert(
        """INSERT INTO orders (order_number, customer_id, shop_id, status, subtotal, gst_amount, discount_amount, total_amount, order_date)
           VALUES (%s, %s, %s, 'pending', %s, %s, 0, %s, NOW())""",
        (order_num, cust_id, prod["shop_id"], subtotal, gst_amt, total),
    )
    execute_insert(
        "INSERT INTO order_items (order_id, product_id, quantity, unit_price, gst_rate, line_total) VALUES (%s, %s, %s, %s, %s, %s)",
        (oid, product_id, quantity, prod["selling_price"], prod["gst_rate"], subtotal),
    )
    txn_ref = f"TXN-{order_num}"
    execute_insert(
        """INSERT INTO payments (transaction_ref, order_id, customer_id, amount, payment_method, payment_status, gateway_name)
           VALUES (%s, %s, %s, %s, %s, 'pending', 'razorpay_sandbox')""",
        (txn_ref, oid, cust_id, total, data.get("payment_method", "upi_sandbox")),
    )
    execute_insert(
        "INSERT INTO notifications (target_role, target_id, notif_type, title, message, is_read) VALUES ('admin', NULL, 'new_order', %s, %s, 0)",
        (f"New Order {order_num}", f"{quantity} x {prod['name']} (Rs. {total:.2f}) placed by {session.get('username')}."),
    )
    if new_status in ("low_stock", "out_of_stock"):
        execute_insert(
            "INSERT INTO notifications (target_role, target_id, notif_type, title, message, is_read) VALUES ('admin', NULL, 'low_stock', %s, %s, 0)",
            (f"Low Stock Alert: {prod['name']}", f"Only {new_qty} left at {prod['shop_name']}."),
        )

    return jsonify({"ok": True, "order_id": oid, "order_number": order_num, "total_amount": total, "transaction_ref": txn_ref}), 201


@customer_bp.get("/payments")
@customer_required
def list_payments() -> Any:
    res = execute_tool_securely("get_my_payment_status", _cust_ctx(), {})
    return jsonify(res)


@customer_bp.post("/payments/create-sandbox-order")
@customer_required
def create_payment_order() -> Any:
    data = request.get_json(silent=True) or {}
    order_id = int(data.get("order_id") or 0)
    order = fetch_one("SELECT * FROM orders WHERE id = %s AND customer_id = %s", (order_id, int(session["customer_id"])))
    if not order:
        return jsonify({"ok": False, "error": "Order not found."}), 404
    intent = create_sandbox_payment_order(float(order["total_amount"]), order["order_number"])
    return jsonify({"ok": True, "order_id": order_id, "order_number": order["order_number"], "sandbox": intent})


@customer_bp.post("/payments/verify-sandbox")
@customer_required
def verify_payment() -> Any:
    data = request.get_json(silent=True) or {}
    order_id = int(data.get("order_id") or 0)
    cust_id = int(session["customer_id"])
    order = fetch_one("SELECT * FROM orders WHERE id = %s AND customer_id = %s", (order_id, cust_id))
    if not order:
        return jsonify({"ok": False, "error": "Order not found."}), 404

    ver = verify_sandbox_payment(
        gateway_order_id=data.get("gateway_order_id", "sandbox"),
        payment_method=data.get("payment_method", "upi_sandbox"),
        simulate_outcome=data.get("simulate_outcome", "paid"),
        signature=data.get("signature"),
        gateway_payment_id=data.get("gateway_payment_id"),
    )
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    existing = fetch_one("SELECT * FROM payments WHERE order_id = %s AND customer_id = %s", (order_id, cust_id))
    if existing:
        execute(
            "UPDATE payments SET payment_status = %s, payment_method = %s, transaction_ref = %s, payment_date = %s WHERE id = %s",
            (ver["status"], ver["payment_method"], ver["transaction_ref"], now_str if ver["ok"] else None, existing["id"]),
        )
    else:
        execute_insert(
            """INSERT INTO payments (transaction_ref, order_id, customer_id, amount, payment_method, payment_status, gateway_name, payment_date)
               VALUES (%s, %s, %s, %s, %s, %s, 'razorpay_sandbox', %s)""",
            (ver["transaction_ref"], order_id, cust_id, order["total_amount"], ver["payment_method"], ver["status"], now_str if ver["ok"] else None),
        )
    if ver["ok"]:
        execute("UPDATE orders SET status = 'confirmed' WHERE id = %s AND status = 'pending'", (order_id,))
    return jsonify({"ok": ver["ok"], "receipt": ver, "order_number": order["order_number"], "amount": float(order["total_amount"])})


@customer_bp.get("/feedback")
@customer_required
def my_feedback() -> Any:
    cust_id = int(session["customer_id"])
    fb = fetch_all(
        """SELECT f.*, s.name AS shop_name FROM feedback f LEFT JOIN shops s ON s.id = f.shop_id
           WHERE f.customer_id = %s ORDER BY f.created_at DESC""",
        (cust_id,),
    )
    ratings = fetch_all(
        """SELECT r.*, s.name AS shop_name, p.name AS product_name
           FROM ratings r LEFT JOIN shops s ON s.id = r.shop_id LEFT JOIN products p ON p.id = r.product_id
           WHERE r.customer_id = %s ORDER BY r.created_at DESC""",
        (cust_id,),
    )
    return jsonify({"ok": True, "feedback": fb, "ratings": ratings})


@customer_bp.post("/feedback")
@customer_required
def post_feedback() -> Any:
    data = request.get_json(silent=True) or {}
    res = execute_tool_securely(
        "submit_customer_feedback",
        _cust_ctx(),
        {"message": data.get("message", ""), "category": data.get("category")},
    )
    return jsonify(res), (201 if res.get("ok") else 400)


@customer_bp.post("/ratings")
@customer_required
def post_rating() -> Any:
    data = request.get_json(silent=True) or {}
    rating_val = int(data.get("rating_value") or 0)
    if rating_val < 1 or rating_val > 5:
        return jsonify({"ok": False, "error": "Rating must be between 1 and 5."}), 400
    shop_id = data.get("shop_id")
    product_id = data.get("product_id")
    rid = execute_insert(
        "INSERT INTO ratings (customer_id, shop_id, product_id, rating_value, review_text) VALUES (%s, %s, %s, %s, %s)",
        (int(session["customer_id"]), shop_id, product_id, rating_val, data.get("review_text", "")),
    )
    if shop_id:
        avg = fetch_one("SELECT ROUND(AVG(rating_value), 2) AS avg_r FROM ratings WHERE shop_id = %s", (shop_id,))
        if avg and avg.get("avg_r"):
            execute("UPDATE shops SET avg_rating = %s WHERE id = %s", (avg["avg_r"], shop_id))
    return jsonify({"ok": True, "rating_id": rid}), 201


@customer_bp.get("/profile")
@customer_required
def get_profile() -> Any:
    cust = fetch_one("SELECT * FROM customers WHERE id = %s", (int(session["customer_id"]),))
    return jsonify({"ok": True, "profile": cust})


@customer_bp.put("/profile")
@customer_required
def update_profile() -> Any:
    data = request.get_json(silent=True) or {}
    cust_id = int(session["customer_id"])
    execute(
        "UPDATE customers SET name = %s, phone = %s, address = %s, latitude = %s, longitude = %s WHERE id = %s",
        (
            (data.get("name") or session.get("username") or "").strip(),
            (data.get("phone") or "").strip(),
            (data.get("address") or "").strip(),
            float(data.get("latitude") or 12.9716),
            float(data.get("longitude") or 77.5946),
            cust_id,
        ),
    )
    return jsonify({"ok": True, "message": "Profile updated."})


@customer_bp.get("/notifications")
@customer_required
def customer_notifications() -> Any:
    res = execute_tool_securely("list_notifications", _cust_ctx(), {})
    return jsonify(res)
