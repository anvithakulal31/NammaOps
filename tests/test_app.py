"""End-to-end verification tests covering Auth, RBAC, all 10 AI Agents, Confirmation Gate, and Hackathon Scenarios 1-6."""

from __future__ import annotations

import os
from pathlib import Path
import re
import sys
import tempfile
import unittest

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

# Use isolated temporary directories & SQLite test DB mode when running unit tests
_tmp_runtime = Path(tempfile.gettempdir()) / "ops_copilot_test_runtime"
_tmp_runtime.mkdir(parents=True, exist_ok=True)
_tmp_db = _tmp_runtime / "ops_copilot_test_suite.db"
os.environ["OPS_RUNTIME_DIR"] = str(_tmp_runtime)
os.environ["DB_MODE"] = "sqlite_test"
os.environ["SQLITE_TEST_PATH"] = str(_tmp_db)
os.environ["LLM_API_KEY"] = ""  # Test deterministic Demo Agentic Engine reliably
os.environ["SMTP_USER"] = ""
os.environ["SMTP_PASSWORD"] = ""

from config import Config
from database.db import fetch_one
from database.init_db import init_schema, seed_database
from app import create_app


class OperationsCopilotEndToEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if _tmp_db.exists():
            _tmp_db.unlink()
        Config.DB_MODE = "sqlite_test"
        Config.SQLITE_TEST_PATH = str(_tmp_db)
        Config.LLM_API_KEY = ""
        Config.SMTP_USER = ""
        Config.SMTP_PASSWORD = ""
        Config.ensure_directories()
        init_schema()
        seed_database(force=True)
        cls.app = create_app()
        cls.app.testing = True

    def setUp(self) -> None:
        self.admin_client = self.app.test_client()
        self.cust_client = self.app.test_client()

    def _login(self, client, identifier: str, password: str):
        return client.post("/api/auth/login", json={"identifier": identifier, "password": password})

    def test_01_auth_and_secure_admin_registration(self) -> None:
        log_file = Config.LOG_DIR / "demo_mail.log"
        if log_file.exists():
            log_file.unlink()

        # Cannot register as admin without requesting and verifying OTP
        no_otp_admin = self.app.test_client().post(
            "/api/auth/register-admin",
            json={
                "username": "rogue_admin",
                "email": "rogue@example.in",
                "password": "Password@123",
                "confirm_password": "Password@123",
                "otp": "123456",
            },
        )
        self.assertEqual(no_otp_admin.status_code, 400)

        # Send Admin Registration OTP (never leaked in JSON)
        otp_req = self.app.test_client().post(
            "/api/auth/register-admin/send-otp",
            json={
                "username": "newowner",
                "email": "newowner@example.in",
            },
        )
        self.assertEqual(otp_req.status_code, 200)
        otp_json = otp_req.get_json()
        self.assertTrue(otp_json["ok"])
        self.assertNotIn("otp", otp_json)

        mail_txt = log_file.read_text(encoding="utf-8")
        m = re.search(r"account creation is:\s*(\d{6})", mail_txt)
        self.assertIsNotNone(m)
        reg_otp = m.group(1)

        # Wrong OTP rejected
        wrong_otp_reg = self.app.test_client().post(
            "/api/auth/register-admin",
            json={
                "username": "newowner",
                "email": "newowner@example.in",
                "password": "Password@123",
                "confirm_password": "Password@123",
                "otp": "000000",
            },
        )
        self.assertEqual(wrong_otp_reg.status_code, 401)

        # Valid OTP succeeds without needing invitation code
        ok_admin = self.app.test_client().post(
            "/api/auth/register-admin",
            json={
                "username": "newowner",
                "email": "newowner@example.in",
                "business_name": "Namma Demo Shop",
                "password": "Password@123",
                "confirm_password": "Password@123",
                "otp": reg_otp,
            },
        )
        self.assertEqual(ok_admin.status_code, 201)

        # Valid user registration + password mismatch check
        mismatch = self.app.test_client().post(
            "/api/auth/register-user",
            json={
                "username": "testbuyer",
                "email": "testbuyer@example.in",
                "password": "Password@123",
                "confirm_password": "Different@123",
            },
        )
        self.assertEqual(mismatch.status_code, 400)

        ok_user = self.app.test_client().post(
            "/api/auth/register-user",
            json={
                "username": "testbuyer",
                "email": "testbuyer@example.in",
                "password": "Password@123",
                "confirm_password": "Password@123",
            },
        )
        self.assertEqual(ok_user.status_code, 201)

    def test_02_admin_forgot_password_otp_never_leaked_and_resets(self) -> None:
        log_file = Config.LOG_DIR / "demo_mail.log"
        if log_file.exists():
            log_file.unlink()

        client = self.app.test_client()
        send_res = client.post("/api/auth/admin/forgot-password/send-otp", json={"email": "admin@opscopilot.in"})
        self.assertEqual(send_res.status_code, 200)
        body = send_res.get_json()
        self.assertTrue(body["ok"])
        # Ensure OTP is NOT present in HTTP JSON response
        self.assertNotIn("otp", body)
        self.assertRegex(body["message"], r"verification OTP has been sent")

        # Read OTP from server-side demo mail log to verify full flow
        mail_txt = log_file.read_text(encoding="utf-8")
        m = re.search(r"reset is:\s*(\d{6})", mail_txt)
        self.assertIsNotNone(m)
        otp = m.group(1)

        ver_res = client.post("/api/auth/admin/forgot-password/verify-otp", json={"email": "admin@opscopilot.in", "otp": otp})
        self.assertEqual(ver_res.status_code, 200)
        token = ver_res.get_json()["reset_token"]

        rst_res = client.post(
            "/api/auth/admin/forgot-password/reset",
            json={
                "email": "admin@opscopilot.in",
                "reset_token": token,
                "new_password": "NewAdmin@123",
                "confirm_password": "NewAdmin@123",
            },
        )
        self.assertEqual(rst_res.status_code, 200)

        # Login with updated password, then restore Admin@123 for remaining tests
        login_new = client.post("/api/auth/login", json={"identifier": "admin@opscopilot.in", "password": "NewAdmin@123"})
        self.assertEqual(login_new.status_code, 200)
        from werkzeug.security import generate_password_hash
        from database.db import execute
        execute("UPDATE admins SET password_hash = %s WHERE email = %s", (generate_password_hash("Admin@123"), "admin@opscopilot.in"))

    def test_03_rbac_customer_cannot_access_admin_endpoints_or_tools(self) -> None:
        login = self._login(self.cust_client, "ananya@example.in", "Customer@123")
        self.assertEqual(login.status_code, 200)

        forbidden_api = self.cust_client.get("/api/admin/overview")
        self.assertEqual(forbidden_api.status_code, 403)

        forbidden_ai = self.cust_client.post(
            "/api/assistant/chat",
            json={"message": "Show monthly turnover and total business profit", "language": "en"},
        )
        self.assertEqual(forbidden_ai.status_code, 400)
        self.assertFalse(forbidden_ai.get_json()["ok"])

    def test_04_scenario_1_admin_inventory_automation(self) -> None:
        self._login(self.admin_client, "admin@opscopilot.in", "Admin@123")
        before = fetch_one("SELECT available_quantity FROM inventory WHERE product_id = 1")["available_quantity"]

        res = self.admin_client.post(
            "/api/assistant/chat",
            json={"message": "Add 50 blue pens to stock.", "language": "en", "session_id": "test_admin"},
        )
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["agent_used"], "InventoryAgent")

        after = fetch_one("SELECT available_quantity FROM inventory WHERE product_id = 1")["available_quantity"]
        self.assertEqual(after, before + 50)

    def test_05_scenario_2_sales_report_pdf_and_excel(self) -> None:
        self._login(self.admin_client, "admin@opscopilot.in", "Admin@123")
        res = self.admin_client.post(
            "/api/assistant/chat",
            json={"message": "Generate today's sales report.", "language": "en"},
        )
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["agent_used"], "ReportGenerationAgent")
        dl_url = data["tool_results"][0]["result"]["download_url"]
        with self.admin_client.get(dl_url) as dl:
            self.assertEqual(dl.status_code, 200)
            self.assertTrue(dl.data.startswith(b"%PDF"))

        # Also test Excel export endpoint
        xl = self.admin_client.post("/api/admin/reports/generate", json={"report_type": "inventory", "export_format": "excel"})
        self.assertEqual(xl.status_code, 200)
        xl_url = xl.get_json()["download_url"]
        with self.admin_client.get(xl_url) as xl_dl:
            self.assertEqual(xl_dl.status_code, 200)
            self.assertTrue(xl_dl.data.startswith(b"PK"))  # Valid .xlsx zip header

    def test_06_scenario_3_and_4_customer_search_and_booking(self) -> None:
        self._login(self.cust_client, "ananya@example.in", "Customer@123")

        # Scenario 3: Customer searches "Where can I find blue pens near me?"
        search_res = self.cust_client.post(
            "/api/assistant/chat",
            json={"message": "Where can I find blue pens near me?", "language": "en", "lat": 12.9784, "lng": 77.6408},
        )
        self.assertEqual(search_res.status_code, 200)
        s_data = search_res.get_json()
        self.assertTrue(s_data["ok"])
        self.assertEqual(s_data["agent_used"], "ShopDiscoveryAgent")
        nearest = s_data["tool_results"][0]["result"]["nearest_available_shop"]
        self.assertIsNotNone(nearest)
        self.assertIn("Blue Pen", nearest["product_name"])

        # Scenario 4: Customer books 5 blue pens
        book_res = self.cust_client.post(
            "/api/assistant/chat",
            json={"message": "Book 5 blue pens from the nearest shop.", "language": "en"},
        )
        self.assertEqual(book_res.status_code, 200)
        b_data = book_res.get_json()
        self.assertTrue(b_data["ok"])
        self.assertEqual(b_data["agent_used"], "OrderAgent")
        self.assertTrue(b_data["tool_results"][0]["result"]["booking_code"].startswith("BKG-"))

    def test_07_scenario_5_billing_and_confirmation_workflow(self) -> None:
        self._login(self.admin_client, "admin@opscopilot.in", "Admin@123")

        # Scenario 5: Generate invoice for order 105
        inv_res = self.admin_client.post(
            "/api/assistant/chat",
            json={"message": "Generate the invoice for order 105.", "language": "en"},
        )
        self.assertEqual(inv_res.status_code, 200)
        inv_data = inv_res.get_json()
        self.assertTrue(inv_data["ok"])
        self.assertEqual(inv_data["agent_used"], "BillingAgent")
        dl_url = inv_data["tool_results"][0]["result"]["download_url"]
        with self.admin_client.get(dl_url) as inv_dl:
            self.assertEqual(inv_dl.status_code, 200)

        # Confirmation gate: updating price requires explicit confirmation
        price_req = self.admin_client.post(
            "/api/assistant/chat",
            json={"message": "Update the price of notebooks to 40 rupees.", "language": "kn"},
        )
        self.assertEqual(price_req.status_code, 200)
        p_data = price_req.get_json()
        conf = p_data.get("confirmation")
        self.assertIsNotNone(conf)
        self.assertTrue(conf["requires_confirmation"])

        # Confirm the action
        conf_res = self.admin_client.post(
            "/api/assistant/confirm",
            json={"action_token": conf["action_token"], "approve": True},
        )
        self.assertEqual(conf_res.status_code, 200)
        self.assertTrue(conf_res.get_json()["ok"])
        updated_nb = fetch_one("SELECT selling_price FROM products WHERE sku = 'SKU-NBK-01'")
        self.assertEqual(float(updated_nb["selling_price"]), 40.0)

    def test_08_scenario_6_low_stock_alert_and_sandbox_payment(self) -> None:
        self._login(self.admin_client, "admin@opscopilot.in", "Admin@123")
        alert_res = self.admin_client.post(
            "/api/assistant/chat",
            json={"message": "Which products are running out of stock?", "language": "hi"},
        )
        self.assertEqual(alert_res.status_code, 200)
        self.assertTrue(alert_res.get_json()["ok"])
        self.assertGreaterEqual(alert_res.get_json()["tool_results"][0]["result"]["count"], 1)

        # Customer sandbox payment flow
        self._login(self.cust_client, "priya@example.in", "Customer@123")
        sbx = self.cust_client.post("/api/customer/payments/create-sandbox-order", json={"order_id": 106})
        self.assertEqual(sbx.status_code, 200)
        gw_id = sbx.get_json()["sandbox"]["gateway_order_id"]

        ver = self.cust_client.post(
            "/api/customer/payments/verify-sandbox",
            json={"order_id": 106, "gateway_order_id": gw_id, "payment_method": "upi_sandbox", "simulate_outcome": "paid"},
        )
        self.assertEqual(ver.status_code, 200)
        self.assertTrue(ver.get_json()["ok"])

        # Feedback AI categorization
        fb = self.cust_client.post(
            "/api/customer/feedback",
            json={"message": "There was a delay in packaging and damaged corner on my box."},
        )
        self.assertEqual(fb.status_code, 201)
        self.assertEqual(fb.get_json()["categorized_as"], "complaint")

    def test_09_all_pages_and_dashboard_apis(self) -> None:
        # Health & Login page
        self.assertEqual(self.app.test_client().get("/api/health").status_code, 200)
        self.assertEqual(self.app.test_client().get("/login").status_code, 200)

        # Admin pages & APIs
        self._login(self.admin_client, "admin@opscopilot.in", "Admin@123")
        self.assertEqual(self.admin_client.get("/admin").status_code, 200)
        for ep in (
            "/api/admin/overview",
            "/api/admin/inventory",
            "/api/admin/orders",
            "/api/admin/invoices",
            "/api/admin/payments",
            "/api/admin/analytics",
            "/api/admin/customers",
            "/api/admin/feedback",
            "/api/admin/search?q=Pen",
            "/api/admin/notifications",
            "/api/admin/agent-logs",
        ):
            r = self.admin_client.get(ep)
            self.assertEqual(r.status_code, 200, f"Failed endpoint {ep}: {r.data}")
            self.assertTrue(r.get_json()["ok"], f"ok=False on {ep}")

        # Customer pages & APIs
        self._login(self.cust_client, "ananya@example.in", "Customer@123")
        self.assertEqual(self.cust_client.get("/customer").status_code, 200)
        for ep in (
            "/api/customer/search-products?q=Pen",
            "/api/customer/nearby-shops",
            "/api/customer/bookings",
            "/api/customer/payments",
            "/api/customer/feedback",
            "/api/customer/profile",
            "/api/customer/notifications",
        ):
            r = self.cust_client.get(ep)
            self.assertEqual(r.status_code, 200, f"Failed endpoint {ep}: {r.data}")
            self.assertTrue(r.get_json()["ok"], f"ok=False on {ep}")

    def test_10_printing_center_and_ai_printing_assistant(self) -> None:
        # RBAC: customer blocked from admin printing endpoints
        self._login(self.cust_client, "ananya@example.in", "Customer@123")
        self.assertEqual(self.cust_client.get("/api/admin/print/printers").status_code, 403)
        self.assertEqual(self.cust_client.post("/api/admin/print/execute", json={"document_type": "gst_invoice"}).status_code, 403)

        # Admin Print Center workflows
        self._login(self.admin_client, "admin@opscopilot.in", "Admin@123")
        pr_res = self.admin_client.get("/api/admin/print/printers")
        self.assertEqual(pr_res.status_code, 200)
        self.assertTrue(pr_res.get_json()["ok"])

        # Save print settings (thermal 80mm, landscape, 2 copies, B&W)
        set_res = self.admin_client.post(
            "/api/admin/print/settings",
            json={
                "printer_channel": "browser_print",
                "selected_printer": "browser_native",
                "paper_size": "thermal_80mm",
                "orientation": "landscape",
                "copies": 2,
                "color_mode": "bw",
                "margins_mm": 6,
            },
        )
        self.assertEqual(set_res.status_code, 200)
        self.assertEqual(set_res.get_json()["settings"]["paper_size"], "thermal_80mm")
        self.assertEqual(set_res.get_json()["settings"]["copies"], 2)

        # Test previews for invoice, payment receipt, daily sales report, inventory sheet, booking
        for doc_type, ref_id, expected_txt in (
            ("gst_invoice", "105", "ABC Stationery"),
            ("payment_receipt", "", "PAYMENT RECEIPT"),
            ("daily_sales_report", "", "DAILY SALES REPORT"),
            ("inventory_sheet", "", "INVENTORY &amp; STOCK SHEET"),
            ("booking_confirmation", "BKG-5001", "BKG-5001"),
        ):
            pv = self.admin_client.post("/api/admin/print/preview", json={"document_type": doc_type, "reference_id": ref_id})
            self.assertEqual(pv.status_code, 200, f"Preview failed for {doc_type}")
            pv_data = pv.get_json()
            self.assertTrue(pv_data["ok"])
            self.assertIn(expected_txt, pv_data["print_html"])

        # Execute browser print fallback (honest status: browser_dialog_opened)
        ex_browser = self.admin_client.post(
            "/api/admin/print/execute",
            json={"document_type": "payment_receipt", "printer_channel": "browser_print"},
        )
        self.assertEqual(ex_browser.status_code, 200)
        self.assertEqual(ex_browser.get_json()["status"], "browser_dialog_opened")

        # Execute disconnected OS printer -> must honestly report printer_unavailable
        ex_bad_os = self.admin_client.post(
            "/api/admin/print/execute",
            json={"document_type": "gst_invoice", "reference_id": "105", "printer_channel": "os_spooler", "selected_printer": "NonExistent_USB_Printer"},
        )
        self.assertEqual(ex_bad_os.status_code, 400)
        self.assertEqual(ex_bad_os.get_json()["status"], "printer_unavailable")

        # Execute disconnected QZ Tray -> must honestly report printer_unavailable
        ex_bad_qz = self.admin_client.post(
            "/api/admin/print/execute",
            json={"document_type": "gst_invoice", "reference_id": "105", "printer_channel": "qz_tray", "qz_connected": False},
        )
        self.assertEqual(ex_bad_qz.status_code, 400)
        self.assertEqual(ex_bad_qz.get_json()["status"], "printer_unavailable")

        # AI Printing Assistant command -> preview + confirmation -> confirm -> print history logged
        ai_print = self.admin_client.post(
            "/api/assistant/chat",
            json={"message": "Print the invoice for order 105.", "language": "en"},
        )
        self.assertEqual(ai_print.status_code, 200)
        ai_data = ai_print.get_json()
        self.assertEqual(ai_data["agent_used"], "PrintingAgent")
        conf = ai_data.get("confirmation")
        self.assertIsNotNone(conf)
        self.assertTrue(conf["requires_confirmation"])
        self.assertIn("print-doc", conf["preview_html"])

        conf_exec = self.admin_client.post(
            "/api/assistant/confirm",
            json={"action_token": conf["action_token"], "approve": True},
        )
        self.assertEqual(conf_exec.status_code, 200)
        self.assertTrue(conf_exec.get_json()["ok"])
        self.assertEqual(conf_exec.get_json()["result"]["status"], "browser_dialog_opened")

        # Verify print_jobs history persisted
        hist = self.admin_client.get("/api/admin/print/history")
        self.assertEqual(hist.status_code, 200)
        self.assertGreaterEqual(len(hist.get_json()["history"]), 4)

    def test_11_voice_assistant_navigation_and_spoken_reply(self) -> None:
        self._login(self.admin_client, "admin@opscopilot.in", "Admin@123")

        # 1. "What are the pending bills?" -> PaymentAgent + navigate_to='payments' + spoken_reply
        r_bills = self.admin_client.post(
            "/api/assistant/chat",
            json={"message": "What are the pending bills?", "language": "en"},
        )
        self.assertEqual(r_bills.status_code, 200)
        d_bills = r_bills.get_json()
        self.assertTrue(d_bills["ok"])
        self.assertEqual(d_bills["agent_used"], "PaymentAgent")
        self.assertEqual(d_bills["navigate_to"], "payments")
        self.assertIn("Rupees", d_bills["spoken_reply"])

        # 2. Explicit voice navigation command ("Open print center")
        r_nav = self.admin_client.post(
            "/api/assistant/chat",
            json={"message": "Open print center", "language": "en"},
        )
        self.assertEqual(r_nav.status_code, 200)
        self.assertEqual(r_nav.get_json()["navigate_to"], "print")

        # 3. Inventory & Billing auto-navigation tags
        r_inv = self.admin_client.post("/api/assistant/chat", json={"message": "Show inventory", "language": "en"})
        self.assertEqual(r_inv.get_json()["navigate_to"], "inventory")
        r_bil = self.admin_client.post("/api/assistant/chat", json={"message": "Generate invoice for order 105", "language": "en"})
        self.assertEqual(r_bil.get_json()["navigate_to"], "billing")

        # 4. Audio transcribe endpoint returns clean offline_fallback when LLM_API_KEY is absent
        import io
        tr_res = self.admin_client.post(
            "/api/assistant/transcribe",
            data={"audio": (io.BytesIO(b"RIFFdemo"), "cmd.wav"), "language": "en"},
            content_type="multipart/form-data",
        )
        self.assertEqual(tr_res.status_code, 400)
        self.assertTrue(tr_res.get_json()["offline_fallback"])

        # 5. Admin Stock CRUD (Create -> Edit Qty/Threshold -> Delete)
        cr = self.admin_client.post(
            "/api/admin/inventory",
            json={"name": "Gel Pen Box", "category": "Stationery", "shop_id": 1, "purchase_price": 40, "selling_price": 60, "available_quantity": 25, "reorder_threshold": 10},
        )
        self.assertEqual(cr.status_code, 201)
        new_pid = cr.get_json()["product_id"]
        up = self.admin_client.put(
            f"/api/admin/inventory/{new_pid}",
            json={"available_quantity": 5, "reorder_threshold": 10, "selling_price": 65},
        )
        self.assertEqual(up.status_code, 200)
        inv_after = self.admin_client.get("/api/admin/inventory?q=Gel+Pen+Box").get_json()["items"][0]
        self.assertEqual(inv_after["available_quantity"], 5)
        self.assertEqual(inv_after["stock_status"], "low_stock")
        dl = self.admin_client.delete(f"/api/admin/inventory/{new_pid}")
        self.assertEqual(dl.status_code, 200)

        # 6. Customer Available Stocks endpoint & AI stock query (never leaks purchase_price)
        self._login(self.cust_client, "ananya@example.in", "Customer@123")
        st_res = self.cust_client.get("/api/customer/stocks?in_stock_only=true")
        self.assertEqual(st_res.status_code, 200)
        st_data = st_res.get_json()
        self.assertTrue(st_data["ok"])
        self.assertGreaterEqual(st_data["count"], 5)
        self.assertNotIn("purchase_price", st_data["stocks"][0])

        ai_st = self.cust_client.post(
            "/api/assistant/chat",
            json={"message": "What stocks are available right now?", "language": "en"},
        )
        self.assertEqual(ai_st.status_code, 200)
        self.assertEqual(ai_st.get_json()["agent_used"], "ShopDiscoveryAgent")
        self.assertIn("Currently available stocks", ai_st.get_json()["reply"])

        # 7. All 7 PDF Report Types + Print Center Download PDF
        self._login(self.admin_client, "admin@opscopilot.in", "Admin@123")
        for rtype in ("daily_sales", "weekly_business", "monthly_turnover", "inventory", "orders", "payments", "customers"):
            rr = self.admin_client.post("/api/admin/reports/generate", json={"report_type": rtype, "export_format": "pdf"})
            self.assertEqual(rr.status_code, 200, f"PDF failed for {rtype}")
            with self.admin_client.get(rr.get_json()["download_url"]) as pdf_resp:
                self.assertEqual(pdf_resp.status_code, 200)
                self.assertTrue(pdf_resp.data.startswith(b"%PDF"))

        pr_pdf = self.admin_client.post("/api/admin/print/download-pdf", json={"document_type": "gst_invoice", "reference_id": "105"})
        self.assertEqual(pr_pdf.status_code, 200)
        with self.admin_client.get(pr_pdf.get_json()["download_url"]) as pr_dl:
            self.assertEqual(pr_dl.status_code, 200)
            self.assertTrue(pr_dl.data.startswith(b"%PDF"))

    def test_12_multi_admin_stock_isolation_and_add_shop(self) -> None:
        from werkzeug.security import generate_password_hash
        from database.db import execute

        # 1. Request Admin OTP for second admin account & verify via known OTP hash
        otp_req = self.app.test_client().post(
            "/api/auth/register-admin/send-otp",
            json={"email": "admin2@nammaops.in", "username": "kiran_owner"},
        )
        self.assertEqual(otp_req.status_code, 200)
        execute(
            "UPDATE admin_registration_otps SET otp_hash = %s WHERE LOWER(email) = 'admin2@nammaops.in'",
            (generate_password_hash("654321"),),
        )
        reg = self.app.test_client().post(
            "/api/auth/register-admin",
            json={
                "username": "kiran_owner",
                "email": "admin2@nammaops.in",
                "password": "Admin2@123",
                "confirm_password": "Admin2@123",
                "otp": "654321",
            },
        )
        self.assertEqual(reg.status_code, 201)

        # 2. Login as Admin 2 -> starts with 1 auto-created shop and 0 stocks (never sees Admin 1's stocks)
        admin2_client = self.app.test_client()
        self._login(admin2_client, "admin2@nammaops.in", "Admin2@123")
        ov2 = admin2_client.get("/api/admin/overview").get_json()
        self.assertTrue(ov2["ok"])
        self.assertEqual(ov2["cards"]["total_products"], 0)
        self.assertEqual(ov2["cards"]["total_stock"], 0)
        self.assertEqual(len(ov2["shops"]), 1)

        inv2_init = admin2_client.get("/api/admin/inventory").get_json()
        self.assertEqual(len(inv2_init["items"]), 0)

        # 3. Admin 2 adds a new shop/branch and adds a stock item to it
        add_shop = admin2_client.post(
            "/api/admin/shops",
            json={"name": "Kiran Electronics Branch", "category": "Electronics", "city": "Bengaluru"},
        )
        self.assertEqual(add_shop.status_code, 201)
        new_shop_id = add_shop.get_json()["shop"]["id"]
        self.assertEqual(len(admin2_client.get("/api/admin/shops").get_json()["shops"]), 2)

        add_prod = admin2_client.post(
            "/api/admin/inventory",
            json={
                "name": "USB-C Fast Charger",
                "category": "Electronics",
                "shop_id": new_shop_id,
                "purchase_price": 220,
                "selling_price": 399,
                "available_quantity": 30,
                "unit": "box",
                "gst_rate": 18,
            },
        )
        self.assertEqual(add_prod.status_code, 201)

        # 4. Admin 2 cannot modify/delete Admin 1's product (id=1), nor assign stock to Admin 1's shop (id=1)
        self.assertEqual(admin2_client.put("/api/admin/inventory/1", json={"available_quantity": 999}).status_code, 403)
        self.assertEqual(admin2_client.delete("/api/admin/inventory/1").status_code, 403)
        self.assertEqual(
            admin2_client.post(
                "/api/admin/inventory",
                json={"name": "Hijack Item", "shop_id": 1, "purchase_price": 10, "selling_price": 20, "available_quantity": 5},
            ).status_code,
            403,
        )

        # 5. Admin 2 AI Assistant add_stock creates stock strictly inside Admin 2's shop
        ai_add = admin2_client.post(
            "/api/assistant/chat",
            json={"message": "Add 12 units of Smart LED Bulb", "language": "en"},
        )
        self.assertEqual(ai_add.status_code, 200)
        inv2_after = admin2_client.get("/api/admin/inventory").get_json()["items"]
        self.assertEqual(len(inv2_after), 2)

        # 6. Admin 1 still sees only Admin 1's stocks (neither USB-C Fast Charger nor Smart LED Bulb)
        self._login(self.admin_client, "admin@opscopilot.in", "Admin@123")
        inv1_names = [x["name"] for x in self.admin_client.get("/api/admin/inventory").get_json()["items"]]
        self.assertNotIn("USB-C Fast Charger", inv1_names)
        self.assertNotIn("Smart Led Bulb", inv1_names)

        # 7. Customer sees Admin 2's stock in live Customer Available Stocks
        self._login(self.cust_client, "ananya@example.in", "Customer@123")
        cust_stocks = self.cust_client.get("/api/customer/stocks?q=USB-C+Fast+Charger").get_json()
        self.assertEqual(cust_stocks["count"], 1)
        self.assertEqual(cust_stocks["stocks"][0]["shop_name"], "Kiran Electronics Branch")

    def test_13_vercel_serverless_stateless_downloads_and_config(self) -> None:
        import json
        from pathlib import Path
        from api.index import app as vercel_app
        from config import Config

        # 1. Vercel configuration & WSGI entrypoint checks
        self.assertIsNotNone(vercel_app)
        vcfg = json.loads((Path(Config.BASE_DIR) / "vercel.json").read_text(encoding="utf-8"))
        self.assertEqual(vcfg["routes"][-1]["dest"], "api/index.py")

        # Verify WSGI entrypoint routes both direct paths and /api/index cleanly
        vc = vercel_app.test_client()
        self.assertEqual(vc.get("/").status_code, 302)
        self.assertEqual(vc.get("/login").status_code, 200)
        self.assertEqual(vc.get("/api/index").status_code, 302)
        vh = vc.get("/api/health")
        self.assertEqual(vh.status_code, 200)
        self.assertTrue(vh.get_json()["ok"])
        with vc.get("/static/css/styles.css") as css_resp:
            self.assertEqual(css_resp.status_code, 200)
        with vc.get("/static/img/nammaops-logo.png") as logo_resp:
            self.assertEqual(logo_resp.status_code, 200)
            self.assertTrue(logo_resp.data.startswith(b"\x89PNG"))

        # 2. Health endpoint exposes serverless readiness metadata
        health = self.app.test_client().get("/api/health").get_json()
        self.assertTrue(health["ok"])
        self.assertIn("db_mode", health)
        self.assertIn("vercel", health)

        # 3. Stateless PDF regeneration when /tmp file is missing (multi-instance Vercel)
        self._login(self.admin_client, "admin@opscopilot.in", "Admin@123")
        inv_res = self.admin_client.post("/api/admin/invoices/generate", json={"order_id": 105}).get_json()
        inv_file = Config.INVOICE_DIR / inv_res["pdf_filename"]
        if inv_file.exists():
            inv_file.unlink()
        with self.admin_client.get(inv_res["download_url"]) as dl_inv:
            self.assertEqual(dl_inv.status_code, 200)
            self.assertTrue(dl_inv.data.startswith(b"%PDF"))

        rep_res = self.admin_client.post(
            "/api/admin/reports/generate",
            json={"report_type": "inventory", "export_format": "pdf"},
        ).get_json()
        rep_file = Config.REPORT_DIR / rep_res["filename"]
        if rep_file.exists():
            rep_file.unlink()
        with self.admin_client.get(rep_res["download_url"]) as dl_rep:
            self.assertEqual(dl_rep.status_code, 200)
            self.assertTrue(dl_rep.data.startswith(b"%PDF"))


if __name__ == "__main__":
    unittest.main()
