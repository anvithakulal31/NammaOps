"""OS Printer Detection, Spooler Dispatch, and Print-Ready Document Builder."""

from __future__ import annotations

from datetime import datetime, timedelta
from html import escape
import json
from pathlib import Path
import subprocess
import sys
from typing import Any

from config import Config
from database.db import fetch_all, fetch_one
from integrations.pdf_service import generate_report_pdf


VIRTUAL_PRINTER_HINTS = ("pdf", "xps", "onenote", "fax", "send to")


def detect_os_printers() -> dict[str, Any]:
    """Query operating system for installed USB/network/local printers. Never fabricates printers."""
    printers: list[dict[str, Any]] = []
    if sys.platform.startswith("win"):
        try:
            proc = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    "Get-Printer | Select-Object Name,DriverName,PortName,PrinterStatus,Type | ConvertTo-Json -Compress",
                ],
                capture_output=True,
                text=True,
                timeout=4,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                raw = json.loads(proc.stdout.strip())
                items = raw if isinstance(raw, list) else [raw]
                for item in items:
                    name = str(item.get("Name") or "").strip()
                    if not name:
                        continue
                    port = str(item.get("PortName") or "")
                    status_val = item.get("PrinterStatus")
                    is_virtual = any(h in name.lower() for h in VIRTUAL_PRINTER_HINTS)
                    is_network = port.startswith(("IP_", "WSD", "\\\\", "http"))
                    conn_type = "Virtual Driver" if is_virtual else ("Network Printer" if is_network else "Local / USB")
                    # PrinterStatus 0 / 'Normal' indicates ready on Windows CIM
                    ready = status_val in (0, "0", "Normal", "Idle", None)
                    printers.append(
                        {
                            "name": name,
                            "driver": str(item.get("DriverName") or ""),
                            "port": port,
                            "connection_type": conn_type,
                            "is_virtual": is_virtual,
                            "status": "ready" if ready else str(status_val),
                        }
                    )
                return {"ok": True, "os": "windows", "printers": printers}
            return {
                "ok": False,
                "os": "windows",
                "printers": [],
                "message": (proc.stderr or "No printers detected via Windows Print Spooler.").strip()[:200],
            }
        except Exception as exc:
            return {"ok": False, "os": "windows", "printers": [], "message": f"OS printer query unavailable: {exc}"}

    # Unix/macOS CUPS fallback
    try:
        proc = subprocess.run(["lpstat", "-p"], capture_output=True, text=True, timeout=4)
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                if line.startswith("printer "):
                    parts = line.split()
                    if len(parts) >= 2:
                        printers.append(
                            {
                                "name": parts[1],
                                "driver": "CUPS",
                                "port": "CUPS",
                                "connection_type": "OS Printer",
                                "is_virtual": False,
                                "status": "ready" if "enabled" in line or "idle" in line else "offline",
                            }
                        )
            return {"ok": True, "os": sys.platform, "printers": printers}
        return {"ok": False, "os": sys.platform, "printers": [], "message": "No CUPS printers detected."}
    except Exception as exc:
        return {"ok": False, "os": sys.platform, "printers": [], "message": f"OS printer query unavailable: {exc}"}


def get_business_header(admin_id: int, shop_id: int | None = None) -> dict[str, str]:
    """Retrieve actual registered business/owner details for print headers."""
    admin = fetch_one("SELECT id, username, email FROM admins WHERE id = %s", (admin_id,)) or {}
    shop = None
    if shop_id:
        shop = fetch_one("SELECT * FROM shops WHERE id = %s", (shop_id,))
    if not shop:
        shop = fetch_one("SELECT * FROM shops WHERE admin_id = %s ORDER BY id ASC LIMIT 1", (admin_id,))
    if not shop:
        shop = fetch_one("SELECT * FROM shops ORDER BY id ASC LIMIT 1") or {}

    return {
        "business_name": str(shop.get("name") or "NammaOps MSME Store"),
        "owner_name": str(admin.get("username") or "Business Owner"),
        "owner_email": str(admin.get("email") or ""),
        "address": str(shop.get("address") or "Registered Shop Address"),
        "phone": str(shop.get("phone") or "+91-0000000000"),
        "gstin": str(shop.get("gstin") or "Unregistered MSME"),
    }


def _page_css(settings: dict[str, Any]) -> str:
    paper = settings.get("paper_size", "A4")
    orient = settings.get("orientation", "portrait")
    margins = int(settings.get("margins_mm", 12) or 12)
    color_mode = settings.get("color_mode", "color")

    if paper == "thermal_80mm":
        size_rule = "size: 80mm auto; margin: 3mm;"
        body_width = "74mm"
        font_sz = "11px"
    elif paper == "A5":
        size_rule = f"size: A5 {orient}; margin: {margins}mm;"
        body_width = "100%"
        font_sz = "11px"
    else:
        size_rule = f"size: A4 {orient}; margin: {margins}mm;"
        body_width = "100%"
        font_sz = "12px"

    bw_css = "filter: grayscale(100%); color: #111 !important;" if color_mode == "bw" else ""
    accent = "#111827" if color_mode == "bw" else "#0a192f"
    soft_bg = "#f3f4f6" if color_mode == "bw" else "#ebf4ff"

    return f"""
    <style>
      @page {{ {size_rule} }}
      .print-doc {{
        font-family: {'"Courier New", monospace' if paper == 'thermal_80mm' else '"Inter", "Segoe UI", Arial, sans-serif'};
        width: {body_width};
        margin: 0 auto;
        color: #0a192f;
        font-size: {font_sz};
        line-height: 1.45;
        background: #ffffff;
        padding: {'6px' if paper == 'thermal_80mm' else '16px'};
        {bw_css}
      }}
      .print-header {{
        display: flex;
        justify-content: space-between;
        align-items: flex-start;
        border-bottom: 2px solid {accent};
        padding-bottom: 10px;
        margin-bottom: 12px;
        gap: 12px;
      }}
      .print-logo-row {{ display: flex; align-items: center; gap: 10px; }}
      .print-logo-mark {{
        width: 38px; height: 38px; border-radius: 8px;
        background: {accent}; color: #fff; font-weight: 800;
        display: flex; align-items: center; justify-content: center;
        font-size: 14px; flex-shrink: 0;
      }}
      .print-meta-box {{
        background: {soft_bg};
        border: 1px solid #cbd5e1;
        border-radius: 6px;
        padding: 8px 10px;
        margin-bottom: 12px;
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
        gap: 6px;
      }}
      .print-table {{ width: 100%; border-collapse: collapse; margin-bottom: 12px; }}
      .print-table th {{
        background: {accent}; color: #fff; padding: 6px 8px; text-align: left; font-size: 0.9em;
      }}
      .print-table td {{ padding: 6px 8px; border-bottom: 1px solid #cbd5e1; font-size: 0.9em; }}
      .print-totals {{ margin-left: auto; width: {'100%' if paper == 'thermal_80mm' else '260px'}; }}
      .print-totals div {{ display: flex; justify-content: space-between; padding: 3px 0; }}
      .print-grand {{ font-weight: 800; font-size: 1.1em; border-top: 2px solid {accent}; padding-top: 5px; margin-top: 4px; }}
      .print-footer {{
        margin-top: 16px; padding-top: 8px; border-top: 1px dashed #94a3b8;
        font-size: 0.85em; color: #475569; text-align: center;
      }}
    </style>
    """


def _wrap_print_html(
    biz: dict[str, str],
    doc_title: str,
    doc_number: str,
    meta_pairs: list[tuple[str, str]],
    headers: list[str],
    rows: list[list[Any]],
    totals: list[tuple[str, str]],
    settings: dict[str, Any],
) -> str:
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    meta_html = "".join(f"<div><strong>{escape(k)}:</strong> {escape(v)}</div>" for k, v in meta_pairs)
    th_html = "".join(f"<th>{escape(h)}</th>" for h in headers)
    tr_html = "".join(
        "<tr>" + "".join(f"<td>{escape(str(c))}</td>" for c in r) + "</tr>"
        for r in rows
    )
    tot_html = "".join(
        f'<div class="{"print-grand" if idx == len(totals) - 1 else ""}"><span>{escape(k)}</span><span>{escape(v)}</span></div>'
        for idx, (k, v) in enumerate(totals)
    )
    return f"""
    {_page_css(settings)}
    <div class="print-doc">
      <div class="print-header">
        <div class="print-logo-row">
          <div class="print-logo-mark">NO</div>
          <div>
            <div style="font-size:1.25em; font-weight:800;">{escape(biz['business_name'])}</div>
            <div style="font-size:0.85em; color:#475569;">Owner: {escape(biz['owner_name'])} | Ph: {escape(biz['phone'])}</div>
            <div style="font-size:0.82em; color:#475569;">{escape(biz['address'])} | GSTIN: {escape(biz['gstin'])}</div>
          </div>
        </div>
        <div style="text-align:right;">
          <div style="font-weight:800; font-size:1.05em;">{escape(doc_title)}</div>
          <div style="font-size:0.85em;">Ref: <strong>{escape(doc_number)}</strong></div>
          <div style="font-size:0.8em; color:#475569;">{now_str}</div>
        </div>
      </div>

      <div class="print-meta-box">{meta_html}</div>

      <table class="print-table">
        <thead><tr>{th_html}</tr></thead>
        <tbody>{tr_html or '<tr><td colspan="10">No line records.</td></tr>'}</tbody>
      </table>

      <div class="print-totals">{tot_html}</div>

      <div class="print-footer">
        Printed via NammaOps AI Printing Assistant • Paper: {escape(str(settings.get('paper_size', 'A4')))} ({escape(str(settings.get('orientation', 'portrait')))})
      </div>
    </div>
    """


def build_print_document(
    doc_type: str,
    admin_id: int,
    reference_id: str | int | None = None,
    settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Retrieve live DB records and construct a print-ready HTML + plain-text/PDF payload."""
    cfg = settings or {
        "paper_size": "A4",
        "orientation": "portrait",
        "copies": 1,
        "color_mode": "color",
        "margins_mm": 12,
    }
    dtype = (doc_type or "gst_invoice").strip().lower()
    ref = str(reference_id).strip() if reference_id is not None else ""

    if dtype in ("gst_invoice", "customer_bill", "order_detail"):
        order = None
        if ref:
            order = fetch_one(
                """SELECT o.*, c.name AS customer_name, c.email AS customer_email, c.phone AS customer_phone, c.address AS customer_address,
                          p.payment_status, p.payment_method, p.transaction_ref,
                          i.invoice_number
                   FROM orders o
                   JOIN customers c ON c.id = o.customer_id
                   LEFT JOIN payments p ON p.order_id = o.id
                   LEFT JOIN invoices i ON i.order_id = o.id
                   WHERE o.id = %s OR LOWER(o.order_number) = LOWER(%s) OR LOWER(i.invoice_number) = LOWER(%s)""",
                (int(ref) if ref.isdigit() else -1, ref, ref),
            )
        if not order:
            order = fetch_one(
                """SELECT o.*, c.name AS customer_name, c.email AS customer_email, c.phone AS customer_phone, c.address AS customer_address,
                          p.payment_status, p.payment_method, p.transaction_ref,
                          i.invoice_number
                   FROM orders o
                   JOIN customers c ON c.id = o.customer_id
                   LEFT JOIN payments p ON p.order_id = o.id
                   LEFT JOIN invoices i ON i.order_id = o.id
                   ORDER BY o.id DESC LIMIT 1"""
            )
        if not order:
            return {"ok": False, "error": "No matching order found to print."}

        items = fetch_all(
            """SELECT oi.quantity, oi.unit_price, oi.gst_rate, oi.line_total, pr.name AS product_name, pr.sku
               FROM order_items oi JOIN products pr ON pr.id = oi.product_id WHERE oi.order_id = %s""",
            (order["id"],),
        )
        biz = get_business_header(admin_id, order["shop_id"])
        doc_no = order.get("invoice_number") or order["order_number"]
        title_map = {
            "gst_invoice": "TAX / GST INVOICE",
            "customer_bill": "CUSTOMER BILL",
            "order_detail": "ORDER DETAILS SHEET",
        }
        doc_title = title_map[dtype]
        meta = [
            ("Customer", str(order["customer_name"])),
            ("Contact", str(order.get("customer_phone") or order.get("customer_email") or "-")),
            ("Order #", str(order["order_number"])),
            ("Order Status", str(order["status"]).upper()),
            ("Payment Status", str(order.get("payment_status") or "pending").upper()),
            ("Order Date", str(order["order_date"])[:19]),
        ]
        headers = ["#", "Product", "Qty", "Rate (Rs)", "GST %", "Total (Rs)"]
        rows = [
            [idx, it["product_name"], it["quantity"], f"{float(it['unit_price']):.2f}", f"{float(it['gst_rate']):.1f}%", f"{float(it['line_total']):.2f}"]
            for idx, it in enumerate(items, start=1)
        ]
        totals = [
            ("Subtotal:", f"Rs. {float(order['subtotal']):.2f}"),
            ("GST:", f"Rs. {float(order['gst_amount']):.2f}"),
            ("Discount:", f"- Rs. {float(order['discount_amount']):.2f}"),
            ("Total Amount:", f"Rs. {float(order['total_amount']):.2f}"),
        ]
        html = _wrap_print_html(biz, doc_title, doc_no, meta, headers, rows, totals, cfg)
        return {
            "ok": True,
            "document_name": f"{doc_title} - {doc_no}",
            "document_type": dtype,
            "reference_id": str(order["id"]),
            "print_html": html,
            "summary_pairs": meta + totals,
            "headers": headers,
            "rows": rows,
        }

    if dtype == "payment_receipt":
        pay = None
        if ref:
            pay = fetch_one(
                """SELECT p.*, o.order_number, o.shop_id, c.name AS customer_name, c.phone AS customer_phone
                   FROM payments p JOIN orders o ON o.id = p.order_id JOIN customers c ON c.id = p.customer_id
                   WHERE p.id = %s OR LOWER(p.transaction_ref) = LOWER(%s) OR o.id = %s OR LOWER(o.order_number) = LOWER(%s)""",
                (int(ref) if ref.isdigit() else -1, ref, int(ref) if ref.isdigit() else -1, ref),
            )
        if not pay:
            pay = fetch_one(
                """SELECT p.*, o.order_number, o.shop_id, c.name AS customer_name, c.phone AS customer_phone
                   FROM payments p JOIN orders o ON o.id = p.order_id JOIN customers c ON c.id = p.customer_id
                   ORDER BY p.id DESC LIMIT 1"""
            )
        if not pay:
            return {"ok": False, "error": "No payment record found to print."}

        biz = get_business_header(admin_id, pay["shop_id"])
        meta = [
            ("Transaction Ref", str(pay["transaction_ref"])),
            ("Order #", str(pay["order_number"])),
            ("Customer", str(pay["customer_name"])),
            ("Payment Method", str(pay["payment_method"])),
            ("Payment Status", str(pay["payment_status"]).upper()),
            ("Payment Date", str(pay.get("payment_date") or pay["created_at"])[:19]),
        ]
        headers = ["Description", "Gateway", "Status", "Amount (Rs)"]
        rows = [[f"Payment for Order {pay['order_number']}", pay["gateway_name"], pay["payment_status"].upper(), f"{float(pay['amount']):.2f}"]]
        totals = [("Paid / Payable Total:", f"Rs. {float(pay['amount']):.2f}")]
        html = _wrap_print_html(biz, "PAYMENT RECEIPT", pay["transaction_ref"], meta, headers, rows, totals, cfg)
        return {
            "ok": True,
            "document_name": f"Payment Receipt - {pay['transaction_ref']}",
            "document_type": dtype,
            "reference_id": str(pay["id"]),
            "print_html": html,
            "summary_pairs": meta + totals,
            "headers": headers,
            "rows": rows,
        }

    if dtype == "booking_confirmation":
        bkg = None
        if ref:
            bkg = fetch_one(
                """SELECT b.*, c.name AS customer_name, c.phone AS customer_phone, p.name AS product_name, p.selling_price
                   FROM bookings b JOIN customers c ON c.id = b.customer_id JOIN products p ON p.id = b.product_id
                   WHERE b.id = %s OR LOWER(b.booking_code) = LOWER(%s)""",
                (int(ref) if ref.isdigit() else -1, ref),
            )
        if not bkg:
            bkg = fetch_one(
                """SELECT b.*, c.name AS customer_name, c.phone AS customer_phone, p.name AS product_name, p.selling_price
                   FROM bookings b JOIN customers c ON c.id = b.customer_id JOIN products p ON p.id = b.product_id
                   ORDER BY b.id DESC LIMIT 1"""
            )
        if not bkg:
            return {"ok": False, "error": "No booking found to print."}
        biz = get_business_header(admin_id, bkg["shop_id"])
        meta = [
            ("Booking Code", str(bkg["booking_code"])),
            ("Customer", str(bkg["customer_name"])),
            ("Contact", str(bkg.get("customer_phone") or "-")),
            ("Status", str(bkg["status"]).upper()),
            ("Pickup By", str(bkg.get("pickup_date") or "-")[:19]),
        ]
        headers = ["Product", "Reserved Qty", "Unit Price (Rs)", "Total (Rs)"]
        rows = [[bkg["product_name"], bkg["quantity"], f"{float(bkg['selling_price']):.2f}", f"{float(bkg['total_price']):.2f}"]]
        totals = [("Reservation Total:", f"Rs. {float(bkg['total_price']):.2f}")]
        html = _wrap_print_html(biz, "BOOKING CONFIRMATION", bkg["booking_code"], meta, headers, rows, totals, cfg)
        return {
            "ok": True,
            "document_name": f"Booking Confirmation - {bkg['booking_code']}",
            "document_type": dtype,
            "reference_id": bkg["booking_code"],
            "print_html": html,
            "summary_pairs": meta + totals,
            "headers": headers,
            "rows": rows,
        }

    if dtype in ("product_price_list", "inventory_sheet"):
        items = fetch_all(
            """SELECT p.sku, p.name, p.category, p.selling_price, p.gst_rate, i.available_quantity, i.stock_status, s.name AS shop_name
               FROM products p JOIN inventory i ON i.product_id = p.id JOIN shops s ON s.id = p.shop_id
               WHERE p.is_active = 1 AND s.admin_id = %s ORDER BY p.name ASC""",
            (admin_id,),
        )
        biz = get_business_header(admin_id)
        is_price = dtype == "product_price_list"
        title = "PRODUCT PRICE LIST" if is_price else "INVENTORY & STOCK SHEET"
        meta = [("Total Active SKUs", str(len(items))), ("Low/Out of Stock", str(sum(1 for x in items if x["stock_status"] != "in_stock")))]
        headers = ["SKU", "Product", "Category", "Price (Rs)", "GST %", "Available Qty", "Status"]
        rows = [[x["sku"], x["name"], x["category"], f"{float(x['selling_price']):.2f}", f"{float(x['gst_rate']):.1f}%", x["available_quantity"], x["stock_status"]] for x in items]
        totals = [("Total Stock Units:", str(sum(int(x["available_quantity"]) for x in items)))]
        html = _wrap_print_html(biz, title, datetime.now().strftime("STK-%Y%m%d"), meta, headers, rows, totals, cfg)
        return {
            "ok": True,
            "document_name": title.title(),
            "document_type": dtype,
            "reference_id": "all_inventory",
            "print_html": html,
            "summary_pairs": meta + totals,
            "headers": headers,
            "rows": rows,
        }

    if dtype == "customer_detail":
        if ref and ref.isdigit():
            custs = fetch_all(
                """SELECT c.id, c.name, c.email, c.phone, c.address, COUNT(o.id) AS orders_count, COALESCE(SUM(o.total_amount),0) AS spent
                   FROM customers c LEFT JOIN orders o ON o.customer_id = c.id WHERE c.id = %s GROUP BY c.id""",
                (int(ref),),
            )
        else:
            custs = fetch_all(
                """SELECT c.id, c.name, c.email, c.phone, c.address, COUNT(o.id) AS orders_count, COALESCE(SUM(o.total_amount),0) AS spent
                   FROM customers c LEFT JOIN orders o ON o.customer_id = c.id GROUP BY c.id ORDER BY spent DESC"""
            )
        biz = get_business_header(admin_id)
        meta = [("Customers Listed", str(len(custs)))]
        headers = ["ID", "Name", "Phone", "Address", "Orders", "Total Spent (Rs)"]
        rows = [[c["id"], c["name"], c["phone"] or "-", c["address"] or "-", c["orders_count"], f"{float(c['spent']):.2f}"] for c in custs]
        totals = [("Combined Customer Spend:", f"Rs. {sum(float(c['spent']) for c in custs):.2f}")]
        html = _wrap_print_html(biz, "CUSTOMER DETAILS SHEET", f"CUST-{ref or 'ALL'}", meta, headers, rows, totals, cfg)
        return {
            "ok": True,
            "document_name": f"Customer Details ({ref or 'All'})",
            "document_type": dtype,
            "reference_id": ref or "all",
            "print_html": html,
            "summary_pairs": meta + totals,
            "headers": headers,
            "rows": rows,
        }

    # Default: daily_sales_report or monthly_business_report
    is_daily = "daily" in dtype
    today_str = datetime.now().strftime("%Y-%m-%d")
    since_30 = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d 00:00:00")
    if is_daily:
        rows_db = fetch_all(
            """SELECT o.order_number, p.name AS product, sl.quantity, sl.revenue, sl.estimated_profit, sl.sale_date
               FROM sales sl JOIN orders o ON o.id = sl.order_id JOIN products p ON p.id = sl.product_id
               WHERE DATE(sl.sale_date) = %s ORDER BY sl.sale_date DESC""",
            (today_str,),
        )
        title = "DAILY SALES REPORT"
        doc_ref = f"DSR-{today_str}"
    else:
        rows_db = fetch_all(
            """SELECT o.order_number, p.name AS product, sl.quantity, sl.revenue, sl.estimated_profit, sl.sale_date
               FROM sales sl JOIN orders o ON o.id = sl.order_id JOIN products p ON p.id = sl.product_id
               WHERE sl.sale_date >= %s ORDER BY sl.sale_date DESC""",
            (since_30,),
        )
        title = "MONTHLY BUSINESS & TURNOVER REPORT"
        doc_ref = f"MBR-{datetime.now().strftime('%Y-%m')}"

    biz = get_business_header(admin_id)
    tot_rev = sum(float(r["revenue"]) for r in rows_db)
    tot_prof = sum(float(r["estimated_profit"]) for r in rows_db)
    exp_row = fetch_one("SELECT COALESCE(SUM(amount),0) AS exp FROM expenses") or {"exp": 0}
    meta = [
        ("Period", "Today" if is_daily else "Last 30 Days"),
        ("Transactions", str(len(rows_db))),
        ("Expenses Recorded", f"Rs. {float(exp_row['exp']):.2f}"),
    ]
    headers = ["Order #", "Product", "Qty", "Revenue (Rs)", "Est. Profit (Rs)", "Date"]
    rows = [[r["order_number"], r["product"], r["quantity"], f"{float(r['revenue']):.2f}", f"{float(r['estimated_profit']):.2f}", str(r["sale_date"])[:16]] for r in rows_db]
    totals = [
        ("Total Turnover:", f"Rs. {tot_rev:.2f}"),
        ("Gross Profit:", f"Rs. {tot_prof:.2f}"),
    ]
    html = _wrap_print_html(biz, title, doc_ref, meta, headers, rows, totals, cfg)
    return {
        "ok": True,
        "document_name": title.title(),
        "document_type": dtype,
        "reference_id": doc_ref,
        "print_html": html,
        "summary_pairs": meta + totals,
        "headers": headers,
        "rows": rows,
    }


def submit_to_os_printer(
    printer_name: str,
    doc_payload: dict[str, Any],
    settings: dict[str, Any],
) -> dict[str, Any]:
    """Send a print job to a real detected OS printer. Returns honest failure if printer is absent."""
    detected = detect_os_printers()
    names = {p["name"]: p for p in detected.get("printers", [])}
    if printer_name not in names:
        return {
            "ok": False,
            "status": "printer_unavailable",
            "error": f"Printer '{printer_name}' is not connected or not detected on this computer.",
        }

    copies = max(1, min(20, int(settings.get("copies", 1) or 1)))
    pdf_path: Path = generate_report_pdf(
        doc_payload["document_name"],
        doc_payload.get("summary_pairs", []),
        doc_payload.get("headers", []),
        doc_payload.get("rows", []),
    )

    if sys.platform.startswith("win"):
        try:
            for _ in range(copies):
                ps_cmd = f'Start-Process -FilePath "{str(pdf_path)}" -Verb PrintTo -ArgumentList "{printer_name}" -WindowStyle Hidden'
                proc = subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], capture_output=True, text=True, timeout=10)
                if proc.returncode != 0:
                    return {
                        "ok": False,
                        "status": "failed",
                        "error": (proc.stderr or "Windows PrintTo command failed. Use Browser Print fallback.").strip()[:200],
                    }
            return {
                "ok": True,
                "status": "submitted_to_os_spooler",
                "message": f"Submitted {copies} copy/copies to OS printer '{printer_name}'.",
            }
        except Exception as exc:
            return {"ok": False, "status": "failed", "error": f"OS print spooler error: {exc}"}

    try:
        proc = subprocess.run(["lp", "-d", printer_name, "-n", str(copies), str(pdf_path)], capture_output=True, text=True, timeout=10)
        if proc.returncode == 0:
            return {"ok": True, "status": "submitted_to_os_spooler", "message": f"Submitted to CUPS printer '{printer_name}'."}
        return {"ok": False, "status": "failed", "error": (proc.stderr or "CUPS lp failed").strip()[:200]}
    except Exception as exc:
        return {"ok": False, "status": "failed", "error": str(exc)}
