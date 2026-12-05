"""Initialize database schema (MySQL primary, or SQLite test DB) and seed realistic MSME demo data."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
import sys

import mysql.connector
from werkzeug.security import generate_password_hash

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from config import Config
from database.db import execute, execute_insert, fetch_one, reset_mysql_pool


SQLITE_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'customer',
    preferred_language TEXT NOT NULL DEFAULT 'en',
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS admins (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'admin',
    approval_status TEXT NOT NULL DEFAULT 'pending',
    verification_method TEXT NOT NULL DEFAULT 'invite_code',
    preferred_language TEXT NOT NULL DEFAULT 'en',
    otp_hash TEXT NULL,
    otp_expires_at DATETIME NULL,
    otp_attempts INTEGER NOT NULL DEFAULT 0,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS shops (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    admin_id INTEGER NULL REFERENCES admins(id) ON DELETE SET NULL,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    address TEXT NOT NULL,
    city TEXT NOT NULL DEFAULT 'Bengaluru',
    latitude REAL NOT NULL,
    longitude REAL NOT NULL,
    phone TEXT NULL,
    opening_hours TEXT NULL DEFAULT '09:00 AM - 09:00 PM',
    gstin TEXT NULL,
    avg_rating REAL NOT NULL DEFAULT 4.5,
    is_verified_inventory INTEGER NOT NULL DEFAULT 1,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sku TEXT NOT NULL UNIQUE,
    shop_id INTEGER NOT NULL REFERENCES shops(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    description TEXT NULL,
    image_url TEXT NULL,
    purchase_price REAL NOT NULL,
    selling_price REAL NOT NULL,
    gst_rate REAL NOT NULL DEFAULT 18.0,
    unit TEXT NOT NULL DEFAULT 'pcs',
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS inventory (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL UNIQUE REFERENCES products(id) ON DELETE CASCADE,
    shop_id INTEGER NOT NULL REFERENCES shops(id) ON DELETE CASCADE,
    available_quantity INTEGER NOT NULL DEFAULT 0,
    reorder_threshold INTEGER NOT NULL DEFAULT 15,
    stock_status TEXT NOT NULL DEFAULT 'in_stock',
    shop_location_bin TEXT NULL DEFAULT 'Main Shelf',
    last_restocked_at DATETIME NULL,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS customers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NULL UNIQUE REFERENCES users(id) ON DELETE SET NULL,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    phone TEXT NULL,
    address TEXT NULL,
    latitude REAL NULL DEFAULT 12.9716,
    longitude REAL NULL DEFAULT 77.5946,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_number TEXT NOT NULL UNIQUE,
    customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    shop_id INTEGER NOT NULL REFERENCES shops(id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'pending',
    subtotal REAL NOT NULL DEFAULT 0,
    gst_amount REAL NOT NULL DEFAULT 0,
    discount_amount REAL NOT NULL DEFAULT 0,
    total_amount REAL NOT NULL DEFAULT 0,
    notes TEXT NULL,
    order_date DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    due_date DATETIME NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS order_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    quantity INTEGER NOT NULL,
    unit_price REAL NOT NULL,
    gst_rate REAL NOT NULL DEFAULT 18.0,
    line_total REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS bookings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    booking_code TEXT NOT NULL UNIQUE,
    customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    shop_id INTEGER NOT NULL REFERENCES shops(id) ON DELETE CASCADE,
    product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    quantity INTEGER NOT NULL,
    total_price REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'reserved',
    pickup_date DATETIME NULL,
    notes TEXT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    transaction_ref TEXT NOT NULL UNIQUE,
    order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    amount REAL NOT NULL,
    payment_method TEXT NOT NULL DEFAULT 'upi_sandbox',
    payment_status TEXT NOT NULL DEFAULT 'pending',
    gateway_name TEXT NOT NULL DEFAULT 'razorpay_sandbox',
    payment_date DATETIME NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS invoices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_number TEXT NOT NULL UNIQUE,
    order_id INTEGER NOT NULL UNIQUE REFERENCES orders(id) ON DELETE CASCADE,
    customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    shop_id INTEGER NOT NULL REFERENCES shops(id) ON DELETE CASCADE,
    subtotal REAL NOT NULL,
    gst_amount REAL NOT NULL DEFAULT 0,
    discount_amount REAL NOT NULL DEFAULT 0,
    total_amount REAL NOT NULL,
    pdf_filename TEXT NULL,
    shared_via TEXT NULL,
    status TEXT NOT NULL DEFAULT 'issued',
    issued_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    shop_id INTEGER NULL REFERENCES shops(id) ON DELETE SET NULL,
    product_id INTEGER NULL REFERENCES products(id) ON DELETE SET NULL,
    category TEXT NOT NULL DEFAULT 'positive',
    subject TEXT NULL,
    message TEXT NOT NULL,
    ai_sentiment TEXT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS ratings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    shop_id INTEGER NULL REFERENCES shops(id) ON DELETE SET NULL,
    product_id INTEGER NULL REFERENCES products(id) ON DELETE SET NULL,
    rating_value INTEGER NOT NULL,
    review_text TEXT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    target_role TEXT NOT NULL,
    target_id INTEGER NULL,
    notif_type TEXT NOT NULL,
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    is_read INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS sales (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    shop_id INTEGER NOT NULL REFERENCES shops(id) ON DELETE CASCADE,
    product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    quantity INTEGER NOT NULL,
    revenue REAL NOT NULL,
    estimated_profit REAL NOT NULL DEFAULT 0,
    sale_date DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS expenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    shop_id INTEGER NOT NULL REFERENCES shops(id) ON DELETE CASCADE,
    admin_id INTEGER NULL REFERENCES admins(id) ON DELETE SET NULL,
    category TEXT NOT NULL,
    description TEXT NOT NULL,
    amount REAL NOT NULL,
    expense_date DATE NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor_role TEXT NOT NULL,
    actor_id INTEGER NOT NULL,
    session_id TEXT NOT NULL,
    sender TEXT NOT NULL,
    message TEXT NOT NULL,
    language TEXT NOT NULL DEFAULT 'en',
    agent_used TEXT NULL,
    attachment_path TEXT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS agent_execution_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor_role TEXT NOT NULL,
    actor_id INTEGER NOT NULL,
    agent_name TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    input_params_json TEXT NULL,
    output_status TEXT NOT NULL,
    result_summary TEXT NULL,
    requires_confirmation INTEGER NOT NULL DEFAULT 0,
    confirmed_by_user INTEGER NOT NULL DEFAULT 0,
    execution_ms INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS pending_confirmations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action_token TEXT NOT NULL UNIQUE,
    admin_id INTEGER NOT NULL REFERENCES admins(id) ON DELETE CASCADE,
    agent_name TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    params_json TEXT NOT NULL,
    summary TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    expires_at DATETIME NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS printer_settings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    admin_id INTEGER NOT NULL UNIQUE REFERENCES admins(id) ON DELETE CASCADE,
    selected_printer TEXT NOT NULL DEFAULT 'browser_native',
    printer_channel TEXT NOT NULL DEFAULT 'browser_print',
    paper_size TEXT NOT NULL DEFAULT 'A4',
    orientation TEXT NOT NULL DEFAULT 'portrait',
    copies INTEGER NOT NULL DEFAULT 1,
    color_mode TEXT NOT NULL DEFAULT 'color',
    margins_mm INTEGER NOT NULL DEFAULT 12,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS print_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_name TEXT NOT NULL,
    document_type TEXT NOT NULL,
    reference_id TEXT NULL,
    copies INTEGER NOT NULL DEFAULT 1,
    paper_size TEXT NOT NULL DEFAULT 'A4',
    orientation TEXT NOT NULL DEFAULT 'portrait',
    color_mode TEXT NOT NULL DEFAULT 'color',
    margins_mm INTEGER NOT NULL DEFAULT 12,
    selected_printer TEXT NOT NULL,
    printer_channel TEXT NOT NULL DEFAULT 'browser_print',
    requested_by_admin_id INTEGER NOT NULL REFERENCES admins(id) ON DELETE CASCADE,
    requested_by_name TEXT NOT NULL,
    status TEXT NOT NULL,
    status_detail TEXT NULL,
    printed_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS admin_registration_otps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL UNIQUE,
    otp_hash TEXT NOT NULL,
    expires_at DATETIME NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


def init_schema() -> None:
    """Create schema in MySQL (or SQLite test DB if DB_MODE=sqlite_test)."""
    Config.ensure_directories()
    if Config.DB_MODE == "sqlite_test":
        conn = sqlite3.connect(Config.SQLITE_TEST_PATH)
        conn.executescript(SQLITE_SCHEMA_SQL)
        conn.commit()
        conn.close()
        return

    schema_path = BASE_DIR / "database" / "schema.sql"
    sql_text = schema_path.read_text(encoding="utf-8")
    conn_kwargs: dict[str, object] = {
        "host": Config.MYSQL_HOST,
        "port": Config.MYSQL_PORT,
        "user": Config.MYSQL_USER,
        "password": Config.MYSQL_PASSWORD,
        "charset": "utf8mb4",
        "connection_timeout": 6,
    }
    if Config.MYSQL_SSL_CA:
        conn_kwargs["ssl_ca"] = Config.MYSQL_SSL_CA
        conn_kwargs["ssl_verify_cert"] = True
    elif Config.MYSQL_SSL:
        conn_kwargs["ssl_disabled"] = False

    try:
        conn = mysql.connector.connect(database=Config.MYSQL_DATABASE, **conn_kwargs)
    except mysql.connector.Error:
        conn = mysql.connector.connect(**conn_kwargs)
        cur_init = conn.cursor()
        safe_db = Config.MYSQL_DATABASE.replace("`", "")
        cur_init.execute(f"CREATE DATABASE IF NOT EXISTS `{safe_db}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
        cur_init.execute(f"USE `{safe_db}`")
        cur_init.close()

    cur = conn.cursor()
    cur.execute("SHOW TABLES LIKE 'admins'")
    if cur.fetchone():
        cur.execute("SHOW COLUMNS FROM admins LIKE 'id'")
        has_id = bool(cur.fetchone())
        cur.execute("SHOW COLUMNS FROM admins LIKE 'approval_status'")
        has_status = bool(cur.fetchone())
        if not (has_id and has_status):
            alt_db = "nammaops"
            if Config.MYSQL_DATABASE.lower() != alt_db:
                try:
                    cur.execute(f"CREATE DATABASE IF NOT EXISTS `{alt_db}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
                    cur.execute(f"USE `{alt_db}`")
                    Config.MYSQL_DATABASE = alt_db
                    reset_mysql_pool()
                except Exception as exc:
                    cur.close()
                    conn.close()
                    raise RuntimeError(
                        f"Database '{Config.MYSQL_DATABASE}' contains an incompatible 'admins' table and could not isolate into '{alt_db}': {exc}"
                    ) from exc
            else:
                cur.close()
                conn.close()
                raise RuntimeError(
                    f"Database '{Config.MYSQL_DATABASE}' already contains an incompatible 'admins' table without 'id'/'approval_status'."
                )

    for raw_stmt in sql_text.split(";"):
        lines = [ln for ln in raw_stmt.splitlines() if not ln.lstrip().startswith("--")]
        stmt = "\n".join(lines).strip()
        if not stmt:
            continue
        upper = stmt.upper()
        if upper.startswith("CREATE DATABASE") or upper.startswith("USE "):
            continue
        cur.execute(stmt)
    conn.commit()
    cur.close()
    conn.close()


def seed_database(force: bool = False) -> bool:
    """Seed realistic Indian MSME business data if admins table is empty."""
    existing = fetch_one("SELECT COUNT(*) AS cnt FROM admins")
    if existing and existing["cnt"] > 0 and not force:
        return False

    now = datetime.now()
    today_str = now.strftime("%Y-%m-%d %H:%M:%S")

    # 1. Admin & Customer Users
    admin_id = execute_insert(
        """INSERT INTO admins (username, email, password_hash, role, approval_status, verification_method, preferred_language)
           VALUES (%s, %s, %s, 'admin', 'approved', 'invite_code', 'en')""",
        ("rajesh_owner", "admin@opscopilot.in", generate_password_hash("Admin@123")),
    )

    u1_id = execute_insert(
        """INSERT INTO users (username, email, password_hash, role, preferred_language)
           VALUES (%s, %s, %s, 'customer', 'en')""",
        ("ananya_buyer", "ananya@example.in", generate_password_hash("Customer@123")),
    )
    u2_id = execute_insert(
        """INSERT INTO users (username, email, password_hash, role, preferred_language)
           VALUES (%s, %s, %s, 'customer', 'kn')""",
        ("karthik_rao", "karthik@example.in", generate_password_hash("Customer@123")),
    )
    u3_id = execute_insert(
        """INSERT INTO users (username, email, password_hash, role, preferred_language)
           VALUES (%s, %s, %s, 'customer', 'hi')""",
        ("priya_sharma", "priya@example.in", generate_password_hash("Customer@123")),
    )

    # 2. Customers
    c1_id = execute_insert(
        """INSERT INTO customers (user_id, name, email, phone, address, latitude, longitude)
           VALUES (%s, %s, %s, %s, %s, %s, %s)""",
        (u1_id, "Ananya Deshmukh", "ananya@example.in", "+91-9845011223", "Indiranagar 100ft Rd, Bengaluru", 12.9784, 77.6408),
    )
    c2_id = execute_insert(
        """INSERT INTO customers (user_id, name, email, phone, address, latitude, longitude)
           VALUES (%s, %s, %s, %s, %s, %s, %s)""",
        (u2_id, "Karthik Rao", "karthik@example.in", "+91-9900123456", "Jayanagar 4th Block, Bengaluru", 12.9299, 77.5838),
    )
    c3_id = execute_insert(
        """INSERT INTO customers (user_id, name, email, phone, address, latitude, longitude)
           VALUES (%s, %s, %s, %s, %s, %s, %s)""",
        (u3_id, "Priya Sharma", "priya@example.in", "+91-9741056789", "Koramangala 5th Block, Bengaluru", 12.9352, 77.6245),
    )

    # 3. Registered Shops (with verified inventory)
    s1_id = execute_insert(
        """INSERT INTO shops (admin_id, name, category, address, city, latitude, longitude, phone, opening_hours, gstin, avg_rating, is_verified_inventory)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 1)""",
        (admin_id, "ABC Stationery & Office Mart", "Stationery & Office Supplies", "No. 42, MG Road, Near Trinity Circle, Bengaluru", "Bengaluru", 12.9756, 77.6066, "+91-80-25581234", "08:30 AM - 09:00 PM", "29AABCA1234F1Z5", 4.7),
    )
    s2_id = execute_insert(
        """INSERT INTO shops (admin_id, name, category, address, city, latitude, longitude, phone, opening_hours, gstin, avg_rating, is_verified_inventory)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 1)""",
        (admin_id, "Sri Lakshmi Kirana & Provisions", "Grocery & Essentials", "18th Main, Indiranagar HAL 2nd Stage, Bengaluru", "Bengaluru", 12.9719, 77.6412, "+91-80-25209988", "07:00 AM - 10:00 PM", "29AABCS8899K1Z2", 4.6),
    )
    s3_id = execute_insert(
        """INSERT INTO shops (admin_id, name, category, address, city, latitude, longitude, phone, opening_hours, gstin, avg_rating, is_verified_inventory)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 1)""",
        (admin_id, "Namma Hardware & Electricals", "Electricals & Supplies", "11th Cross, Malleswaram, Bengaluru", "Bengaluru", 13.0031, 77.5643, "+91-80-23344556", "09:00 AM - 08:30 PM", "29AABCN7744E1Z9", 4.4),
    )

    # 4. Products & Inventory
    products_seed = [
        ("SKU-PEN-01", s1_id, "Blue Pen", "Stationery", "Smooth ballpoint blue ink pen (0.7mm)", 6.00, 10.00, 12.00, "pcs", 45, 20, "Aisle A1"),
        ("SKU-NBK-01", s1_id, "Ruled Notebook (200 Pages)", "Stationery", "A4 spiral ruled notebook for school and office", 28.00, 45.00, 12.00, "pcs", 60, 15, "Aisle A2"),
        ("SKU-A4P-01", s1_id, "A4 Copier Paper Ream (500 Sheets)", "Stationery", "75 GSM bright white office paper", 190.00, 260.00, 12.00, "ream", 8, 12, "Rack B1"),
        ("SKU-MRK-01", s1_id, "Whiteboard Marker Set (4 Colors)", "Stationery", "Refillable low-odor markers", 70.00, 110.00, 18.00, "pack", 12, 15, "Aisle A3"),
        ("SKU-RIC-01", s2_id, "Sona Masoori Rice (1 kg)", "Grocery", "Aged premium Karnataka Sona Masoori rice", 52.00, 68.00, 5.00, "kg", 85, 25, "Grain Bay 1"),
        ("SKU-DAL-01", s2_id, "Toor Dal Premium (1 kg)", "Grocery", "Unpolished farm-fresh toor dal", 118.00, 148.00, 5.00, "kg", 10, 15, "Grain Bay 2"),
        ("SKU-OIL-01", s2_id, "Cold Pressed Groundnut Oil (1 L)", "Grocery", "Wood-pressed pure groundnut oil", 165.00, 210.00, 5.00, "bottle", 0, 10, "Shelf C1"),
        ("SKU-PEN-02", s2_id, "Blue Pen", "Stationery", "Everyday blue ball pen pack unit", 7.00, 12.00, 12.00, "pcs", 18, 10, "Counter Rack"),
        ("SKU-LED-01", s3_id, "9W LED Bulb Cool White", "Electricals", "Energy-saving B22 9W LED bulb with 2-yr warranty", 65.00, 99.00, 18.00, "pcs", 38, 15, "Elec Shelf 1"),
        ("SKU-EXT-01", s3_id, "4-Socket Spike Guard Extension Box", "Electricals", "2m heavy-duty surge-protected power strip", 240.00, 349.00, 18.00, "pcs", 6, 10, "Elec Shelf 3"),
    ]

    product_ids: dict[str, int] = {}
    for sku, shop_id, name, cat, desc, p_price, s_price, gst, unit, qty, thresh, loc_bin in products_seed:
        pid = execute_insert(
            """INSERT INTO products (sku, shop_id, name, category, description, purchase_price, selling_price, gst_rate, unit)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (sku, shop_id, name, cat, desc, p_price, s_price, gst, unit),
        )
        product_ids[sku] = pid
        status = "out_of_stock" if qty == 0 else ("low_stock" if qty <= thresh else "in_stock")
        execute_insert(
            """INSERT INTO inventory (product_id, shop_id, available_quantity, reorder_threshold, stock_status, shop_location_bin, last_restocked_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s)""",
            (pid, shop_id, qty, thresh, status, loc_bin, today_str),
        )

    # 5. Historical + Today Orders (including explicit order id 105 for demo scenario!)
    def _create_order(
        explicit_id: int | None,
        order_num: str,
        cust_id: int,
        shop_id: int,
        status: str,
        items: list[tuple[str, int, float, float, float]],
        days_ago: int,
        pay_status: str,
        pay_method: str,
        discount: float = 0.0,
    ) -> int:
        dt = (now - timedelta(days=days_ago)).strftime("%Y-%m-%d %H:%M:%S")
        due_dt = (now - timedelta(days=days_ago - 2)).strftime("%Y-%m-%d %H:%M:%S")
        subtotal = sum(q * s_price for _, q, s_price, _, _ in items)
        gst_amt = round(sum((q * s_price) * (gst / 100.0) for _, q, s_price, _, gst in items), 2)
        total = round(max(0.0, subtotal + gst_amt - discount), 2)

        if explicit_id is not None:
            execute(
                """INSERT INTO orders (id, order_number, customer_id, shop_id, status, subtotal, gst_amount, discount_amount, total_amount, order_date, due_date)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (explicit_id, order_num, cust_id, shop_id, status, subtotal, gst_amt, discount, total, dt, due_dt),
            )
            oid = explicit_id
        else:
            oid = execute_insert(
                """INSERT INTO orders (order_number, customer_id, shop_id, status, subtotal, gst_amount, discount_amount, total_amount, order_date, due_date)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (order_num, cust_id, shop_id, status, subtotal, gst_amt, discount, total, dt, due_dt),
            )

        for sku, qty, s_price, p_price, gst in items:
            pid = product_ids[sku]
            line_tot = round(qty * s_price, 2)
            execute_insert(
                """INSERT INTO order_items (order_id, product_id, quantity, unit_price, gst_rate, line_total)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                (oid, pid, qty, s_price, gst, line_tot),
            )
            if status in ("confirmed", "completed"):
                profit = round((s_price - p_price) * qty, 2)
                execute_insert(
                    """INSERT INTO sales (order_id, shop_id, product_id, quantity, revenue, estimated_profit, sale_date)
                       VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                    (oid, shop_id, pid, qty, round(line_tot * (1 + gst / 100.0), 2), profit, dt),
                )

        execute_insert(
            """INSERT INTO payments (transaction_ref, order_id, customer_id, amount, payment_method, payment_status, gateway_name, payment_date)
               VALUES (%s, %s, %s, %s, %s, %s, 'razorpay_sandbox', %s)""",
            (f"TXN-{order_num}", oid, cust_id, total, pay_method, pay_status, dt if pay_status == "paid" else None),
        )
        return oid

    _create_order(101, "ORD-101", c1_id, s1_id, "completed", [("SKU-PEN-01", 20, 10.0, 6.0, 12.0), ("SKU-NBK-01", 10, 45.0, 28.0, 12.0)], 18, "paid", "upi_sandbox")
    _create_order(102, "ORD-102", c2_id, s2_id, "completed", [("SKU-RIC-01", 10, 68.0, 52.0, 5.0), ("SKU-DAL-01", 5, 148.0, 118.0, 5.0)], 11, "paid", "card_sandbox")
    _create_order(103, "ORD-103", c3_id, s3_id, "completed", [("SKU-LED-01", 8, 99.0, 65.0, 18.0)], 6, "paid", "upi_sandbox")
    _create_order(104, "ORD-104", c2_id, s1_id, "confirmed", [("SKU-A4P-01", 4, 260.0, 190.0, 12.0)], 3, "pending", "upi_sandbox")
    # Order 105 intentionally completed today without invoice yet for Scenario 5 ("Generate the invoice for order 105")
    _create_order(105, "ORD-105", c1_id, s1_id, "completed", [("SKU-PEN-01", 15, 10.0, 6.0, 12.0), ("SKU-NBK-01", 6, 45.0, 28.0, 12.0)], 0, "paid", "upi_sandbox")
    # Order 106 pending today for live admin processing
    _create_order(106, "ORD-106", c3_id, s2_id, "pending", [("SKU-RIC-01", 5, 68.0, 52.0, 5.0), ("SKU-DAL-01", 2, 148.0, 118.0, 5.0)], 0, "pending", "cash_on_pickup")

    # Seed one existing invoice for ORD-101
    execute_insert(
        """INSERT INTO invoices (invoice_number, order_id, customer_id, shop_id, subtotal, gst_amount, discount_amount, total_amount, status, issued_at)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'issued', %s)""",
        ("INV-2026-0101", 101, c1_id, s1_id, 650.00, 78.00, 0.00, 728.00, (now - timedelta(days=18)).strftime("%Y-%m-%d %H:%M:%S")),
    )

    # 6. Bookings
    execute_insert(
        """INSERT INTO bookings (booking_code, customer_id, shop_id, product_id, quantity, total_price, status, pickup_date, notes)
           VALUES (%s, %s, %s, %s, %s, %s, 'reserved', %s, %s)""",
        ("BKG-5001", c1_id, s1_id, product_ids["SKU-NBK-01"], 5, 225.00, (now + timedelta(hours=4)).strftime("%Y-%m-%d %H:%M:%S"), "Evening pickup after 5 PM"),
    )

    # 7. Expenses
    for cat, desc, amt, d_ago in [
        ("Rent", "Monthly shop lease - ABC Stationery", 12000.00, 15),
        ("Utilities", "BESCOM Electricity & Wi-Fi", 2150.00, 7),
        ("Logistics", "Local tempo delivery charges", 850.00, 2),
    ]:
        execute_insert(
            """INSERT INTO expenses (shop_id, admin_id, category, description, amount, expense_date)
               VALUES (%s, %s, %s, %s, %s, %s)""",
            (s1_id, admin_id, cat, desc, amt, (now - timedelta(days=d_ago)).strftime("%Y-%m-%d")),
        )

    # 8. Ratings & Feedback
    execute_insert(
        """INSERT INTO ratings (customer_id, shop_id, product_id, rating_value, review_text)
           VALUES (%s, %s, %s, 5, %s)""",
        (c1_id, s1_id, product_ids["SKU-PEN-01"], "Always stocked with smooth pens and fast pickup!"),
    )
    execute_insert(
        """INSERT INTO ratings (customer_id, shop_id, product_id, rating_value, review_text)
           VALUES (%s, %s, %s, 4, %s)""",
        (c2_id, s2_id, product_ids["SKU-RIC-01"], "Good Sona Masoori quality and fair pricing."),
    )
    execute_insert(
        """INSERT INTO feedback (customer_id, shop_id, product_id, category, subject, message, ai_sentiment, status)
           VALUES (%s, %s, %s, 'positive', 'Great service', 'Quick pickup and accurate GST billing.', 'positive', 'reviewed')""",
        (c1_id, s1_id, product_ids["SKU-PEN-01"]),
    )
    execute_insert(
        """INSERT INTO feedback (customer_id, shop_id, product_id, category, subject, message, ai_sentiment, status)
           VALUES (%s, %s, %s, 'suggestion', 'Stock request', 'Please keep more A4 paper reams in stock before Monday.', 'neutral', 'open')""",
        (c2_id, s1_id, product_ids["SKU-A4P-01"]),
    )

    # 9. Notifications (including low-stock alerts)
    execute_insert(
        """INSERT INTO notifications (target_role, target_id, notif_type, title, message, is_read)
           VALUES ('admin', %s, 'low_stock', 'Low Stock Alert: A4 Copier Paper Ream', 'Only 8 reams left at ABC Stationery (threshold: 12).', 0)""",
        (admin_id,),
    )
    execute_insert(
        """INSERT INTO notifications (target_role, target_id, notif_type, title, message, is_read)
           VALUES ('admin', %s, 'out_of_stock', 'Out of Stock: Cold Pressed Groundnut Oil', '0 bottles remaining at Sri Lakshmi Kirana.', 0)""",
        (admin_id,),
    )
    execute_insert(
        """INSERT INTO notifications (target_role, target_id, notif_type, title, message, is_read)
           VALUES ('admin', %s, 'pending_payment', 'Pending Payment Alert', '2 orders (ORD-104, ORD-106) have pending payments.', 0)""",
        (admin_id,),
    )
    execute_insert(
        """INSERT INTO notifications (target_role, target_id, notif_type, title, message, is_read)
           VALUES ('customer', %s, 'booking_update', 'Booking BKG-5001 Reserved', 'Your reservation for 5 Ruled Notebooks is ready for pickup.', 0)""",
        (u1_id,),
    )

    return True


def ensure_printing_tables() -> None:
    """Idempotently create printing tables on existing MySQL or SQLite databases."""
    if Config.DB_MODE == "sqlite_test":
        conn = sqlite3.connect(Config.SQLITE_TEST_PATH)
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS printer_settings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                admin_id INTEGER NOT NULL UNIQUE REFERENCES admins(id) ON DELETE CASCADE,
                selected_printer TEXT NOT NULL DEFAULT 'browser_native',
                printer_channel TEXT NOT NULL DEFAULT 'browser_print',
                paper_size TEXT NOT NULL DEFAULT 'A4',
                orientation TEXT NOT NULL DEFAULT 'portrait',
                copies INTEGER NOT NULL DEFAULT 1,
                color_mode TEXT NOT NULL DEFAULT 'color',
                margins_mm INTEGER NOT NULL DEFAULT 12,
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS print_jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                document_name TEXT NOT NULL,
                document_type TEXT NOT NULL,
                reference_id TEXT NULL,
                copies INTEGER NOT NULL DEFAULT 1,
                paper_size TEXT NOT NULL DEFAULT 'A4',
                orientation TEXT NOT NULL DEFAULT 'portrait',
                color_mode TEXT NOT NULL DEFAULT 'color',
                margins_mm INTEGER NOT NULL DEFAULT 12,
                selected_printer TEXT NOT NULL,
                printer_channel TEXT NOT NULL DEFAULT 'browser_print',
                requested_by_admin_id INTEGER NOT NULL REFERENCES admins(id) ON DELETE CASCADE,
                requested_by_name TEXT NOT NULL,
                status TEXT NOT NULL,
                status_detail TEXT NULL,
                printed_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            """
        )
        conn.commit()
        conn.close()
        return

    execute(
        """CREATE TABLE IF NOT EXISTS printer_settings (
            id INT AUTO_INCREMENT PRIMARY KEY,
            admin_id INT NOT NULL UNIQUE,
            selected_printer VARCHAR(150) NOT NULL DEFAULT 'browser_native',
            printer_channel VARCHAR(40) NOT NULL DEFAULT 'browser_print',
            paper_size VARCHAR(30) NOT NULL DEFAULT 'A4',
            orientation VARCHAR(20) NOT NULL DEFAULT 'portrait',
            copies INT NOT NULL DEFAULT 1,
            color_mode VARCHAR(20) NOT NULL DEFAULT 'color',
            margins_mm INT NOT NULL DEFAULT 12,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            CONSTRAINT fk_printer_settings_admin FOREIGN KEY (admin_id) REFERENCES admins(id) ON DELETE CASCADE
        ) ENGINE=InnoDB"""
    )
    execute(
        """CREATE TABLE IF NOT EXISTS print_jobs (
            id INT AUTO_INCREMENT PRIMARY KEY,
            document_name VARCHAR(180) NOT NULL,
            document_type VARCHAR(60) NOT NULL,
            reference_id VARCHAR(64) NULL,
            copies INT NOT NULL DEFAULT 1,
            paper_size VARCHAR(30) NOT NULL DEFAULT 'A4',
            orientation VARCHAR(20) NOT NULL DEFAULT 'portrait',
            color_mode VARCHAR(20) NOT NULL DEFAULT 'color',
            margins_mm INT NOT NULL DEFAULT 12,
            selected_printer VARCHAR(150) NOT NULL,
            printer_channel VARCHAR(40) NOT NULL DEFAULT 'browser_print',
            requested_by_admin_id INT NOT NULL,
            requested_by_name VARCHAR(100) NOT NULL,
            status VARCHAR(40) NOT NULL,
            status_detail TEXT NULL,
            printed_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT fk_print_jobs_admin FOREIGN KEY (requested_by_admin_id) REFERENCES admins(id) ON DELETE CASCADE
        ) ENGINE=InnoDB"""
    )


def ensure_admin_reg_otp_table() -> None:
    """Idempotently create admin_registration_otps table."""
    if Config.DB_MODE == "sqlite_test":
        conn = sqlite3.connect(Config.SQLITE_TEST_PATH)
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS admin_registration_otps (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL UNIQUE,
                otp_hash TEXT NOT NULL,
                expires_at DATETIME NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            """
        )
        conn.commit()
        conn.close()
        return

    execute(
        """CREATE TABLE IF NOT EXISTS admin_registration_otps (
            id INT AUTO_INCREMENT PRIMARY KEY,
            email VARCHAR(150) NOT NULL UNIQUE,
            otp_hash VARCHAR(255) NOT NULL,
            expires_at DATETIME NOT NULL,
            attempts INT NOT NULL DEFAULT 0,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        ) ENGINE=InnoDB"""
    )


def ensure_initialized() -> None:
    """Fast idempotent schema + seed bootstrap for serverless cold starts."""
    if Config.DB_MODE != "sqlite_test":
        try:
            row = fetch_one("SELECT COUNT(*) AS cnt FROM admins WHERE approval_status IS NOT NULL")
            if row and int(row.get("cnt") or 0) > 0:
                ensure_printing_tables()
                ensure_admin_reg_otp_table()
                return
        except Exception:
            pass
        try:
            init_schema()
            ensure_printing_tables()
            ensure_admin_reg_otp_table()
            seed_database()
            return
        except Exception:
            if not Config.IS_VERCEL:
                raise
            # Graceful fallback to writable /tmp SQLite if Cloud MySQL rejects CREATE DATABASE or schema init on Vercel
            Config.DB_MODE = "sqlite_test"
            reset_mysql_pool()

    try:
        row = fetch_one("SELECT COUNT(*) AS cnt FROM admins")
        if row and int(row.get("cnt") or 0) > 0:
            ensure_printing_tables()
            ensure_admin_reg_otp_table()
            return
    except Exception:
        pass
    init_schema()
    ensure_printing_tables()
    ensure_admin_reg_otp_table()
    seed_database()


if __name__ == "__main__":
    init_schema()
    seeded = seed_database()
    print("Database initialized.", "Sample data seeded." if seeded else "Existing data preserved.")
