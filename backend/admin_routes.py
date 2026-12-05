"""Admin Dashboard REST APIs: overview, inventory CRUD, orders, billing, payments, analytics, customers, reports, search."""

from __future__ import annotations

from datetime import datetime, timedelta
import secrets
from typing import Any

from flask import Blueprint, jsonify, request, session

from agents.tools import (
    ToolContext,
    execute_tool_securely,
)
from backend.auth import admin_required
from database.db import execute, execute_insert, fetch_all, fetch_one


admin_bp = Blueprint("admin_api", __name__, url_prefix="/api/admin")


def _admin_ctx() -> ToolContext:
    return ToolContext(
        actor_role="admin",
        actor_id=int(session["actor_id"]),
        language=session.get("language", "en"),
        confirmed=True,
    )


def _get_admin_shop_ids(admin_id: int | None = None) -> list[int]:
    """Return all shop IDs owned by the logged-in admin, creating a default store if none exist."""
    aid = int(admin_id or session["actor_id"])
    rows = fetch_all("SELECT id FROM shops WHERE admin_id = %s ORDER BY id ASC", (aid,))
    if rows:
        return [int(r["id"]) for r in rows]
    username = (session.get("username") or "Admin").strip()
    sid = execute_insert(
        """INSERT INTO shops (admin_id, name, category, address, city, latitude, longitude, phone, is_verified_inventory)
           VALUES (%s, %s, 'General MSME', 'Bengaluru, India', 'Bengaluru', 12.9716, 77.5946, '', 1)""",
        (aid, f"{username}'s Store"),
    )
    return [int(sid)]


def _in_clause(column: str, ids: list[int]) -> tuple[str, tuple[int, ...]]:
    """Build a parameterized SQL IN (...) filter compatible with both MySQL and SQLite."""
    placeholders = ",".join(["%s"] * len(ids))
    return f"{column} IN ({placeholders})", tuple(ids)


@admin_bp.get("/shops")
@admin_required
def list_admin_shops() -> Any:
    admin_id = int(session["actor_id"])
    _get_admin_shop_ids(admin_id)
    shops = fetch_all("SELECT id, name, category, address, city, phone FROM shops WHERE admin_id = %s ORDER BY id ASC", (admin_id,))
    return jsonify({"ok": True, "shops": shops})


@admin_bp.post("/shops")
@admin_required
def create_admin_shop() -> Any:
    admin_id = int(session["actor_id"])
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    category = (data.get("category") or "General MSME").strip()
    address = (data.get("address") or "Bengaluru, India").strip()
    city = (data.get("city") or "Bengaluru").strip()
    phone = (data.get("phone") or "").strip()
    if not name:
        return jsonify({"ok": False, "error": "Shop / branch name is required."}), 400
    sid = execute_insert(
        """INSERT INTO shops (admin_id, name, category, address, city, latitude, longitude, phone, is_verified_inventory)
           VALUES (%s, %s, %s, %s, %s, 12.9716, 77.5946, %s, 1)""",
        (admin_id, name, category, address, city, phone),
    )
    shop = fetch_one("SELECT id, name, category, address, city, phone FROM shops WHERE id = %s", (sid,))
    return jsonify({"ok": True, "shop": shop, "message": f"Shop '{name}' added to your account."}), 201


@admin_bp.get("/overview")
@admin_required
def overview() -> Any:
    admin_id = int(session["actor_id"])
    shop_ids = _get_admin_shop_ids(admin_id)
    s_cond, s_params = _in_clause("shop_id", shop_ids)
    now = datetime.now()
    today_str = now.strftime("%Y-%m-%d")
    since_30 = (now - timedelta(days=30)).strftime("%Y-%m-%d 00:00:00")
    since_7 = (now - timedelta(days=6)).strftime("%Y-%m-%d 00:00:00")

    total_products = (fetch_one(f"SELECT COUNT(*) AS c FROM products WHERE is_active = 1 AND {s_cond}", s_params) or {}).get("c", 0)
    total_stock = (
        fetch_one(
            f"""SELECT COALESCE(SUM(i.available_quantity), 0) AS c
                FROM inventory i JOIN products p ON p.id = i.product_id
                WHERE p.is_active = 1 AND i.{s_cond}""",
            s_params,
        )
        or {}
    ).get("c", 0)
    total_orders = (fetch_one(f"SELECT COUNT(*) AS c FROM orders WHERE {s_cond}", s_params) or {}).get("c", 0)
    pending_orders = (fetch_one(f"SELECT COUNT(*) AS c FROM orders WHERE status = 'pending' AND {s_cond}", s_params) or {}).get("c", 0)
    total_customers = (fetch_one(f"SELECT COUNT(DISTINCT customer_id) AS c FROM orders WHERE {s_cond}", s_params) or {}).get("c", 0)
    today_row = fetch_one(
        f"SELECT COALESCE(SUM(quantity), 0) AS units, COALESCE(SUM(revenue), 0) AS rev FROM sales WHERE DATE(sale_date) = %s AND {s_cond}",
        (today_str, *s_params),
    ) or {"units": 0, "rev": 0}
    month_row = fetch_one(
        f"SELECT COALESCE(SUM(revenue), 0) AS rev FROM sales WHERE sale_date >= %s AND {s_cond}",
        (since_30, *s_params),
    ) or {"rev": 0}
    low_stock_count = (
        fetch_one(
            f"""SELECT COUNT(*) AS c
                FROM inventory i JOIN products p ON p.id = i.product_id
                WHERE p.is_active = 1 AND i.stock_status IN ('low_stock', 'out_of_stock') AND i.{s_cond}""",
            s_params,
        )
        or {}
    ).get("c", 0)
    o_cond, o_params = _in_clause("o.shop_id", shop_ids)
    pending_pay = fetch_one(
        f"""SELECT COUNT(*) AS c, COALESCE(SUM(p.amount), 0) AS amt
            FROM payments p JOIN orders o ON o.id = p.order_id
            WHERE p.payment_status IN ('pending', 'failed') AND {o_cond}""",
        o_params,
    ) or {"c": 0, "amt": 0}

    # Chart data: daily sales (last 7 days), weekly sales (last 4 weeks), monthly revenue (all recorded months)
    sales_rows = fetch_all(f"SELECT revenue, sale_date FROM sales WHERE {s_cond} ORDER BY sale_date ASC", s_params)
    daily_map: dict[str, float] = {}
    for i in range(6, -1, -1):
        d = (now - timedelta(days=i)).strftime("%Y-%m-%d")
        daily_map[d] = 0.0
    weekly_map: dict[str, float] = {"Week -3": 0.0, "Week -2": 0.0, "Week -1": 0.0, "This Week": 0.0}
    monthly_map: dict[str, float] = {}

    for row in sales_rows:
        dt_str = str(row["sale_date"])[:10]
        rev = float(row["revenue"])
        if dt_str in daily_map:
            daily_map[dt_str] += rev
        try:
            dt_obj = datetime.strptime(dt_str, "%Y-%m-%d")
            days_diff = (now.date() - dt_obj.date()).days
            if 0 <= days_diff < 7:
                weekly_map["This Week"] += rev
            elif 7 <= days_diff < 14:
                weekly_map["Week -1"] += rev
            elif 14 <= days_diff < 21:
                weekly_map["Week -2"] += rev
            elif 21 <= days_diff < 28:
                weekly_map["Week -3"] += rev
            m_key = dt_obj.strftime("%Y-%m")
            monthly_map[m_key] = monthly_map.get(m_key, 0.0) + rev
        except ValueError:
            pass

    sl_cond, sl_params = _in_clause("sl.shop_id", shop_ids)
    top_products = fetch_all(
        f"""SELECT p.id, p.name, p.category, SUM(sl.quantity) AS units_sold, ROUND(SUM(sl.revenue), 2) AS revenue
           FROM sales sl JOIN products p ON p.id = sl.product_id
           WHERE {sl_cond}
           GROUP BY p.id, p.name, p.category ORDER BY revenue DESC LIMIT 5""",
        sl_params,
    )
    recent_orders = fetch_all(
        f"""SELECT o.id, o.order_number, o.status, o.total_amount, o.order_date, c.name AS customer_name, s.name AS shop_name
           FROM orders o JOIN customers c ON c.id = o.customer_id JOIN shops s ON s.id = o.shop_id
           WHERE {o_cond}
           ORDER BY o.order_date DESC, o.id DESC LIMIT 6""",
        o_params,
    )
    inv_cond, inv_params = _in_clause("i.shop_id", shop_ids)
    inv_status = fetch_all(
        f"""SELECT i.stock_status, COUNT(*) AS count
           FROM inventory i JOIN products p ON p.id = i.product_id
           WHERE p.is_active = 1 AND {inv_cond} GROUP BY i.stock_status""",
        inv_params,
    )
    shops = fetch_all("SELECT id, name, category, city FROM shops WHERE admin_id = %s ORDER BY id ASC", (admin_id,))

    return jsonify(
        {
            "ok": True,
            "cards": {
                "total_products": int(total_products),
                "total_stock": int(total_stock),
                "total_orders": int(total_orders),
                "pending_orders": int(pending_orders),
                "total_customers": int(total_customers),
                "todays_sales": int(today_row["units"]),
                "todays_revenue": round(float(today_row["rev"]), 2),
                "monthly_turnover": round(float(month_row["rev"]), 2),
                "low_stock_alerts": int(low_stock_count),
                "pending_payments_count": int(pending_pay["c"]),
                "pending_payments_amount": round(float(pending_pay["amt"]), 2),
            },
            "charts": {
                "daily": {"labels": list(daily_map.keys()), "values": [round(v, 2) for v in daily_map.values()]},
                "weekly": {"labels": list(weekly_map.keys()), "values": [round(v, 2) for v in weekly_map.values()]},
                "monthly": {"labels": list(monthly_map.keys()), "values": [round(v, 2) for v in monthly_map.values()]},
            },
            "top_products": top_products,
            "recent_orders": recent_orders,
            "inventory_status": inv_status,
            "shops": shops,
            "since_7": since_7,
        }
    )


@admin_bp.get("/inventory")
@admin_required
def list_inventory() -> Any:
    q = (request.args.get("q") or "").strip()
    low_only = request.args.get("low_only", "").lower() in ("1", "true", "yes")
    res = execute_tool_securely("get_inventory_status", _admin_ctx(), {"query": q, "low_stock_only": low_only})
    restock = execute_tool_securely("get_restock_recommendations", _admin_ctx(), {})
    return jsonify({"ok": True, "items": res.get("items", []), "restock": restock})


@admin_bp.post("/inventory")
@admin_required
def create_product() -> Any:
    data = request.get_json(silent=True) or {}
    shop_ids = _get_admin_shop_ids()
    name = (data.get("name") or "").strip()
    category = (data.get("category") or "General").strip()
    try:
        shop_id = int(data.get("shop_id") or shop_ids[0])
        purchase_price = float(data.get("purchase_price", 0))
        selling_price = float(data.get("selling_price", 0))
        qty = int(data.get("available_quantity", 0))
        thresh = int(data.get("reorder_threshold", 15))
        gst_rate = float(data.get("gst_rate", 18.0))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "Invalid numeric values for shop, price, or quantity."}), 400

    if shop_id not in shop_ids:
        return jsonify({"ok": False, "error": "Access denied: selected shop does not belong to your account."}), 403

    if not name or selling_price <= 0 or qty < 0:
        return jsonify({"ok": False, "error": "Product name, positive selling price, and non-negative quantity are required."}), 400

    sku = (data.get("sku") or f"SKU-{secrets.token_hex(3).upper()}").strip().upper()
    if fetch_one("SELECT id FROM products WHERE sku = %s", (sku,)):
        return jsonify({"ok": False, "error": f"SKU {sku} already exists."}), 409

    pid = execute_insert(
        """INSERT INTO products (sku, shop_id, name, category, description, image_url, purchase_price, selling_price, gst_rate, unit)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (sku, shop_id, name, category, data.get("description", ""), data.get("image_url", ""), purchase_price, selling_price, gst_rate, data.get("unit", "pcs")),
    )
    status = "out_of_stock" if qty == 0 else ("low_stock" if qty <= thresh else "in_stock")
    execute_insert(
        """INSERT INTO inventory (product_id, shop_id, available_quantity, reorder_threshold, stock_status, shop_location_bin, last_restocked_at)
           VALUES (%s, %s, %s, %s, %s, %s, NOW())""",
        (pid, shop_id, qty, thresh, status, data.get("shop_location_bin", "Main Shelf")),
    )
    return jsonify({"ok": True, "product_id": pid, "sku": sku, "stock_status": status}), 201


@admin_bp.put("/inventory/<int:product_id>")
@admin_required
def update_product(product_id: int) -> Any:
    data = request.get_json(silent=True) or {}
    shop_ids = _get_admin_shop_ids()
    prod = fetch_one("SELECT * FROM products WHERE id = %s AND is_active = 1", (product_id,))
    if not prod:
        return jsonify({"ok": False, "error": "Product not found."}), 404
    if int(prod["shop_id"]) not in shop_ids:
        return jsonify({"ok": False, "error": "Access denied: product belongs to another admin's shop."}), 403

    target_shop_id = int(data.get("shop_id", prod["shop_id"]))
    if target_shop_id not in shop_ids:
        return jsonify({"ok": False, "error": "Access denied: target shop does not belong to your account."}), 403

    name = (data.get("name") or prod["name"]).strip()
    category = (data.get("category") or prod["category"]).strip()
    selling_price = float(data.get("selling_price", prod["selling_price"]))
    purchase_price = float(data.get("purchase_price", prod["purchase_price"]))
    gst_rate = float(data.get("gst_rate", prod.get("gst_rate", 18.0)))
    unit = (data.get("unit") or prod.get("unit") or "pcs").strip()
    execute(
        "UPDATE products SET shop_id = %s, name = %s, category = %s, selling_price = %s, purchase_price = %s, gst_rate = %s, unit = %s WHERE id = %s",
        (target_shop_id, name, category, selling_price, purchase_price, gst_rate, unit, product_id),
    )

    if "available_quantity" in data or "reorder_threshold" in data or "shop_location_bin" in data or "shop_id" in data:
        inv = fetch_one("SELECT * FROM inventory WHERE product_id = %s", (product_id,))
        qty = int(data.get("available_quantity", inv["available_quantity"]))
        thresh = int(data.get("reorder_threshold", inv["reorder_threshold"]))
        loc_bin = data.get("shop_location_bin", inv["shop_location_bin"])
        status = "out_of_stock" if qty <= 0 else ("low_stock" if qty <= thresh else "in_stock")
        execute(
            "UPDATE inventory SET shop_id = %s, available_quantity = %s, reorder_threshold = %s, stock_status = %s, shop_location_bin = %s WHERE product_id = %s",
            (target_shop_id, max(0, qty), thresh, status, loc_bin, product_id),
        )
    return jsonify({"ok": True, "message": "Product updated."})


@admin_bp.delete("/inventory/<int:product_id>")
@admin_required
def delete_product(product_id: int) -> Any:
    shop_ids = _get_admin_shop_ids()
    prod = fetch_one("SELECT id, shop_id FROM products WHERE id = %s", (product_id,))
    if not prod:
        return jsonify({"ok": False, "error": "Product not found."}), 404
    if int(prod["shop_id"]) not in shop_ids:
        return jsonify({"ok": False, "error": "Access denied: product belongs to another admin's shop."}), 403
    execute("UPDATE products SET is_active = 0 WHERE id = %s", (product_id,))
    return jsonify({"ok": True, "message": "Product removed from active inventory."})


@admin_bp.get("/orders")
@admin_required
def list_orders() -> Any:
    status = request.args.get("status", "")
    shop_ids = _get_admin_shop_ids()
    o_cond, o_params = _in_clause("o.shop_id", shop_ids)
    b_cond, b_params = _in_clause("b.shop_id", shop_ids)
    orders = fetch_all(
        f"""SELECT o.*, c.name AS customer_name, c.email AS customer_email, c.phone AS customer_phone, s.name AS shop_name
           FROM orders o
           JOIN customers c ON c.id = o.customer_id
           JOIN shops s ON s.id = o.shop_id
           WHERE {o_cond} AND (%s = '' OR LOWER(o.status) = LOWER(%s))
           ORDER BY o.order_date DESC, o.id DESC""",
        (*o_params, status, status),
    )
    for o in orders:
        o["items"] = fetch_all(
            """SELECT oi.*, p.name AS product_name FROM order_items oi
               JOIN products p ON p.id = oi.product_id WHERE oi.order_id = %s""",
            (o["id"],),
        )
        o["is_delayed"] = bool(o["status"] in ("pending", "confirmed") and o.get("due_date") and str(o["due_date"]) < datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    bookings = fetch_all(
        f"""SELECT b.*, c.name AS customer_name, p.name AS product_name, s.name AS shop_name
           FROM bookings b
           JOIN customers c ON c.id = b.customer_id
           JOIN products p ON p.id = b.product_id
           JOIN shops s ON s.id = b.shop_id
           WHERE {b_cond}
           ORDER BY b.created_at DESC""",
        b_params,
    )
    return jsonify({"ok": True, "orders": orders, "bookings": bookings})


@admin_bp.put("/orders/<int:order_id>/status")
@admin_required
def update_order_status(order_id: int) -> Any:
    data = request.get_json(silent=True) or {}
    res = execute_tool_securely("update_order_status", _admin_ctx(), {"order_id": order_id, "new_status": data.get("status")})
    return jsonify(res), (200 if res.get("ok") else 400)


@admin_bp.get("/invoices")
@admin_required
def list_invoices() -> Any:
    shop_ids = _get_admin_shop_ids()
    i_cond, i_params = _in_clause("i.shop_id", shop_ids)
    rows = fetch_all(
        f"""SELECT i.*, o.order_number, c.name AS customer_name, c.email AS customer_email, s.name AS shop_name
           FROM invoices i
           JOIN orders o ON o.id = i.order_id
           JOIN customers c ON c.id = i.customer_id
           JOIN shops s ON s.id = i.shop_id
           WHERE {i_cond}
           ORDER BY i.issued_at DESC""",
        i_params,
    )
    return jsonify({"ok": True, "invoices": rows})


@admin_bp.post("/invoices/generate")
@admin_required
def generate_invoice() -> Any:
    data = request.get_json(silent=True) or {}
    res = execute_tool_securely(
        "generate_invoice_for_order",
        _admin_ctx(),
        {"order_id": data.get("order_id"), "discount_amount": data.get("discount_amount", 0.0)},
    )
    return jsonify(res), (200 if res.get("ok") else 400)


@admin_bp.post("/invoices/<int:order_id>/send")
@admin_required
def send_invoice(order_id: int) -> Any:
    res = execute_tool_securely("send_invoice_to_customer", _admin_ctx(), {"order_id": order_id})
    return jsonify(res), (200 if res.get("ok") else 400)


@admin_bp.get("/payments")
@admin_required
def list_payments() -> Any:
    shop_ids = _get_admin_shop_ids()
    o_cond, o_params = _in_clause("o.shop_id", shop_ids)
    rows = fetch_all(
        f"""SELECT p.*, o.order_number, c.name AS customer_name, c.email AS customer_email
           FROM payments p
           JOIN orders o ON o.id = p.order_id
           JOIN customers c ON c.id = p.customer_id
           WHERE {o_cond}
           ORDER BY p.created_at DESC""",
        o_params,
    )
    summary = execute_tool_securely("get_payment_summary", _admin_ctx(), {})
    pending = execute_tool_securely("get_pending_payments", _admin_ctx(), {})
    return jsonify({"ok": True, "payments": rows, "summary": summary.get("summary", []), "pending": pending})


@admin_bp.post("/payments/<int:payment_id>/mark-paid")
@admin_required
def mark_payment_paid(payment_id: int) -> Any:
    shop_ids = _get_admin_shop_ids()
    pay = fetch_one(
        "SELECT p.*, o.shop_id FROM payments p JOIN orders o ON o.id = p.order_id WHERE p.id = %s",
        (payment_id,),
    )
    if not pay:
        return jsonify({"ok": False, "error": "Payment not found."}), 404
    if int(pay["shop_id"]) not in shop_ids:
        return jsonify({"ok": False, "error": "Access denied: payment belongs to another admin's shop."}), 403
    execute("UPDATE payments SET payment_status = 'paid', payment_date = NOW() WHERE id = %s", (payment_id,))
    return jsonify({"ok": True, "message": f"Payment {pay['transaction_ref']} marked paid."})


@admin_bp.get("/analytics")
@admin_required
def analytics() -> Any:
    shop_ids = _get_admin_shop_ids()
    e_cond, e_params = _in_clause("e.shop_id", shop_ids)
    res = execute_tool_securely("get_sales_analytics", _admin_ctx(), {"period": "month"})
    expenses = fetch_all(
        f"SELECT e.*, s.name AS shop_name FROM expenses e JOIN shops s ON s.id = e.shop_id WHERE {e_cond} ORDER BY e.expense_date DESC",
        e_params,
    )
    res["expenses"] = expenses
    return jsonify(res)


@admin_bp.post("/expenses")
@admin_required
def add_expense() -> Any:
    shop_ids = _get_admin_shop_ids()
    data = request.get_json(silent=True) or {}
    desc = (data.get("description") or "").strip()
    cat = (data.get("category") or "Operations").strip()
    try:
        shop_id = int(data.get("shop_id") or shop_ids[0])
        amt = float(data.get("amount", 0))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "Invalid shop or amount."}), 400
    if shop_id not in shop_ids:
        return jsonify({"ok": False, "error": "Access denied: shop does not belong to your account."}), 403
    if not desc or amt < 0:
        return jsonify({"ok": False, "error": "Valid description and non-negative amount required."}), 400
    exp_date = data.get("expense_date") or datetime.now().strftime("%Y-%m-%d")
    eid = execute_insert(
        "INSERT INTO expenses (shop_id, admin_id, category, description, amount, expense_date) VALUES (%s, %s, %s, %s, %s, %s)",
        (shop_id, int(session["actor_id"]), cat, desc, amt, exp_date),
    )
    return jsonify({"ok": True, "expense_id": eid}), 201


@admin_bp.get("/customers")
@admin_required
def list_customers() -> Any:
    shop_ids = _get_admin_shop_ids()
    o_cond, o_params = _in_clause("o.shop_id", shop_ids)
    customers = fetch_all(
        f"""SELECT c.*,
                  COUNT(DISTINCT o.id) AS order_count,
                  COALESCE(SUM(o.total_amount), 0) AS total_spent,
                  (SELECT ROUND(AVG(r.rating_value), 1) FROM ratings r WHERE r.customer_id = c.id) AS avg_rating_given
           FROM customers c
           JOIN orders o ON o.customer_id = c.id
           WHERE {o_cond}
           GROUP BY c.id
           ORDER BY total_spent DESC""",
        o_params,
    )
    for c in customers:
        top_items = fetch_all(
            f"""SELECT p.name, SUM(oi.quantity) AS qty
               FROM order_items oi
               JOIN orders o ON o.id = oi.order_id
               JOIN products p ON p.id = oi.product_id
               WHERE o.customer_id = %s AND {o_cond}
               GROUP BY p.id, p.name ORDER BY qty DESC LIMIT 3""",
            (c["id"], *o_params),
        )
        c["frequent_products"] = top_items
    return jsonify({"ok": True, "customers": customers})


@admin_bp.get("/feedback")
@admin_required
def list_feedback() -> Any:
    shop_ids = _get_admin_shop_ids()
    f_cond, f_params = _in_clause("f.shop_id", shop_ids)
    r_cond, r_params = _in_clause("r.shop_id", shop_ids)
    items = fetch_all(
        f"""SELECT f.*, c.name AS customer_name, s.name AS shop_name
           FROM feedback f
           JOIN customers c ON c.id = f.customer_id
           LEFT JOIN shops s ON s.id = f.shop_id
           WHERE {f_cond}
           ORDER BY f.created_at DESC""",
        f_params,
    )
    summary = fetch_all(f"SELECT f.category, COUNT(*) AS count FROM feedback f WHERE {f_cond} GROUP BY f.category", f_params)
    ratings = fetch_all(
        f"""SELECT r.*, c.name AS customer_name, s.name AS shop_name, p.name AS product_name
           FROM ratings r
           JOIN customers c ON c.id = r.customer_id
           LEFT JOIN shops s ON s.id = r.shop_id
           LEFT JOIN products p ON p.id = r.product_id
           WHERE {r_cond}
           ORDER BY r.created_at DESC""",
        r_params,
    )
    return jsonify({"ok": True, "feedback": items, "summary": summary, "ratings": ratings})


@admin_bp.post("/reports/generate")
@admin_required
def generate_report() -> Any:
    data = request.get_json(silent=True) or {}
    res = execute_tool_securely(
        "generate_business_report",
        _admin_ctx(),
        {"report_type": data.get("report_type", "daily_sales"), "export_format": data.get("export_format", "pdf")},
    )
    return jsonify(res), (200 if res.get("ok") else 400)


@admin_bp.get("/search")
@admin_required
def global_search() -> Any:
    q = (request.args.get("q") or "").strip()
    if not q:
        return jsonify({"ok": True, "products": [], "customers": [], "orders": [], "invoices": [], "payments": []})
    shop_ids = _get_admin_shop_ids()
    p_cond, p_params = _in_clause("p.shop_id", shop_ids)
    o_cond, o_params = _in_clause("o.shop_id", shop_ids)
    i_cond, i_params = _in_clause("shop_id", shop_ids)
    like = f"%{q}%"
    products = fetch_all(
        f"SELECT p.id, p.sku, p.name, p.category, p.selling_price, i.available_quantity FROM products p JOIN inventory i ON i.product_id = p.id WHERE p.is_active = 1 AND {p_cond} AND (LOWER(p.name) LIKE LOWER(%s) OR LOWER(p.sku) LIKE LOWER(%s)) LIMIT 6",
        (*p_params, like, like),
    )
    customers = fetch_all(
        f"SELECT DISTINCT c.id, c.name, c.email, c.phone FROM customers c JOIN orders o ON o.customer_id = c.id WHERE {o_cond} AND (LOWER(c.name) LIKE LOWER(%s) OR LOWER(c.email) LIKE LOWER(%s)) LIMIT 6",
        (*o_params, like, like),
    )
    orders = fetch_all(
        f"SELECT o.id, o.order_number, o.status, o.total_amount FROM orders o WHERE {o_cond} AND (LOWER(o.order_number) LIKE LOWER(%s) OR LOWER(o.status) LIKE LOWER(%s)) LIMIT 6",
        (*o_params, like, like),
    )
    invoices = fetch_all(
        f"SELECT id, invoice_number, total_amount, status, pdf_filename FROM invoices WHERE {i_cond} AND LOWER(invoice_number) LIKE LOWER(%s) LIMIT 6",
        (*i_params, like),
    )
    payments = fetch_all(
        f"SELECT p.id, p.transaction_ref, p.amount, p.payment_status FROM payments p JOIN orders o ON o.id = p.order_id WHERE {o_cond} AND LOWER(p.transaction_ref) LIKE LOWER(%s) LIMIT 6",
        (*o_params, like),
    )
    return jsonify({"ok": True, "products": products, "customers": customers, "orders": orders, "invoices": invoices, "payments": payments})


@admin_bp.get("/notifications")
@admin_required
def list_notifications() -> Any:
    rows = fetch_all("SELECT * FROM notifications WHERE target_role = 'admin' ORDER BY created_at DESC LIMIT 25")
    return jsonify({"ok": True, "notifications": rows})


@admin_bp.post("/notifications/read-all")
@admin_required
def mark_notifications_read() -> Any:
    execute("UPDATE notifications SET is_read = 1 WHERE target_role = 'admin'")
    return jsonify({"ok": True})


@admin_bp.get("/agent-logs")
@admin_required
def agent_logs() -> Any:
    rows = fetch_all("SELECT * FROM agent_execution_logs ORDER BY id DESC LIMIT 40")
    return jsonify({"ok": True, "logs": rows})


@admin_bp.get("/pending-admins")
@admin_required
def pending_admins() -> Any:
    rows = fetch_all("SELECT id, username, email, verification_method, approval_status, created_at FROM admins WHERE approval_status = 'pending'")
    return jsonify({"ok": True, "pending_admins": rows})


@admin_bp.post("/pending-admins/<int:target_admin_id>/approve")
@admin_required
def approve_admin(target_admin_id: int) -> Any:
    execute("UPDATE admins SET approval_status = 'approved' WHERE id = %s", (target_admin_id,))
    return jsonify({"ok": True, "message": "Admin approved."})
