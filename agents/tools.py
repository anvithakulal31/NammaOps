"""Secure backend tool registry for the 10 specialized AI agents with strict RBAC and confirmation gates."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import json
import secrets
import time
from typing import Any, Callable

from database.db import execute, execute_insert, fetch_all, fetch_one
from integrations.email_service import send_email
from integrations.excel_service import generate_report_excel
from integrations.maps_service import fetch_external_nearby_places, haversine_km
from integrations.pdf_service import generate_invoice_pdf, generate_report_pdf


@dataclass(frozen=True)
class ToolContext:
    actor_role: str  # 'admin' or 'customer'
    actor_id: int    # admins.id or users.id
    customer_id: int | None = None
    language: str = "en"
    confirmed: bool = False


@dataclass(frozen=True)
class ToolSpec:
    name: str
    agent_name: str
    description: str
    allowed_roles: tuple[str, ...]
    requires_confirmation: bool
    parameters: dict[str, Any]
    handler: Callable[[ToolContext, dict[str, Any]], dict[str, Any]]


def _compute_stock_status(qty: int, threshold: int) -> str:
    if qty <= 0:
        return "out_of_stock"
    if qty <= threshold:
        return "low_stock"
    return "in_stock"


def _admin_shop_ids(ctx: ToolContext) -> list[int]:
    """Return all shop IDs owned by the calling admin, guaranteeing at least one default shop."""
    rows = fetch_all("SELECT id FROM shops WHERE admin_id = %s ORDER BY id ASC", (ctx.actor_id,))
    if rows:
        return [int(r["id"]) for r in rows]
    admin = fetch_one("SELECT username FROM admins WHERE id = %s", (ctx.actor_id,))
    uname = (admin["username"] if admin else "Admin").strip()
    sid = execute_insert(
        """INSERT INTO shops (admin_id, name, category, address, city, latitude, longitude, phone, is_verified_inventory)
           VALUES (%s, %s, 'General MSME', 'Bengaluru, India', 'Bengaluru', 12.9716, 77.5946, '', 1)""",
        (ctx.actor_id, f"{uname}'s Store"),
    )
    return [int(sid)]


def _in_clause(column: str, ids: list[int]) -> tuple[str, tuple[int, ...]]:
    placeholders = ",".join(["%s"] * len(ids))
    return f"{column} IN ({placeholders})", tuple(ids)


def _find_product_fuzzy(product_name: str, shop_id: int | None = None, shop_ids: list[int] | None = None) -> dict[str, Any] | None:
    term = f"%{product_name.strip()}%"
    if shop_id:
        row = fetch_one(
            """SELECT p.*, i.available_quantity, i.reorder_threshold, i.stock_status, s.name AS shop_name
               FROM products p
               JOIN inventory i ON i.product_id = p.id
               JOIN shops s ON s.id = p.shop_id
               WHERE p.is_active = 1 AND p.shop_id = %s AND LOWER(p.name) LIKE LOWER(%s)
               ORDER BY i.available_quantity DESC LIMIT 1""",
            (shop_id, term),
        )
        if row:
            return row
    if shop_ids is not None:
        if not shop_ids:
            return None
        s_cond, s_params = _in_clause("p.shop_id", shop_ids)
        return fetch_one(
            f"""SELECT p.*, i.available_quantity, i.reorder_threshold, i.stock_status, s.name AS shop_name
               FROM products p
               JOIN inventory i ON i.product_id = p.id
               JOIN shops s ON s.id = p.shop_id
               WHERE p.is_active = 1 AND {s_cond} AND LOWER(p.name) LIKE LOWER(%s)
               ORDER BY i.available_quantity DESC LIMIT 1""",
            (*s_params, term),
        )
    return fetch_one(
        """SELECT p.*, i.available_quantity, i.reorder_threshold, i.stock_status, s.name AS shop_name
           FROM products p
           JOIN inventory i ON i.product_id = p.id
           JOIN shops s ON s.id = p.shop_id
           WHERE p.is_active = 1 AND LOWER(p.name) LIKE LOWER(%s)
           ORDER BY i.available_quantity DESC LIMIT 1""",
        (term,),
    )


# ---------------------------------------------------------------------------
# Tool Handlers
# ---------------------------------------------------------------------------

def tool_get_business_overview(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    shop_ids = _admin_shop_ids(ctx)
    s_cond, s_params = _in_clause("shop_id", shop_ids)
    o_cond, o_params = _in_clause("o.shop_id", shop_ids)
    today_str = datetime.now().strftime("%Y-%m-%d")
    since_30 = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d 00:00:00")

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
    today_sales_row = fetch_one(
        f"""SELECT COALESCE(SUM(quantity), 0) AS units, COALESCE(SUM(revenue), 0) AS rev
           FROM sales WHERE DATE(sale_date) = %s AND {s_cond}""",
        (today_str, *s_params),
    ) or {"units": 0, "rev": 0}
    month_rev_row = fetch_one(
        f"SELECT COALESCE(SUM(revenue), 0) AS rev FROM sales WHERE sale_date >= %s AND {s_cond}",
        (since_30, *s_params),
    ) or {"rev": 0}
    low_stock = (
        fetch_one(
            f"""SELECT COUNT(*) AS c
                FROM inventory i JOIN products p ON p.id = i.product_id
                WHERE p.is_active = 1 AND i.stock_status IN ('low_stock', 'out_of_stock') AND i.{s_cond}""",
            s_params,
        )
        or {}
    ).get("c", 0)
    pending_payments = fetch_one(
        f"""SELECT COUNT(*) AS c, COALESCE(SUM(p.amount), 0) AS amt
            FROM payments p JOIN orders o ON o.id = p.order_id
            WHERE p.payment_status IN ('pending', 'failed') AND {o_cond}""",
        o_params,
    ) or {"c": 0, "amt": 0}
    return {
        "ok": True,
        "overview": {
            "total_products": int(total_products),
            "total_stock_units": int(total_stock),
            "total_orders": int(total_orders),
            "pending_orders": int(pending_orders),
            "total_customers": int(total_customers),
            "today_sales_units": int(today_sales_row["units"]),
            "today_revenue": round(float(today_sales_row["rev"]), 2),
            "monthly_turnover": round(float(month_rev_row["rev"]), 2),
            "low_stock_alerts": int(low_stock),
            "pending_payments_count": int(pending_payments["c"]),
            "pending_payments_amount": round(float(pending_payments["amt"]), 2),
        },
    }


def tool_get_inventory_status(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    shop_ids = _admin_shop_ids(ctx)
    p_cond, p_params = _in_clause("p.shop_id", shop_ids)
    query = (args.get("query") or "").strip()
    low_only = bool(args.get("low_stock_only", False))
    sql = f"""SELECT p.id AS product_id, p.sku, p.name, p.category, p.selling_price, p.purchase_price, p.gst_rate, p.unit,
                    i.available_quantity, i.reorder_threshold, i.stock_status, i.shop_location_bin,
                    s.id AS shop_id, s.name AS shop_name
             FROM products p
             JOIN inventory i ON i.product_id = p.id
             JOIN shops s ON s.id = p.shop_id
             WHERE p.is_active = 1 AND {p_cond}"""
    params: list[Any] = list(p_params)
    if args.get("shop_id"):
        try:
            req_shop_id = int(args["shop_id"])
            if req_shop_id in shop_ids:
                sql += " AND p.shop_id = %s"
                params.append(req_shop_id)
        except (TypeError, ValueError):
            pass
    if query:
        sql += " AND (LOWER(p.name) LIKE LOWER(%s) OR LOWER(p.category) LIKE LOWER(%s) OR LOWER(p.sku) LIKE LOWER(%s))"
        like = f"%{query}%"
        params.extend([like, like, like])
    if low_only:
        sql += " AND (i.available_quantity <= i.reorder_threshold OR i.available_quantity = 0)"
    sql += " ORDER BY i.available_quantity ASC, p.name ASC"
    items = fetch_all(sql, tuple(params))
    return {"ok": True, "count": len(items), "items": items}


def tool_add_stock(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    shop_ids = _admin_shop_ids(ctx)
    product_name = (args.get("product_name") or "").strip()
    try:
        qty = int(args.get("quantity", 0))
    except (TypeError, ValueError):
        qty = 0
    if not product_name or qty <= 0:
        return {"ok": False, "error": "Please provide a valid product name and positive quantity."}

    prod = _find_product_fuzzy(product_name, shop_ids=shop_ids)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if prod:
        new_qty = int(prod["available_quantity"]) + qty
        new_status = _compute_stock_status(new_qty, int(prod["reorder_threshold"]))
        execute(
            """UPDATE inventory
               SET available_quantity = %s, stock_status = %s, last_restocked_at = %s
               WHERE product_id = %s""",
            (new_qty, new_status, now_str, prod["id"]),
        )
        return {
            "ok": True,
            "action": "updated_existing",
            "product_id": prod["id"],
            "product_name": prod["name"],
            "shop_name": prod["shop_name"],
            "added_quantity": qty,
            "previous_quantity": int(prod["available_quantity"]),
            "new_quantity": new_qty,
            "stock_status": new_status,
        }

    # If product doesn't exist yet in this admin's shops, create it in their owned shop
    target_shop_id = shop_ids[0]
    if args.get("shop_id"):
        try:
            cand = int(args["shop_id"])
            if cand in shop_ids:
                target_shop_id = cand
        except (TypeError, ValueError):
            pass
    shop = fetch_one("SELECT id, name FROM shops WHERE id = %s AND admin_id = %s", (target_shop_id, ctx.actor_id))
    if not shop:
        return {"ok": False, "error": "No registered shop found for your admin account."}
    sku = f"SKU-{secrets.token_hex(3).upper()}"
    unit_price = float(args.get("selling_price") or 50.0)
    purchase_price = float(args.get("purchase_price") or round(unit_price * 0.72, 2))
    pid = execute_insert(
        """INSERT INTO products (sku, shop_id, name, category, description, purchase_price, selling_price, gst_rate, unit)
           VALUES (%s, %s, %s, %s, %s, %s, %s, 18.0, %s)""",
        (sku, shop["id"], product_name.title(), args.get("category") or "General", "Added via AI Inventory Agent", purchase_price, unit_price, args.get("unit") or "pcs"),
    )
    thresh = 15
    status = _compute_stock_status(qty, thresh)
    execute_insert(
        """INSERT INTO inventory (product_id, shop_id, available_quantity, reorder_threshold, stock_status, shop_location_bin, last_restocked_at)
           VALUES (%s, %s, %s, %s, %s, 'Main Shelf', %s)""",
        (pid, shop["id"], qty, thresh, status, now_str),
    )
    return {
        "ok": True,
        "action": "created_new_product",
        "product_id": pid,
        "sku": sku,
        "product_name": product_name.title(),
        "shop_name": shop["name"],
        "added_quantity": qty,
        "new_quantity": qty,
        "stock_status": status,
    }


def tool_update_product_price(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    shop_ids = _admin_shop_ids(ctx)
    product_name = (args.get("product_name") or "").strip()
    try:
        new_price = float(args.get("new_price", 0))
    except (TypeError, ValueError):
        new_price = 0.0
    if not product_name or new_price <= 0:
        return {"ok": False, "error": "Valid product name and positive new price are required."}
    prod = _find_product_fuzzy(product_name, shop_ids=shop_ids)
    if not prod:
        return {"ok": False, "error": f"Product '{product_name}' not found in your catalog."}
    execute("UPDATE products SET selling_price = %s WHERE id = %s", (round(new_price, 2), prod["id"]))
    return {
        "ok": True,
        "product_id": prod["id"],
        "product_name": prod["name"],
        "previous_price": float(prod["selling_price"]),
        "new_price": round(new_price, 2),
    }


def tool_delete_product(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    shop_ids = _admin_shop_ids(ctx)
    product_name = (args.get("product_name") or "").strip()
    if not product_name:
        return {"ok": False, "error": "Product name is required."}
    prod = _find_product_fuzzy(product_name, shop_ids=shop_ids)
    if not prod:
        return {"ok": False, "error": f"Product '{product_name}' not found in your catalog."}
    execute("UPDATE products SET is_active = 0 WHERE id = %s", (prod["id"],))
    return {"ok": True, "product_id": prod["id"], "product_name": prod["name"], "status": "deactivated"}


def tool_get_restock_recommendations(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    shop_ids = _admin_shop_ids(ctx)
    p_cond, p_params = _in_clause("p.shop_id", shop_ids)
    rows = fetch_all(
        f"""SELECT p.id AS product_id, p.name, p.sku, s.name AS shop_name,
                  i.available_quantity, i.reorder_threshold, i.stock_status,
                  COALESCE(SUM(sl.quantity), 0) AS sold_units
           FROM products p
           JOIN inventory i ON i.product_id = p.id
           JOIN shops s ON s.id = p.shop_id
           LEFT JOIN sales sl ON sl.product_id = p.id
           WHERE p.is_active = 1 AND {p_cond}
           GROUP BY p.id, p.name, p.sku, s.name, i.available_quantity, i.reorder_threshold, i.stock_status
           ORDER BY sold_units DESC, i.available_quantity ASC""",
        p_params,
    )
    recs = []
    fast_moving = []
    slow_moving = []
    for r in rows:
        sold = int(r["sold_units"])
        qty = int(r["available_quantity"])
        thresh = int(r["reorder_threshold"])
        if sold >= 10:
            fast_moving.append({"product": r["name"], "sold_units": sold, "available": qty})
        elif sold <= 2:
            slow_moving.append({"product": r["name"], "sold_units": sold, "available": qty})
        if qty <= thresh:
            suggested_order = max(thresh * 2 - qty, sold * 2, 20)
            recs.append(
                {
                    "product_id": r["product_id"],
                    "product_name": r["name"],
                    "shop_name": r["shop_name"],
                    "available_quantity": qty,
                    "reorder_threshold": thresh,
                    "stock_status": r["stock_status"],
                    "recommended_restock_qty": int(suggested_order),
                }
            )
    return {"ok": True, "restock_needed": recs, "fast_moving": fast_moving[:5], "slow_moving": slow_moving[:5]}


def tool_list_orders(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    shop_ids = _admin_shop_ids(ctx)
    o_cond, o_params = _in_clause("o.shop_id", shop_ids)
    status = (args.get("status") or "").strip().lower()
    today_only = bool(args.get("today_only", False))
    sql = f"""SELECT o.id, o.order_number, o.status, o.subtotal, o.gst_amount, o.discount_amount, o.total_amount,
                    o.order_date, o.due_date, c.name AS customer_name, c.email AS customer_email, s.name AS shop_name
             FROM orders o
             JOIN customers c ON c.id = o.customer_id
             JOIN shops s ON s.id = o.shop_id
             WHERE {o_cond}"""
    params: list[Any] = list(o_params)
    if status:
        sql += " AND LOWER(o.status) = %s"
        params.append(status)
    if today_only:
        today_prefix = datetime.now().strftime("%Y-%m-%d") + "%"
        sql += " AND o.order_date LIKE %s"
        params.append(today_prefix)
    sql += " ORDER BY o.order_date DESC, o.id DESC LIMIT 30"
    orders = fetch_all(sql, tuple(params))
    return {"ok": True, "count": len(orders), "orders": orders}


def tool_update_order_status(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    shop_ids = _admin_shop_ids(ctx)
    o_cond, o_params = _in_clause("shop_id", shop_ids)
    order_id = args.get("order_id")
    new_status = (args.get("new_status") or "").strip().lower()
    if new_status not in ("pending", "confirmed", "completed", "cancelled"):
        return {"ok": False, "error": "Invalid order status. Use pending, confirmed, completed, or cancelled."}
    order = fetch_one(
        f"SELECT * FROM orders WHERE {o_cond} AND (id = %s OR LOWER(order_number) = LOWER(%s))",
        (*o_params, order_id or -1, str(order_id)),
    )
    if not order:
        return {"ok": False, "error": f"Order '{order_id}' not found."}
    execute("UPDATE orders SET status = %s WHERE id = %s", (new_status, order["id"]))

    if new_status == "completed":
        existing_sale = fetch_one("SELECT id FROM sales WHERE order_id = %s", (order["id"],))
        if not existing_sale:
            items = fetch_all(
                """SELECT oi.*, p.purchase_price FROM order_items oi
                   JOIN products p ON p.id = oi.product_id WHERE oi.order_id = %s""",
                (order["id"],),
            )
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            for it in items:
                rev = round(float(it["line_total"]) * (1 + float(it["gst_rate"]) / 100.0), 2)
                prof = round((float(it["unit_price"]) - float(it["purchase_price"])) * int(it["quantity"]), 2)
                execute_insert(
                    """INSERT INTO sales (order_id, shop_id, product_id, quantity, revenue, estimated_profit, sale_date)
                       VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                    (order["id"], order["shop_id"], it["product_id"], it["quantity"], rev, prof, now_str),
                )
    return {"ok": True, "order_id": order["id"], "order_number": order["order_number"], "new_status": new_status}


def tool_generate_invoice_for_order(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    shop_ids = _admin_shop_ids(ctx)
    o_cond, o_params = _in_clause("o.shop_id", shop_ids)
    order_ref = args.get("order_id")
    try:
        discount = max(0.0, float(args.get("discount_amount", 0.0) or 0.0))
    except (TypeError, ValueError):
        discount = 0.0

    order = fetch_one(
        f"""SELECT o.*, c.name AS customer_name, c.email AS customer_email,
                  s.name AS shop_name, s.address AS shop_address, s.gstin AS shop_gstin
           FROM orders o
           JOIN customers c ON c.id = o.customer_id
           JOIN shops s ON s.id = o.shop_id
           WHERE {o_cond} AND (o.id = %s OR LOWER(o.order_number) = LOWER(%s))""",
        (*o_params, order_ref if str(order_ref).isdigit() else -1, str(order_ref)),
    )
    if not order:
        return {"ok": False, "error": f"Order '{order_ref}' not found."}

    items = fetch_all(
        """SELECT oi.*, p.name AS product_name
           FROM order_items oi
           JOIN products p ON p.id = oi.product_id
           WHERE oi.order_id = %s""",
        (order["id"],),
    )
    if not items:
        return {"ok": False, "error": f"Order {order['order_number']} has no line items."}

    subtotal = round(sum(float(i["line_total"]) for i in items), 2)
    gst_amt = round(sum(float(i["line_total"]) * (float(i["gst_rate"]) / 100.0) for i in items), 2)
    final_discount = discount if discount > 0 else float(order["discount_amount"] or 0.0)
    total_amt = round(max(0.0, subtotal + gst_amt - final_discount), 2)

    existing_inv = fetch_one("SELECT * FROM invoices WHERE order_id = %s", (order["id"],))
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if existing_inv:
        inv_number = existing_inv["invoice_number"]
        execute(
            """UPDATE invoices SET subtotal = %s, gst_amount = %s, discount_amount = %s, total_amount = %s
               WHERE id = %s""",
            (subtotal, gst_amt, final_discount, total_amt, existing_inv["id"]),
        )
        inv_id = existing_inv["id"]
    else:
        inv_number = f"INV-{datetime.now().strftime('%Y')}-{int(order['id']):04d}"
        inv_id = execute_insert(
            """INSERT INTO invoices (invoice_number, order_id, customer_id, shop_id, subtotal, gst_amount, discount_amount, total_amount, status, issued_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'issued', %s)""",
            (inv_number, order["id"], order["customer_id"], order["shop_id"], subtotal, gst_amt, final_discount, total_amt, now_str),
        )

    inv_payload = {
        "invoice_number": inv_number,
        "order_number": order["order_number"],
        "issued_at": now_str,
        "customer_name": order["customer_name"],
        "customer_email": order["customer_email"],
        "shop_name": order["shop_name"],
        "shop_address": order["shop_address"],
        "shop_gstin": order["shop_gstin"] or "Unregistered MSME",
        "subtotal": subtotal,
        "gst_amount": gst_amt,
        "discount_amount": final_discount,
        "total_amount": total_amt,
        "status": "issued",
    }
    pdf_path = generate_invoice_pdf(inv_payload, items)
    execute("UPDATE invoices SET pdf_filename = %s WHERE id = %s", (pdf_path.name, inv_id))
    return {
        "ok": True,
        "invoice_id": inv_id,
        "invoice_number": inv_number,
        "order_id": order["id"],
        "order_number": order["order_number"],
        "subtotal": subtotal,
        "gst_amount": gst_amt,
        "discount_amount": final_discount,
        "total_amount": total_amt,
        "pdf_filename": pdf_path.name,
        "download_url": f"/api/files/invoices/{pdf_path.name}",
    }


def tool_generate_invoices_today(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    shop_ids = _admin_shop_ids(ctx)
    o_cond, o_params = _in_clause("o.shop_id", shop_ids)
    today_prefix = datetime.now().strftime("%Y-%m-%d") + "%"
    orders = fetch_all(
        f"""SELECT o.id FROM orders o
           WHERE {o_cond} AND o.status = 'completed' AND o.order_date LIKE %s
             AND o.id NOT IN (SELECT order_id FROM invoices)""",
        (*o_params, today_prefix),
    )
    if not orders:
        orders = fetch_all(
            f"SELECT o.id FROM orders o WHERE {o_cond} AND o.status = 'completed' AND o.id NOT IN (SELECT order_id FROM invoices)",
            o_params,
        )
    generated = []
    for o in orders:
        res = tool_generate_invoice_for_order(ctx, {"order_id": o["id"]})
        if res.get("ok"):
            generated.append(res)
    return {"ok": True, "generated_count": len(generated), "invoices": generated}


def tool_send_invoice_to_customer(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    shop_ids = _admin_shop_ids(ctx)
    i_cond, i_params = _in_clause("i.shop_id", shop_ids)
    order_ref = args.get("order_id") or 105
    inv = fetch_one(
        f"""SELECT i.*, c.name AS customer_name, c.email AS customer_email, o.order_number
           FROM invoices i
           JOIN customers c ON c.id = i.customer_id
           JOIN orders o ON o.id = i.order_id
           WHERE {i_cond} AND (i.order_id = %s OR LOWER(o.order_number) = LOWER(%s))""",
        (*i_params, order_ref if str(order_ref).isdigit() else -1, str(order_ref)),
    )
    if not inv:
        gen = tool_generate_invoice_for_order(ctx, {"order_id": order_ref})
        if not gen.get("ok"):
            return gen
        inv = fetch_one(
            """SELECT i.*, c.name AS customer_name, c.email AS customer_email, o.order_number
               FROM invoices i
               JOIN customers c ON c.id = i.customer_id
               JOIN orders o ON o.id = i.order_id
               WHERE i.id = %s""",
            (gen["invoice_id"],),
        )
    from config import Config
    pdf_path = Config.INVOICE_DIR / inv["pdf_filename"] if inv.get("pdf_filename") else None
    email_res = send_email(
        inv["customer_email"],
        f"Invoice {inv['invoice_number']} for {inv['order_number']}",
        f"Dear {inv['customer_name']},\n\nPlease find your invoice {inv['invoice_number']} for Rs. {float(inv['total_amount']):.2f}.\n\nThank you for supporting local MSME business!",
        attachment_path=pdf_path,
    )
    execute("UPDATE invoices SET shared_via = %s WHERE id = %s", ("email_demo" if email_res.get("demo_mode") else "email_smtp", inv["id"]))
    return {"ok": True, "invoice_number": inv["invoice_number"], "recipient": inv["customer_email"], "email_status": email_res}


def tool_get_pending_payments(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    shop_ids = _admin_shop_ids(ctx)
    o_cond, o_params = _in_clause("o.shop_id", shop_ids)
    rows = fetch_all(
        f"""SELECT p.id, p.transaction_ref, p.amount, p.payment_method, p.payment_status,
                  o.id AS order_id, o.order_number, o.order_date,
                  c.id AS customer_id, c.name AS customer_name, c.email AS customer_email, c.phone
           FROM payments p
           JOIN orders o ON o.id = p.order_id
           JOIN customers c ON c.id = p.customer_id
           WHERE {o_cond} AND p.payment_status IN ('pending', 'failed')
           ORDER BY o.order_date DESC""",
        o_params,
    )
    total_due = round(sum(float(r["amount"]) for r in rows), 2)
    return {"ok": True, "count": len(rows), "total_outstanding": total_due, "pending_payments": rows}


def tool_get_payment_summary(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    shop_ids = _admin_shop_ids(ctx)
    o_cond, o_params = _in_clause("o.shop_id", shop_ids)
    rows = fetch_all(
        f"""SELECT p.payment_status, COUNT(*) AS count, COALESCE(SUM(p.amount), 0) AS total_amount
           FROM payments p JOIN orders o ON o.id = p.order_id
           WHERE {o_cond}
           GROUP BY p.payment_status""",
        o_params,
    )
    return {"ok": True, "summary": rows}


def tool_send_payment_reminder(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    shop_ids = _admin_shop_ids(ctx)
    o_cond, o_params = _in_clause("o.shop_id", shop_ids)
    order_ref = args.get("order_id")
    if not order_ref:
        pending = fetch_one(
            f"SELECT p.order_id FROM payments p JOIN orders o ON o.id = p.order_id WHERE {o_cond} AND p.payment_status = 'pending' ORDER BY p.id DESC LIMIT 1",
            o_params,
        )
        if not pending:
            return {"ok": False, "error": "No pending payments found."}
        order_ref = pending["order_id"]
    row = fetch_one(
        f"""SELECT p.*, o.order_number, c.name AS customer_name, c.email AS customer_email
           FROM payments p
           JOIN orders o ON o.id = p.order_id
           JOIN customers c ON c.id = p.customer_id
           WHERE {o_cond} AND (p.order_id = %s OR LOWER(o.order_number) = LOWER(%s))""",
        (*o_params, order_ref if str(order_ref).isdigit() else -1, str(order_ref)),
    )
    if not row:
        return {"ok": False, "error": f"Payment record for order '{order_ref}' not found."}
    res = send_email(
        row["customer_email"],
        f"Payment Reminder for {row['order_number']}",
        f"Dear {row['customer_name']},\n\nThis is a friendly reminder for pending payment of Rs. {float(row['amount']):.2f} on order {row['order_number']}.",
    )
    return {"ok": True, "order_number": row["order_number"], "customer": row["customer_name"], "amount": float(row["amount"]), "email_status": res}


def tool_get_sales_analytics(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    shop_ids = _admin_shop_ids(ctx)
    s_cond, s_params = _in_clause("shop_id", shop_ids)
    sl_cond, sl_params = _in_clause("s.shop_id", shop_ids)
    period = (args.get("period") or "today").lower()
    now = datetime.now()
    today_str = now.strftime("%Y-%m-%d")
    week_ago = (now - timedelta(days=7)).strftime("%Y-%m-%d 00:00:00")
    month_ago = (now - timedelta(days=30)).strftime("%Y-%m-%d 00:00:00")
    prev_month_start = (now - timedelta(days=60)).strftime("%Y-%m-%d 00:00:00")

    today_row = fetch_one(
        f"SELECT COALESCE(SUM(quantity),0) AS units, COALESCE(SUM(revenue),0) AS rev, COALESCE(SUM(estimated_profit),0) AS prof FROM sales WHERE DATE(sale_date) = %s AND {s_cond}",
        (today_str, *s_params),
    ) or {"units": 0, "rev": 0, "prof": 0}
    week_row = fetch_one(
        f"SELECT COALESCE(SUM(quantity),0) AS units, COALESCE(SUM(revenue),0) AS rev, COALESCE(SUM(estimated_profit),0) AS prof FROM sales WHERE sale_date >= %s AND {s_cond}",
        (week_ago, *s_params),
    ) or {"units": 0, "rev": 0, "prof": 0}
    month_row = fetch_one(
        f"SELECT COALESCE(SUM(quantity),0) AS units, COALESCE(SUM(revenue),0) AS rev, COALESCE(SUM(estimated_profit),0) AS prof FROM sales WHERE sale_date >= %s AND {s_cond}",
        (month_ago, *s_params),
    ) or {"units": 0, "rev": 0, "prof": 0}
    prev_month_row = fetch_one(
        f"SELECT COALESCE(SUM(revenue),0) AS rev FROM sales WHERE sale_date >= %s AND sale_date < %s AND {s_cond}",
        (prev_month_start, month_ago, *s_params),
    ) or {"rev": 0}
    exp_row = fetch_one(f"SELECT COALESCE(SUM(amount),0) AS exp FROM expenses WHERE {s_cond}", s_params) or {"exp": 0}
    top_prods = fetch_all(
        f"""SELECT p.name, SUM(s.quantity) AS total_units, ROUND(SUM(s.revenue), 2) AS total_revenue
           FROM sales s JOIN products p ON p.id = s.product_id
           WHERE {sl_cond}
           GROUP BY p.id, p.name ORDER BY total_revenue DESC LIMIT 5""",
        sl_params,
    )

    return {
        "ok": True,
        "period": period,
        "today": {"units": int(today_row["units"]), "revenue": round(float(today_row["rev"]), 2), "profit": round(float(today_row["prof"]), 2)},
        "weekly": {"units": int(week_row["units"]), "revenue": round(float(week_row["rev"]), 2), "profit": round(float(week_row["prof"]), 2)},
        "monthly": {"units": int(month_row["units"]), "revenue": round(float(month_row["rev"]), 2), "gross_profit": round(float(month_row["prof"]), 2)},
        "previous_month_revenue": round(float(prev_month_row["rev"]), 2),
        "total_expenses": round(float(exp_row["exp"]), 2),
        "net_estimated_profit": round(float(month_row["prof"]) - float(exp_row["exp"]), 2),
        "top_products": top_prods,
    }


def tool_get_best_selling_products(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    shop_ids = _admin_shop_ids(ctx)
    sl_cond, sl_params = _in_clause("sl.shop_id", shop_ids)
    limit = int(args.get("limit") or 5)
    rows = fetch_all(
        f"""SELECT p.id, p.name, p.category, s.name AS shop_name,
                  SUM(sl.quantity) AS units_sold, ROUND(SUM(sl.revenue), 2) AS revenue
           FROM sales sl
           JOIN products p ON p.id = sl.product_id
           JOIN shops s ON s.id = sl.shop_id
           WHERE {sl_cond}
           GROUP BY p.id, p.name, p.category, s.name
           ORDER BY revenue DESC LIMIT %s""",
        (*sl_params, limit),
    )
    return {"ok": True, "best_selling": rows}


def tool_get_customer_insights(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    shop_ids = _admin_shop_ids(ctx)
    o_cond, o_params = _in_clause("o.shop_id", shop_ids)
    f_cond, f_params = _in_clause("shop_id", shop_ids)
    customers = fetch_all(
        f"""SELECT c.id, c.name, c.email, c.phone,
                  COUNT(DISTINCT o.id) AS total_orders,
                  COALESCE(SUM(o.total_amount), 0) AS total_spent
           FROM customers c
           JOIN orders o ON o.customer_id = c.id
           WHERE {o_cond}
           GROUP BY c.id, c.name, c.email, c.phone
           ORDER BY total_spent DESC""",
        o_params,
    )
    fb_summary = fetch_all(f"SELECT category, COUNT(*) AS count FROM feedback WHERE {f_cond} GROUP BY category", f_params)
    return {"ok": True, "customers": customers, "feedback_summary": fb_summary}


def tool_check_low_stock_alerts(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    shop_ids = _admin_shop_ids(ctx)
    i_cond, i_params = _in_clause("i.shop_id", shop_ids)
    low_items = fetch_all(
        f"""SELECT p.id, p.name, s.name AS shop_name, i.available_quantity, i.reorder_threshold, i.stock_status
           FROM inventory i
           JOIN products p ON p.id = i.product_id
           JOIN shops s ON s.id = i.shop_id
           WHERE p.is_active = 1 AND {i_cond} AND i.available_quantity <= i.reorder_threshold
           ORDER BY i.available_quantity ASC""",
        i_params,
    )
    created = 0
    for item in low_items:
        title = f"Low Stock Alert: {item['name']}"
        exists = fetch_one(
            "SELECT id FROM notifications WHERE target_role = 'admin' AND target_id = %s AND title = %s AND is_read = 0",
            (ctx.actor_id, title),
        )
        if not exists:
            execute_insert(
                """INSERT INTO notifications (target_role, target_id, notif_type, title, message, is_read)
                   VALUES ('admin', %s, 'low_stock', %s, %s, 0)""",
                (ctx.actor_id, title, f"Only {item['available_quantity']} left at {item['shop_name']} (threshold: {item['reorder_threshold']})."),
            )
            created += 1
    return {"ok": True, "low_stock_count": len(low_items), "new_alerts_created": created, "items": low_items}


def tool_generate_business_report(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    shop_ids = _admin_shop_ids(ctx)
    p_cond, p_params = _in_clause("p.shop_id", shop_ids)
    o_cond, o_params = _in_clause("o.shop_id", shop_ids)
    sl_cond, sl_params = _in_clause("sl.shop_id", shop_ids)
    report_type = (args.get("report_type") or "daily_sales").lower()
    fmt = (args.get("export_format") or "pdf").lower()
    today_str = datetime.now().strftime("%Y-%m-%d")

    if report_type == "inventory":
        title = "Inventory Stock Report"
        data = fetch_all(
            f"""SELECT p.sku, p.name, p.category, s.name AS shop, i.available_quantity, i.reorder_threshold, i.stock_status, p.selling_price
               FROM products p JOIN inventory i ON i.product_id = p.id JOIN shops s ON s.id = p.shop_id WHERE p.is_active = 1 AND {p_cond}""",
            p_params,
        )
        headers = ["SKU", "Product", "Category", "Shop", "Qty", "Threshold", "Status", "Price (Rs)"]
        rows = [[r["sku"], r["name"], r["category"], r["shop"], r["available_quantity"], r["reorder_threshold"], r["stock_status"], r["selling_price"]] for r in data]
        summary = [("Total Active Products", str(len(rows))), ("Low/Out of Stock", str(sum(1 for r in data if r["stock_status"] != "in_stock")))]
    elif report_type == "payments":
        title = "Payment Collection Report"
        data = fetch_all(
            f"""SELECT p.transaction_ref, o.order_number, c.name AS customer, p.amount, p.payment_method, p.payment_status
               FROM payments p JOIN orders o ON o.id = p.order_id JOIN customers c ON c.id = p.customer_id
               WHERE {o_cond}""",
            o_params,
        )
        headers = ["Txn Ref", "Order", "Customer", "Amount (Rs)", "Method", "Status"]
        rows = [[r["transaction_ref"], r["order_number"], r["customer"], r["amount"], r["payment_method"], r["payment_status"]] for r in data]
        summary = [("Total Transactions", str(len(rows))), ("Paid Volume", f"Rs. {sum(float(r['amount']) for r in data if r['payment_status']=='paid'):.2f}")]
    elif report_type == "orders":
        title = "Orders Summary Report"
        data = fetch_all(
            f"""SELECT o.order_number, c.name AS customer, s.name AS shop, o.status, o.total_amount, o.order_date
               FROM orders o JOIN customers c ON c.id = o.customer_id JOIN shops s ON s.id = o.shop_id WHERE {o_cond} ORDER BY o.order_date DESC""",
            o_params,
        )
        headers = ["Order #", "Customer", "Shop", "Status", "Total (Rs)", "Date"]
        rows = [[r["order_number"], r["customer"], r["shop"], r["status"], r["total_amount"], str(r["order_date"])[:19]] for r in data]
        summary = [("Total Orders", str(len(rows)))]
    elif report_type == "customers":
        title = "Customer Insights Report"
        data = fetch_all(
            f"""SELECT c.name, c.email, c.phone, COUNT(o.id) AS orders_count, COALESCE(SUM(o.total_amount),0) AS total_spent
               FROM customers c JOIN orders o ON o.customer_id = c.id WHERE {o_cond} GROUP BY c.id, c.name, c.email, c.phone""",
            o_params,
        )
        headers = ["Name", "Email", "Phone", "Orders", "Total Spent (Rs)"]
        rows = [[r["name"], r["email"], r["phone"], r["orders_count"], round(float(r["total_spent"]), 2)] for r in data]
        summary = [("Total Customers", str(len(rows)))]
    else:
        title = "Daily Sales Report" if "daily" in report_type else ("Weekly Business Report" if "week" in report_type else "Monthly Turnover Report")
        where_clause = f"WHERE {sl_cond} AND DATE(sl.sale_date) = %s" if "daily" in report_type else f"WHERE {sl_cond}"
        params = (*sl_params, today_str) if "daily" in report_type else sl_params
        data = fetch_all(
            f"""SELECT o.order_number, p.name AS product, s.name AS shop, sl.quantity, sl.revenue, sl.estimated_profit, sl.sale_date
                FROM sales sl
                JOIN orders o ON o.id = sl.order_id
                JOIN products p ON p.id = sl.product_id
                JOIN shops s ON s.id = sl.shop_id
                {where_clause}
                ORDER BY sl.sale_date DESC""",
            params,
        )
        headers = ["Order #", "Product", "Shop", "Qty", "Revenue (Rs)", "Est. Profit (Rs)", "Date"]
        rows = [[r["order_number"], r["product"], r["shop"], r["quantity"], r["revenue"], r["estimated_profit"], str(r["sale_date"])[:19]] for r in data]
        tot_rev = sum(float(r["revenue"]) for r in data)
        tot_prof = sum(float(r["estimated_profit"]) for r in data)
        summary = [("Report Scope", title), ("Transactions", str(len(rows))), ("Total Revenue", f"Rs. {tot_rev:.2f}"), ("Estimated Profit", f"Rs. {tot_prof:.2f}")]

    if fmt == "excel":
        out_path = generate_report_excel(title, headers, rows)
    else:
        out_path = generate_report_pdf(title, summary, headers, rows)

    return {
        "ok": True,
        "report_title": title,
        "format": fmt,
        "row_count": len(rows),
        "filename": out_path.name,
        "download_url": f"/api/files/reports/{out_path.name}",
    }


# ---------------------------------------------------------------------------
# Customer & Shared Tools (strictly scoped)
# ---------------------------------------------------------------------------

def tool_search_products_nearby(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    query = (args.get("query") or "").strip()
    user_lat = float(args.get("user_lat") or 12.9716)
    user_lng = float(args.get("user_lng") or 77.5946)
    min_qty = int(args.get("min_qty") or 1)

    rows = fetch_all(
        """SELECT p.id AS product_id, p.sku, p.name AS product_name, p.category, p.selling_price, p.gst_rate, p.unit,
                  i.available_quantity, i.stock_status,
                  s.id AS shop_id, s.name AS shop_name, s.address, s.latitude, s.longitude, s.avg_rating, s.opening_hours, s.is_verified_inventory,
                  COALESCE((SELECT ROUND(AVG(r.rating_value), 1) FROM ratings r WHERE r.product_id = p.id), s.avg_rating) AS product_rating
           FROM products p
           JOIN inventory i ON i.product_id = p.id
           JOIN shops s ON s.id = p.shop_id
           WHERE p.is_active = 1 AND LOWER(p.name) LIKE LOWER(%s)""",
        (f"%{query}%",),
    )

    available = []
    unavailable = []
    for r in rows:
        dist = haversine_km(user_lat, user_lng, float(r["latitude"]), float(r["longitude"]))
        entry = {
            "product_id": r["product_id"],
            "product_name": r["product_name"],
            "category": r["category"],
            "price": float(r["selling_price"]),
            "gst_rate": float(r["gst_rate"]),
            "unit": r["unit"],
            "available_quantity": int(r["available_quantity"]),
            "stock_status": r["stock_status"],
            "shop_id": r["shop_id"],
            "shop_name": r["shop_name"],
            "shop_address": r["address"],
            "latitude": float(r["latitude"]),
            "longitude": float(r["longitude"]),
            "distance_km": dist,
            "product_rating": float(r["product_rating"]),
            "opening_hours": r["opening_hours"],
            "is_verified_inventory": True,
        }
        if int(r["available_quantity"]) >= min_qty:
            available.append(entry)
        else:
            unavailable.append(entry)

    available.sort(key=lambda x: x["distance_km"])
    nearest = available[0] if available else None

    alternatives = []
    if not available:
        alt_rows = fetch_all(
            """SELECT p.id AS product_id, p.name AS product_name, p.category, p.selling_price, i.available_quantity,
                      s.id AS shop_id, s.name AS shop_name, s.address, s.latitude, s.longitude
               FROM products p JOIN inventory i ON i.product_id = p.id JOIN shops s ON s.id = p.shop_id
               WHERE p.is_active = 1 AND i.available_quantity > 0 LIMIT 4"""
        )
        for ar in alt_rows:
            ar["distance_km"] = haversine_km(user_lat, user_lng, float(ar["latitude"]), float(ar["longitude"]))
            ar["is_verified_inventory"] = True
            alternatives.append(ar)

    return {
        "ok": True,
        "query": query,
        "nearest_available_shop": nearest,
        "results": available,
        "out_of_stock_matches": unavailable,
        "alternatives": alternatives,
    }


def tool_find_nearby_shops(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    category = (args.get("category") or "").strip()
    user_lat = float(args.get("user_lat") or 12.9716)
    user_lng = float(args.get("user_lng") or 77.5946)

    sql = "SELECT * FROM shops WHERE 1=1"
    params: list[Any] = []
    if category:
        sql += " AND LOWER(category) LIKE LOWER(%s)"
        params.append(f"%{category}%")
    shops = fetch_all(sql, tuple(params))
    registered = []
    for s in shops:
        prods = fetch_all(
            """SELECT p.id, p.name, p.selling_price, i.available_quantity, i.stock_status
               FROM products p JOIN inventory i ON i.product_id = p.id
               WHERE p.shop_id = %s AND p.is_active = 1""",
            (s["id"],),
        )
        registered.append(
            {
                "shop_id": s["id"],
                "name": s["name"],
                "category": s["category"],
                "address": s["address"],
                "latitude": float(s["latitude"]),
                "longitude": float(s["longitude"]),
                "distance_km": haversine_km(user_lat, user_lng, float(s["latitude"]), float(s["longitude"])),
                "avg_rating": float(s["avg_rating"]),
                "opening_hours": s["opening_hours"],
                "is_verified_inventory": True,
                "inventory_source": "Verified Platform Shop Inventory",
                "available_products": prods,
            }
        )
    registered.sort(key=lambda x: x["distance_km"])
    external = fetch_external_nearby_places(user_lat, user_lng, keyword=category or "shop")
    return {
        "ok": True,
        "registered_shops": registered,
        "external_map_listings": external.get("places", []),
        "map_demo_mode": external.get("demo_mode", True),
    }


def tool_create_customer_booking(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    if not ctx.customer_id:
        return {"ok": False, "error": "Customer profile required to create a booking."}
    product_name = (args.get("product_name") or "").strip()
    try:
        qty = int(args.get("quantity") or 1)
    except (TypeError, ValueError):
        qty = 1
    if not product_name or qty <= 0:
        return {"ok": False, "error": "Please provide a valid product name and positive quantity."}

    shop_name = (args.get("shop_name") or "").strip()
    user_lat = float(args.get("user_lat") or 12.9716)
    user_lng = float(args.get("user_lng") or 77.5946)

    sql = """SELECT p.*, i.available_quantity, i.reorder_threshold, s.name AS shop_name, s.address, s.latitude, s.longitude
             FROM products p
             JOIN inventory i ON i.product_id = p.id
             JOIN shops s ON s.id = p.shop_id
             WHERE p.is_active = 1 AND LOWER(p.name) LIKE LOWER(%s)"""
    params: list[Any] = [f"%{product_name}%"]
    if shop_name:
        sql += " AND LOWER(s.name) LIKE LOWER(%s)"
        params.append(f"%{shop_name}%")
    candidates = fetch_all(sql, tuple(params))
    if not candidates:
        return {"ok": False, "error": f"No registered shop found selling '{product_name}'."}

    for c in candidates:
        c["distance_km"] = haversine_km(user_lat, user_lng, float(c["latitude"]), float(c["longitude"]))
    candidates.sort(key=lambda x: x["distance_km"])

    chosen = next((c for c in candidates if int(c["available_quantity"]) >= qty), None)
    if not chosen:
        best_avail = max(candidates, key=lambda x: int(x["available_quantity"]))
        return {
            "ok": False,
            "error": f"Insufficient stock for {qty} units of {best_avail['name']}. Max available at {best_avail['shop_name']} is {best_avail['available_quantity']}.",
        }

    new_qty = int(chosen["available_quantity"]) - qty
    new_status = _compute_stock_status(new_qty, int(chosen["reorder_threshold"]))
    execute("UPDATE inventory SET available_quantity = %s, stock_status = %s WHERE product_id = %s", (new_qty, new_status, chosen["id"]))

    booking_code = f"BKG-{secrets.randbelow(9000) + 1000}"
    total_price = round(float(chosen["selling_price"]) * qty, 2)
    pickup_dt = (datetime.now() + timedelta(hours=3)).strftime("%Y-%m-%d %H:%M:%S")
    bkg_id = execute_insert(
        """INSERT INTO bookings (booking_code, customer_id, shop_id, product_id, quantity, total_price, status, pickup_date, notes)
           VALUES (%s, %s, %s, %s, %s, %s, 'reserved', %s, %s)""",
        (booking_code, ctx.customer_id, chosen["shop_id"], chosen["id"], qty, total_price, pickup_dt, "Reserved via Customer AI Assistant"),
    )

    # Also notify admin if stock dropped to low/out
    if new_status in ("low_stock", "out_of_stock"):
        execute_insert(
            """INSERT INTO notifications (target_role, target_id, notif_type, title, message, is_read)
               VALUES ('admin', NULL, 'low_stock', %s, %s, 0)""",
            (f"Low Stock Alert: {chosen['name']}", f"Stock dropped to {new_qty} at {chosen['shop_name']} after booking {booking_code}."),
        )

    return {
        "ok": True,
        "booking_id": bkg_id,
        "booking_code": booking_code,
        "product_name": chosen["name"],
        "quantity": qty,
        "shop_name": chosen["shop_name"],
        "shop_address": chosen["address"],
        "distance_km": chosen["distance_km"],
        "total_price": total_price,
        "status": "reserved",
        "pickup_by": pickup_dt,
    }


def tool_get_my_orders_and_bookings(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    if not ctx.customer_id:
        return {"ok": False, "error": "Customer profile required."}
    orders = fetch_all(
        """SELECT o.id, o.order_number, o.status, o.total_amount, o.order_date, s.name AS shop_name
           FROM orders o JOIN shops s ON s.id = o.shop_id
           WHERE o.customer_id = %s ORDER BY o.order_date DESC""",
        (ctx.customer_id,),
    )
    bookings = fetch_all(
        """SELECT b.id, b.booking_code, b.quantity, b.total_price, b.status, b.pickup_date,
                  p.name AS product_name, s.name AS shop_name
           FROM bookings b
           JOIN products p ON p.id = b.product_id
           JOIN shops s ON s.id = b.shop_id
           WHERE b.customer_id = %s ORDER BY b.created_at DESC""",
        (ctx.customer_id,),
    )
    return {"ok": True, "orders": orders, "bookings": bookings}


def tool_cancel_my_booking(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    if not ctx.customer_id:
        return {"ok": False, "error": "Customer profile required."}
    code = (args.get("booking_code") or "").strip()
    bkg = fetch_one("SELECT * FROM bookings WHERE booking_code = %s AND customer_id = %s", (code, ctx.customer_id))
    if not bkg:
        return {"ok": False, "error": f"Booking '{code}' not found for your account."}
    if bkg["status"] not in ("reserved", "confirmed"):
        return {"ok": False, "error": f"Booking {code} cannot be cancelled (status: {bkg['status']})."}
    execute("UPDATE bookings SET status = 'cancelled' WHERE id = %s", (bkg["id"],))
    execute(
        "UPDATE inventory SET available_quantity = available_quantity + %s, stock_status = 'in_stock' WHERE product_id = %s",
        (bkg["quantity"], bkg["product_id"]),
    )
    return {"ok": True, "booking_code": code, "status": "cancelled"}


def tool_get_my_payment_status(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    if not ctx.customer_id:
        return {"ok": False, "error": "Customer profile required."}
    rows = fetch_all(
        """SELECT p.transaction_ref, p.amount, p.payment_method, p.payment_status, p.payment_date, o.order_number
           FROM payments p JOIN orders o ON o.id = p.order_id
           WHERE p.customer_id = %s ORDER BY p.created_at DESC""",
        (ctx.customer_id,),
    )
    return {"ok": True, "payments": rows}


def tool_submit_customer_feedback(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    if not ctx.customer_id:
        return {"ok": False, "error": "Customer profile required."}
    message = (args.get("message") or "").strip()
    if not message:
        return {"ok": False, "error": "Feedback message is required."}
    low = message.lower()
    if any(w in low for w in ("bad", "broken", "delay", "rude", "wrong", "complaint", "issue", "problem", "damaged")):
        category = args.get("category") or "complaint"
        sentiment = "negative"
    elif any(w in low for w in ("suggest", "please add", "should", "improve", "request")):
        category = args.get("category") or "suggestion"
        sentiment = "neutral"
    else:
        category = args.get("category") or "positive"
        sentiment = "positive"

    shop = fetch_one("SELECT id FROM shops ORDER BY id ASC LIMIT 1")
    fb_id = execute_insert(
        """INSERT INTO feedback (customer_id, shop_id, category, subject, message, ai_sentiment, status)
           VALUES (%s, %s, %s, %s, %s, %s, 'open')""",
        (ctx.customer_id, shop["id"] if shop else None, category, "Assistant Feedback", message, sentiment),
    )
    return {"ok": True, "feedback_id": fb_id, "categorized_as": category, "ai_sentiment": sentiment}


def tool_list_notifications(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    rows = fetch_all(
        """SELECT id, notif_type, title, message, is_read, created_at
           FROM notifications
           WHERE target_role = %s AND (target_id IS NULL OR target_id = %s)
           ORDER BY created_at DESC LIMIT 15""",
        (ctx.actor_role, ctx.actor_id),
    )
    return {"ok": True, "notifications": rows}


# ---------------------------------------------------------------------------
# Tool Registry
# ---------------------------------------------------------------------------

TOOL_SPECS: dict[str, ToolSpec] = {
    "get_business_overview": ToolSpec(
        name="get_business_overview",
        agent_name="BusinessOperationsAgent",
        description="Get real-time business KPI overview (products, stock, orders, revenue, turnover, alerts).",
        allowed_roles=("admin",),
        requires_confirmation=False,
        parameters={"type": "object", "properties": {}},
        handler=tool_get_business_overview,
    ),
    "get_inventory_status": ToolSpec(
        name="get_inventory_status",
        agent_name="InventoryAgent",
        description="Inspect current inventory quantities, prices, and low/out-of-stock status.",
        allowed_roles=("admin",),
        requires_confirmation=False,
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Optional product name, category, or SKU filter"},
                "low_stock_only": {"type": "boolean", "description": "Only return low-stock or out-of-stock products"},
            },
        },
        handler=tool_get_inventory_status,
    ),
    "add_stock": ToolSpec(
        name="add_stock",
        agent_name="InventoryAgent",
        description="Add received stock quantity to a product in inventory (or create product if new).",
        allowed_roles=("admin",),
        requires_confirmation=False,
        parameters={
            "type": "object",
            "properties": {
                "product_name": {"type": "string"},
                "quantity": {"type": "integer"},
            },
            "required": ["product_name", "quantity"],
        },
        handler=tool_add_stock,
    ),
    "update_product_price": ToolSpec(
        name="update_product_price",
        agent_name="InventoryAgent",
        description="Update the selling price of an existing product. Requires admin confirmation.",
        allowed_roles=("admin",),
        requires_confirmation=True,
        parameters={
            "type": "object",
            "properties": {
                "product_name": {"type": "string"},
                "new_price": {"type": "number"},
            },
            "required": ["product_name", "new_price"],
        },
        handler=tool_update_product_price,
    ),
    "delete_product": ToolSpec(
        name="delete_product",
        agent_name="InventoryAgent",
        description="Deactivate/delete a product from active inventory. Requires admin confirmation.",
        allowed_roles=("admin",),
        requires_confirmation=True,
        parameters={
            "type": "object",
            "properties": {"product_name": {"type": "string"}},
            "required": ["product_name"],
        },
        handler=tool_delete_product,
    ),
    "get_restock_recommendations": ToolSpec(
        name="get_restock_recommendations",
        agent_name="InventoryAgent",
        description="Recommend restocking quantities and identify fast-moving and slow-moving products.",
        allowed_roles=("admin",),
        requires_confirmation=False,
        parameters={"type": "object", "properties": {}},
        handler=tool_get_restock_recommendations,
    ),
    "list_orders": ToolSpec(
        name="list_orders",
        agent_name="OrderAgent",
        description="List customer orders filtered optionally by status or today's date.",
        allowed_roles=("admin",),
        requires_confirmation=False,
        parameters={
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "today_only": {"type": "boolean"},
            },
        },
        handler=tool_list_orders,
    ),
    "update_order_status": ToolSpec(
        name="update_order_status",
        agent_name="OrderAgent",
        description="Update an order's status (pending, confirmed, completed, cancelled).",
        allowed_roles=("admin",),
        requires_confirmation=False,
        parameters={
            "type": "object",
            "properties": {
                "order_id": {"type": "string"},
                "new_status": {"type": "string"},
            },
            "required": ["order_id", "new_status"],
        },
        handler=tool_update_order_status,
    ),
    "generate_invoice_for_order": ToolSpec(
        name="generate_invoice_for_order",
        agent_name="BillingAgent",
        description="Retrieve order details, calculate subtotal/GST/discount/final total, and generate downloadable PDF invoice.",
        allowed_roles=("admin",),
        requires_confirmation=False,
        parameters={
            "type": "object",
            "properties": {
                "order_id": {"type": "string"},
                "discount_amount": {"type": "number"},
            },
            "required": ["order_id"],
        },
        handler=tool_generate_invoice_for_order,
    ),
    "generate_invoices_today": ToolSpec(
        name="generate_invoices_today",
        agent_name="BillingAgent",
        description="Generate PDF invoices for today's completed orders.",
        allowed_roles=("admin",),
        requires_confirmation=False,
        parameters={"type": "object", "properties": {}},
        handler=tool_generate_invoices_today,
    ),
    "send_invoice_to_customer": ToolSpec(
        name="send_invoice_to_customer",
        agent_name="BillingAgent",
        description="Send generated invoice to customer email. Requires admin confirmation.",
        allowed_roles=("admin",),
        requires_confirmation=True,
        parameters={
            "type": "object",
            "properties": {"order_id": {"type": "string"}},
            "required": ["order_id"],
        },
        handler=tool_send_invoice_to_customer,
    ),
    "get_pending_payments": ToolSpec(
        name="get_pending_payments",
        agent_name="PaymentAgent",
        description="Find customers with pending or failed payments and calculate total outstanding amount.",
        allowed_roles=("admin",),
        requires_confirmation=False,
        parameters={"type": "object", "properties": {}},
        handler=tool_get_pending_payments,
    ),
    "get_payment_summary": ToolSpec(
        name="get_payment_summary",
        agent_name="PaymentAgent",
        description="Summarize paid, pending, and failed payment counts and totals.",
        allowed_roles=("admin",),
        requires_confirmation=False,
        parameters={"type": "object", "properties": {}},
        handler=tool_get_payment_summary,
    ),
    "send_payment_reminder": ToolSpec(
        name="send_payment_reminder",
        agent_name="NotificationAgent",
        description="Send external email payment reminder to customer. Requires admin confirmation.",
        allowed_roles=("admin",),
        requires_confirmation=True,
        parameters={
            "type": "object",
            "properties": {"order_id": {"type": "string"}},
        },
        handler=tool_send_payment_reminder,
    ),
    "get_sales_analytics": ToolSpec(
        name="get_sales_analytics",
        agent_name="SalesAnalyticsAgent",
        description="Calculate today's sales, weekly/monthly turnover, expenses, and estimated profit.",
        allowed_roles=("admin",),
        requires_confirmation=False,
        parameters={
            "type": "object",
            "properties": {"period": {"type": "string"}},
        },
        handler=tool_get_sales_analytics,
    ),
    "get_best_selling_products": ToolSpec(
        name="get_best_selling_products",
        agent_name="SalesAnalyticsAgent",
        description="List best-selling products by revenue and units sold.",
        allowed_roles=("admin",),
        requires_confirmation=False,
        parameters={
            "type": "object",
            "properties": {"limit": {"type": "integer"}},
        },
        handler=tool_get_best_selling_products,
    ),
    "get_customer_insights": ToolSpec(
        name="get_customer_insights",
        agent_name="CustomerSupportAgent",
        description="Summarize customer purchase patterns and feedback categories.",
        allowed_roles=("admin",),
        requires_confirmation=False,
        parameters={"type": "object", "properties": {}},
        handler=tool_get_customer_insights,
    ),
    "check_low_stock_alerts": ToolSpec(
        name="check_low_stock_alerts",
        agent_name="NotificationAgent",
        description="Check products at or below reorder threshold and generate admin low-stock notifications.",
        allowed_roles=("admin",),
        requires_confirmation=False,
        parameters={"type": "object", "properties": {}},
        handler=tool_check_low_stock_alerts,
    ),
    "generate_business_report": ToolSpec(
        name="generate_business_report",
        agent_name="ReportGenerationAgent",
        description="Create downloadable PDF or Excel report (daily_sales, weekly_business, monthly_turnover, inventory, orders, payments, customers).",
        allowed_roles=("admin",),
        requires_confirmation=False,
        parameters={
            "type": "object",
            "properties": {
                "report_type": {"type": "string"},
                "export_format": {"type": "string"},
            },
        },
        handler=tool_generate_business_report,
    ),
    "list_notifications": ToolSpec(
        name="list_notifications",
        agent_name="NotificationAgent",
        description="Fetch recent notifications for the current user role.",
        allowed_roles=("admin", "customer"),
        requires_confirmation=False,
        parameters={"type": "object", "properties": {}},
        handler=tool_list_notifications,
    ),
    "search_products_nearby": ToolSpec(
        name="search_products_nearby",
        agent_name="ShopDiscoveryAgent",
        description="Search registered shops for a product, check live stock & price, and rank by distance.",
        allowed_roles=("customer", "admin"),
        requires_confirmation=False,
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "user_lat": {"type": "number"},
                "user_lng": {"type": "number"},
                "min_qty": {"type": "integer"},
            },
            "required": ["query"],
        },
        handler=tool_search_products_nearby,
    ),
    "find_nearby_shops": ToolSpec(
        name="find_nearby_shops",
        agent_name="ShopDiscoveryAgent",
        description="Find registered platform shops with verified inventory and external map listings nearby.",
        allowed_roles=("customer", "admin"),
        requires_confirmation=False,
        parameters={
            "type": "object",
            "properties": {
                "category": {"type": "string"},
                "user_lat": {"type": "number"},
                "user_lng": {"type": "number"},
            },
        },
        handler=tool_find_nearby_shops,
    ),
    "create_customer_booking": ToolSpec(
        name="create_customer_booking",
        agent_name="OrderAgent",
        description="Check live stock at nearby registered shops and reserve/book product quantity for pickup.",
        allowed_roles=("customer",),
        requires_confirmation=False,
        parameters={
            "type": "object",
            "properties": {
                "product_name": {"type": "string"},
                "quantity": {"type": "integer"},
                "shop_name": {"type": "string"},
                "user_lat": {"type": "number"},
                "user_lng": {"type": "number"},
            },
            "required": ["product_name", "quantity"],
        },
        handler=tool_create_customer_booking,
    ),
    "get_my_orders_and_bookings": ToolSpec(
        name="get_my_orders_and_bookings",
        agent_name="OrderAgent",
        description="Retrieve the logged-in customer's own orders and pickup bookings.",
        allowed_roles=("customer",),
        requires_confirmation=False,
        parameters={"type": "object", "properties": {}},
        handler=tool_get_my_orders_and_bookings,
    ),
    "cancel_my_booking": ToolSpec(
        name="cancel_my_booking",
        agent_name="OrderAgent",
        description="Cancel an eligible reservation belonging to the logged-in customer.",
        allowed_roles=("customer",),
        requires_confirmation=False,
        parameters={
            "type": "object",
            "properties": {"booking_code": {"type": "string"}},
            "required": ["booking_code"],
        },
        handler=tool_cancel_my_booking,
    ),
    "get_my_payment_status": ToolSpec(
        name="get_my_payment_status",
        agent_name="PaymentAgent",
        description="Check payment status and transaction history for the logged-in customer.",
        allowed_roles=("customer",),
        requires_confirmation=False,
        parameters={"type": "object", "properties": {}},
        handler=tool_get_my_payment_status,
    ),
    "submit_customer_feedback": ToolSpec(
        name="submit_customer_feedback",
        agent_name="CustomerSupportAgent",
        description="Submit customer feedback or complaint with automatic AI categorization.",
        allowed_roles=("customer",),
        requires_confirmation=False,
        parameters={
            "type": "object",
            "properties": {
                "message": {"type": "string"},
                "category": {"type": "string"},
            },
            "required": ["message"],
        },
        handler=tool_submit_customer_feedback,
    ),
    "print_business_document": ToolSpec(
        name="print_business_document",
        agent_name="PrintingAgent",
        description="Generate a print-ready preview for a bill, GST invoice, payment receipt, inventory sheet, price list, order, booking, or sales report and send it to the configured printer after admin confirmation.",
        allowed_roles=("admin",),
        requires_confirmation=True,
        parameters={
            "type": "object",
            "properties": {
                "document_type": {"type": "string"},
                "reference_id": {"type": "string"},
            },
            "required": ["document_type"],
        },
        handler=lambda ctx, args: _handle_print_business_document(ctx, args),
    ),
    "get_print_history": ToolSpec(
        name="get_print_history",
        agent_name="PrintingAgent",
        description="Retrieve recent print jobs from print_jobs history.",
        allowed_roles=("admin",),
        requires_confirmation=False,
        parameters={"type": "object", "properties": {}},
        handler=lambda ctx, args: _handle_get_print_history(ctx, args),
    ),
}


def _handle_print_business_document(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    from database.init_db import ensure_printing_tables
    from integrations.printing_service import build_print_document, submit_to_os_printer

    ensure_printing_tables()
    admin = fetch_one("SELECT id, username FROM admins WHERE id = %s", (ctx.actor_id,)) or {"id": ctx.actor_id, "username": "Admin"}
    saved = fetch_one("SELECT * FROM printer_settings WHERE admin_id = %s", (ctx.actor_id,)) or {
        "selected_printer": "browser_native",
        "printer_channel": "browser_print",
        "paper_size": "A4",
        "orientation": "portrait",
        "copies": 1,
        "color_mode": "color",
        "margins_mm": 12,
    }
    doc_res = build_print_document(
        doc_type=args.get("document_type", "gst_invoice"),
        admin_id=ctx.actor_id,
        reference_id=args.get("reference_id"),
        settings=saved,
    )
    if not doc_res.get("ok"):
        return doc_res

    channel = saved.get("printer_channel", "browser_print")
    selected_printer = saved.get("selected_printer", "browser_native")

    if channel == "os_spooler":
        spool = submit_to_os_printer(selected_printer, doc_res, saved)
        status = spool.get("status", "failed")
        detail = spool.get("message") or spool.get("error") or "OS print attempt"
        ok_flag = bool(spool.get("ok"))
    elif channel == "qz_tray":
        status = "qz_tray_ready"
        detail = f"Prepared print payload for QZ Tray printer '{selected_printer}'."
        ok_flag = True
    else:
        status = "browser_dialog_opened"
        detail = "Print-ready document sent to browser print dialog (window.print). Physical completion depends on your OS/browser dialog."
        ok_flag = True

    job_id = execute_insert(
        """INSERT INTO print_jobs
           (document_name, document_type, reference_id, copies, paper_size, orientation, color_mode, margins_mm,
            selected_printer, printer_channel, requested_by_admin_id, requested_by_name, status, status_detail)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (
            doc_res["document_name"][:180],
            doc_res["document_type"][:60],
            str(doc_res.get("reference_id", ""))[:64],
            int(saved.get("copies", 1) or 1),
            str(saved.get("paper_size", "A4")),
            str(saved.get("orientation", "portrait")),
            str(saved.get("color_mode", "color")),
            int(saved.get("margins_mm", 12) or 12),
            selected_printer[:150],
            channel[:40],
            ctx.actor_id,
            str(admin["username"])[:100],
            status,
            detail,
        ),
    )
    return {
        "ok": ok_flag,
        "job_id": job_id,
        "document_name": doc_res["document_name"],
        "document_type": doc_res["document_type"],
        "selected_printer": selected_printer,
        "printer_channel": channel,
        "status": status,
        "message": detail,
        "trigger_browser_print": channel == "browser_print",
        "print_html": doc_res["print_html"],
    }


def _handle_get_print_history(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    from database.init_db import ensure_printing_tables

    ensure_printing_tables()
    rows = fetch_all("SELECT * FROM print_jobs ORDER BY id DESC LIMIT 20")
    return {"ok": True, "count": len(rows), "history": rows}


def get_tools_for_role(role: str) -> list[ToolSpec]:
    return [spec for spec in TOOL_SPECS.values() if role in spec.allowed_roles]


def execute_tool_securely(
    tool_name: str,
    ctx: ToolContext,
    args: dict[str, Any],
    agent_override: str | None = None,
) -> dict[str, Any]:
    """Execute a backend tool with RBAC check, confirmation gating, and DB audit logging."""
    t0 = time.perf_counter()
    spec = TOOL_SPECS.get(tool_name)
    if not spec:
        return {"ok": False, "error": f"Unknown tool '{tool_name}'."}

    if ctx.actor_role not in spec.allowed_roles:
        _log_execution(ctx, agent_override or spec.agent_name, tool_name, args, "denied", "RBAC permission denied", False, False, t0)
        return {"ok": False, "error": "Unauthorized: your role cannot execute this operation."}

    if spec.requires_confirmation and not ctx.confirmed:
        token = f"ACT-{secrets.token_hex(6).upper()}"
        expires = (datetime.now() + timedelta(minutes=15)).strftime("%Y-%m-%d %H:%M:%S")
        summary = _build_confirmation_summary(tool_name, args)
        preview_payload: dict[str, Any] = {}
        if tool_name == "print_business_document":
            from database.init_db import ensure_printing_tables
            from integrations.printing_service import build_print_document

            ensure_printing_tables()
            saved = fetch_one("SELECT * FROM printer_settings WHERE admin_id = %s", (ctx.actor_id,)) or {
                "selected_printer": "browser_native",
                "printer_channel": "browser_print",
                "paper_size": "A4",
                "orientation": "portrait",
                "copies": 1,
                "color_mode": "color",
                "margins_mm": 12,
            }
            doc_prev = build_print_document(
                doc_type=args.get("document_type", "gst_invoice"),
                admin_id=ctx.actor_id,
                reference_id=args.get("reference_id"),
                settings=saved,
            )
            if not doc_prev.get("ok"):
                return doc_prev
            summary = f"Print '{doc_prev['document_name']}' via {saved.get('selected_printer', 'browser_native')} ({saved.get('paper_size', 'A4')}, {saved.get('copies', 1)} copy)"
            preview_payload = {
                "document_name": doc_prev["document_name"],
                "document_type": doc_prev["document_type"],
                "preview_html": doc_prev["print_html"],
                "selected_printer": saved.get("selected_printer", "browser_native"),
                "printer_channel": saved.get("printer_channel", "browser_print"),
            }
        if ctx.actor_role == "admin":
            execute_insert(
                """INSERT INTO pending_confirmations (action_token, admin_id, agent_name, tool_name, params_json, summary, status, expires_at)
                   VALUES (%s, %s, %s, %s, %s, %s, 'pending', %s)""",
                (token, ctx.actor_id, spec.agent_name, tool_name, json.dumps(args), summary, expires),
            )
        _log_execution(ctx, spec.agent_name, tool_name, args, "awaiting_confirmation", summary, True, False, t0)
        return {
            "ok": True,
            "requires_confirmation": True,
            "action_token": token,
            "agent_name": spec.agent_name,
            "tool_name": tool_name,
            "summary": summary,
            **preview_payload,
        }

    result = spec.handler(ctx, args)
    status = "success" if result.get("ok") else "failed"
    summary_text = json.dumps(result, default=str)[:450]
    _log_execution(ctx, agent_override or spec.agent_name, tool_name, args, status, summary_text, spec.requires_confirmation, ctx.confirmed, t0)
    return result


def confirm_pending_action(action_token: str, admin_id: int, approve: bool) -> dict[str, Any]:
    """Execute or cancel a pending admin confirmation action."""
    row = fetch_one(
        "SELECT * FROM pending_confirmations WHERE action_token = %s AND admin_id = %s",
        (action_token, admin_id),
    )
    if not row:
        return {"ok": False, "error": "Confirmation action not found."}
    if row["status"] != "pending":
        return {"ok": False, "error": f"Action already {row['status']}."}
    if not approve:
        execute("UPDATE pending_confirmations SET status = 'cancelled' WHERE id = %s", (row["id"],))
        return {"ok": True, "status": "cancelled", "summary": f"Cancelled: {row['summary']}"}

    params = json.loads(row["params_json"])
    ctx = ToolContext(actor_role="admin", actor_id=admin_id, confirmed=True)
    res = execute_tool_securely(row["tool_name"], ctx, params, agent_override=row["agent_name"])
    execute("UPDATE pending_confirmations SET status = %s WHERE id = %s", ("executed" if res.get("ok") else "failed", row["id"]))
    return {"ok": res.get("ok", False), "status": "executed" if res.get("ok") else "failed", "result": res, "agent_name": row["agent_name"]}


def _build_confirmation_summary(tool_name: str, args: dict[str, Any]) -> str:
    if tool_name == "update_product_price":
        return f"Update selling price of '{args.get('product_name')}' to Rs. {args.get('new_price')}"
    if tool_name == "delete_product":
        return f"Deactivate/delete product '{args.get('product_name')}' from active catalog"
    if tool_name == "send_invoice_to_customer":
        return f"Email PDF invoice for Order {args.get('order_id')} to the customer"
    if tool_name == "send_payment_reminder":
        return f"Send external email payment reminder for Order {args.get('order_id', 'pending')}"
    if tool_name == "print_business_document":
        return f"Print {args.get('document_type', 'document')} ({args.get('reference_id', 'latest')})"
    return f"Execute sensitive operation {tool_name}"


def _log_execution(
    ctx: ToolContext,
    agent_name: str,
    tool_name: str,
    args: dict[str, Any],
    output_status: str,
    summary: str,
    requires_conf: bool,
    confirmed: bool,
    t0: float,
) -> None:
    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    try:
        execute_insert(
            """INSERT INTO agent_execution_logs
               (actor_role, actor_id, agent_name, tool_name, input_params_json, output_status, result_summary, requires_confirmation, confirmed_by_user, execution_ms)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (
                ctx.actor_role,
                ctx.actor_id,
                agent_name,
                tool_name,
                json.dumps(args, default=str)[:500],
                output_status,
                summary,
                1 if requires_conf else 0,
                1 if confirmed else 0,
                elapsed_ms,
            ),
        )
    except Exception:
        pass
