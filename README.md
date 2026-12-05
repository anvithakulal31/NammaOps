# NammaOps — Agentic AI Automation for Indian Micro & Small Businesses

**NammaOps** is an end-to-end Agentic AI web application built with **Python (Flask)**, **MySQL**, **Chart.js**, and an **11-Agent Orchestration Architecture** designed for Indian MSMEs and local shoppers.

---

## Key Capabilities

### 1. Secure Role-Based Authentication
- **Login Page** (`Email ID or Username`, `Password`, `Forgot Password`, `Create User Account`, `Create Admin Account`).
- **User Registration** with password confirmation validation.
- **Secure Admin Registration** protected by an **Admin Invitation Code** (`ADMIN_INVITE_CODE`) or **Existing Admin Approval** (`approval_status = 'pending'`) — ordinary users cannot escalate privileges.
- **Admin Forgot Password** via time-limited 6-digit email OTP (`SMTP`), stored hashed in MySQL and never exposed on the frontend.

### 2. Agentic AI Architecture (10 Specialized Agents + Central Orchestrator)
1. **BusinessOperationsAgent** — Business KPIs & cross-module executive operations.
2. **InventoryAgent** — Natural-language stock additions, low/out-of-stock detection, restock recommendations, price updates & deletions (confirmation-gated).
3. **OrderAgent** — Order processing, status updates, delayed order detection, customer pickup bookings.
4. **BillingAgent** — Automated GST billing, discounts, ReportLab PDF invoices, and confirmation-gated customer email sharing.
5. **PaymentAgent** — Paid/pending/failed payment tracking, outstanding totals, Razorpay sandbox checkout.
6. **SalesAnalyticsAgent** — Daily/weekly/monthly turnover, expenses, estimated net profit, best-selling products.
7. **CustomerSupportAgent** — Customer purchase insights & AI-categorized feedback/complaints.
8. **ShopDiscoveryAgent** — Live inventory search across registered shops, Haversine distance ranking, Google Maps/Places discovery.
9. **NotificationAgent** — Low-stock alerts, payment reminders (confirmation-gated), unread notifications.
10. **ReportGenerationAgent** — Downloadable **PDF** and **Excel (`.xlsx`)** reports across sales, inventory, orders, payments, and customers.

### 3. Multilingual & Multimodal Experience
- Language selector supporting **English**, **Kannada (ಕನ್ನಡ)**, **Hindi (हिन्दी)**, and **Tulu (ತುಳು)**.
- Voice command input & spoken responses via Web Speech API + file/image attachment support.
- Clearly labelled **Demo Mode** when external API keys (`LLM_API_KEY`, `GOOGLE_MAPS_API_KEY`, `SMTP_*`, `RAZORPAY_*`) are not provided, while keeping all MySQL operations, PDF/Excel generation, and RBAC fully functional.

---

## Project Structure

```
├── app.py                     # Main Flask application entry point
├── config.py                  # Environment configuration loader
├── requirements.txt
├── .env.example
├── database/
│   ├── schema.sql             # MySQL 8.0 schema (all 18 core tables + pending_confirmations)
│   ├── seed.sql               # SQL seed script
│   ├── db.py                  # MySQL connection pool & query helpers
│   └── init_db.py             # Python MySQL schema & realistic MSME data seeder
├── backend/
│   ├── auth.py                # Login, User/Admin registration, OTP reset, RBAC decorators
│   ├── admin_routes.py        # Admin dashboard REST APIs
│   ├── customer_routes.py     # Customer dashboard REST APIs
│   ├── assistant_routes.py    # AI assistant chat, file upload, confirmations, language
│   └── validators.py          # Input validation helpers
├── agents/
│   ├── tools.py               # RBAC-enforced backend tools, confirmation gate & audit logging
│   ├── specialized_agents.py  # Explicit classes for all 10 specialized agents
│   └── orchestrator.py        # Central AI Orchestrator (live LLM tool-calling + Demo Agentic Engine)
├── integrations/
│   ├── llm_client.py          # Gemini & OpenAI-compatible tool-calling client
│   ├── maps_service.py        # Google Maps/Places API + Haversine + Demo Map listings
│   ├── email_service.py       # SMTP sender + secure server-only Demo Mode log
│   ├── payment_service.py     # Payment gateway sandbox (no raw card storage)
│   ├── pdf_service.py         # ReportLab GST invoice & report PDFs
│   ├── excel_service.py       # Excel (.xlsx) report exporter
│   └── speech_service.py      # Language & file inspection helpers
├── frontend/
│   ├── templates/             # login.html, admin_dashboard.html, customer_dashboard.html
│   └── static/                # css/styles.css, js/auth.js, js/admin.js, js/customer.js, js/i18n.js
└── tests/
    └── test_app.py            # Automated end-to-end test suite
```

---

## Setup Instructions (MySQL + Flask)

1. **Create and configure `.env`**
   ```bash
   copy .env.example .env
   ```
   Set `MYSQL_HOST`, `MYSQL_USER`, `MYSQL_PASSWORD`, `MYSQL_DATABASE=operations_copilot`, `SECRET_KEY`, and `ADMIN_INVITE_CODE`.
   Optionally set `LLM_API_KEY` (Gemini/OpenAI), `GOOGLE_MAPS_API_KEY`, `SMTP_*`, and `RAZORPAY_KEY_ID`/`RAZORPAY_KEY_SECRET`.

2. **Install Python dependencies**
   ```bash
   pip install -r requirements.txt
   ```

3. **Initialize MySQL Schema & Seed Sample Data**
   Ensure MySQL Server 8.0 is running, then run:
   ```bash
   python database/init_db.py
   ```
   *(Or import `database/schema.sql` and run `python database/init_db.py` to insert PBKDF2-hashed demo users and rich MSME sample records.)*

4. **Run the Application**
   ```bash
   python app.py
   ```
   Open `http://127.0.0.1:5000` in your browser.

### Default Demo Accounts (Seeded by `init_db.py`)
- **Admin:** `admin@opscopilot.in` / `Admin@123`
- **Customer:** `ananya@example.in` / `Customer@123`
- **Admin Invitation Code (`.env.example`):** `OPSCOPILOT-ADMIN-2026`

---

## Running Automated Tests

```bash
python -m unittest discover -s tests -v
```

---

## Deploy to Vercel

This project includes [api/index.py](api/index.py), [vercel.json](vercel.json), and [.vercelignore](.vercelignore) configured for Vercel Python Serverless Functions:

1. **Zero-Config Preview Mode:** Deploying directly without external DB env vars automatically uses `/tmp/nammaops` for runtime storage, auto-bootstraps the schema/seed data on cold start, and regenerates invoice/report PDFs on demand across serverless instances.
2. **Production Persistence (Recommended):** Connect a managed Cloud MySQL database (Aiven, Railway, TiDB Cloud, PlanetScale, or RDS) by adding these Environment Variables in **Vercel Project Settings**:
   - `SECRET_KEY` (required long random secret so Flask session cookies persist across serverless instances)
   - `MYSQL_URL` (`mysql://user:pass@host:port/dbname?ssl=true`) **or** `MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_USER`, `MYSQL_PASSWORD`, `MYSQL_DATABASE`, `MYSQL_SSL=True`
   - Optional: `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, `LLM_API_KEY`, `GOOGLE_MAPS_API_KEY`
3. **Deploy via Vercel CLI:**
   ```bash
   npx vercel --prod
   ```
