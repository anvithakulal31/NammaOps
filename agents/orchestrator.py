"""Central AI Orchestrator: routes user intent to the 10 specialized agents with live LLM or Demo Agentic Engine."""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

from agents.specialized_agents import ALL_AGENTS
from agents.tools import TOOL_SPECS, ToolContext, execute_tool_securely, get_tools_for_role
from database.db import execute_insert, fetch_all
from integrations.llm_client import call_llm_with_tools, is_live_llm_enabled
from integrations.speech_service import inspect_uploaded_file


LANG_NAMES = {
    "en": "English",
    "kn": "Kannada",
    "hi": "Hindi",
    "tcy": "Tulu",
}

TOOL_TO_ADMIN_SECTION = {
    "get_business_overview": "overview",
    "get_inventory_status": "inventory",
    "add_stock": "inventory",
    "update_product_price": "inventory",
    "delete_product": "inventory",
    "get_restock_recommendations": "inventory",
    "list_orders": "orders",
    "update_order_status": "orders",
    "generate_invoice_for_order": "billing",
    "generate_invoices_today": "billing",
    "send_invoice_to_customer": "billing",
    "get_pending_payments": "payments",
    "get_payment_summary": "payments",
    "send_payment_reminder": "payments",
    "get_sales_analytics": "analytics",
    "get_best_selling_products": "analytics",
    "get_customer_insights": "customers",
    "generate_business_report": "reports",
    "print_business_document": "print",
    "get_print_history": "print",
    "check_low_stock_alerts": "inventory",
    "list_notifications": "overview",
}


class AIOrchestrator:
    """Coordinates tool-calling, specialized agent dispatch, RBAC, multilingual replies, and DB logging."""

    def handle_message(
        self,
        actor_role: str,
        actor_id: int,
        message: str,
        language: str = "en",
        session_id: str = "default",
        customer_id: int | None = None,
        user_lat: float = 12.9716,
        user_lng: float = 77.5946,
        attachment_path: Path | None = None,
    ) -> dict[str, Any]:
        clean_msg = (message or "").strip()
        if not clean_msg and not attachment_path:
            return {"ok": False, "error": "Please enter or speak a command."}

        lang = language if language in LANG_NAMES else "en"
        ctx = ToolContext(actor_role=actor_role, actor_id=actor_id, customer_id=customer_id, language=lang)

        attachment_info = inspect_uploaded_file(attachment_path) if attachment_path and attachment_path.exists() else None
        effective_msg = clean_msg
        if attachment_info and not effective_msg:
            effective_msg = f"Analyze uploaded file {attachment_info.get('filename')}"

        self._save_conversation(actor_role, actor_id, session_id, "user", effective_msg, lang, None, str(attachment_path) if attachment_path else None)

        if is_live_llm_enabled():
            response = self._run_live_llm_loop(ctx, effective_msg, session_id, user_lat, user_lng, attachment_path, attachment_info)
        else:
            response = self._run_demo_agentic_router(ctx, effective_msg, user_lat, user_lng, attachment_info)

        self._save_conversation(
            actor_role,
            actor_id,
            session_id,
            "assistant",
            response["reply"],
            lang,
            response.get("agent_used"),
            None,
        )
        return response

    def _run_live_llm_loop(
        self,
        ctx: ToolContext,
        user_msg: str,
        session_id: str,
        user_lat: float,
        user_lng: float,
        attachment_path: Path | None,
        attachment_info: dict[str, Any] | None,
    ) -> dict[str, Any]:
        role_tools = get_tools_for_role(ctx.actor_role)
        tool_schemas = [
            {"name": t.name, "description": t.description, "parameters": t.parameters}
            for t in role_tools
        ]
        history = fetch_all(
            """SELECT sender, message FROM conversations
               WHERE actor_role = %s AND actor_id = %s AND session_id = %s
               ORDER BY id DESC LIMIT 6""",
            (ctx.actor_role, ctx.actor_id, session_id),
        )
        history.reverse()

        lang_label = LANG_NAMES.get(ctx.language, "English")
        sys_prompt = (
            f"You are Operations Copilot AI Assistant acting for role={ctx.actor_role}. "
            f"Respond in {lang_label}. "
            "Always call the appropriate backend tool(s) to read or mutate the database. "
            "Never claim an action succeeded unless the tool returned ok=true. "
            "If a tool returns requires_confirmation=true, clearly present the pending confirmation summary and wait for user approval. "
            f"User coordinates: lat={user_lat}, lng={user_lng}."
        )
        if attachment_info:
            sys_prompt += f" Attached file info: {json.dumps(attachment_info)}."

        llm_messages: list[dict[str, Any]] = [
            {"role": "assistant" if h["sender"] == "assistant" else "user", "content": h["message"]}
            for h in history[:-1]
        ]
        llm_messages.append({"role": "user", "content": user_msg})

        executed_tools: list[dict[str, Any]] = []
        pending_conf: dict[str, Any] | None = None
        agent_used = "BusinessOperationsAgent" if ctx.actor_role == "admin" else "ShopDiscoveryAgent"

        for _ in range(3):
            res = call_llm_with_tools(sys_prompt, llm_messages, tool_schemas, attachment_path)
            if not res.get("ok"):
                # Safe fallback to deterministic engine if external LLM errors out
                return self._run_demo_agentic_router(ctx, user_msg, user_lat, user_lng, attachment_info)

            tool_calls = res.get("tool_calls") or []
            if not tool_calls:
                last_tool = executed_tools[-1]["tool"] if executed_tools else None
                nav = TOOL_TO_ADMIN_SECTION.get(last_tool) if ctx.actor_role == "admin" else None
                reply_txt = res.get("text") or "Done."
                return {
                    "ok": True,
                    "mode": f"live_llm ({res.get('provider')})",
                    "agent_used": agent_used,
                    "reply": reply_txt,
                    "spoken_reply": self._to_spoken_text(reply_txt),
                    "navigate_to": nav,
                    "tool_results": executed_tools,
                    "confirmation": pending_conf,
                }

            for tc in tool_calls:
                tname = tc["name"]
                targs = tc.get("arguments") or {}
                if tname in ("search_products_nearby", "find_nearby_shops", "create_customer_booking"):
                    targs.setdefault("user_lat", user_lat)
                    targs.setdefault("user_lng", user_lng)
                spec = TOOL_SPECS.get(tname)
                if spec:
                    agent_used = spec.agent_name
                t_out = execute_tool_securely(tname, ctx, targs)
                executed_tools.append({"tool": tname, "agent": agent_used, "result": t_out})
                if t_out.get("requires_confirmation"):
                    pending_conf = t_out
                llm_messages.append({"role": "user", "tool_response": {"name": tname, "content": t_out}})

        last_tool = executed_tools[-1]["tool"] if executed_tools else None
        reply_txt = self._format_tool_results_text(ctx.language, executed_tools)
        return {
            "ok": True,
            "mode": "live_llm",
            "agent_used": agent_used,
            "reply": reply_txt,
            "spoken_reply": self._to_spoken_text(reply_txt),
            "navigate_to": TOOL_TO_ADMIN_SECTION.get(last_tool) if ctx.actor_role == "admin" else None,
            "tool_results": executed_tools,
            "confirmation": pending_conf,
        }

    def _run_demo_agentic_router(
        self,
        ctx: ToolContext,
        msg: str,
        user_lat: float,
        user_lng: float,
        attachment_info: dict[str, Any] | None,
    ) -> dict[str, Any]:
        """Deterministic multilingual NLU -> Specialized Agent -> Backend Tool Execution."""
        low = msg.lower()

        if ctx.actor_role == "customer":
            return self._route_customer_intent(ctx, msg, low, user_lat, user_lng, attachment_info)
        return self._route_admin_intent(ctx, msg, low, attachment_info)

    def _route_admin_intent(
        self,
        ctx: ToolContext,
        msg: str,
        low: str,
        attachment_info: dict[str, Any] | None,
    ) -> dict[str, Any]:
        # 0. PrintingAgent: print history or print-ready documents with preview + confirmation
        if "print history" in low or "printed documents" in low:
            res = ALL_AGENTS["PrintingAgent"].run_tool("get_print_history", ctx, {})
            return self._pack("PrintingAgent", "get_print_history", res, ctx.language)

        if any(k in low for k in ("print ", "printout", "ಮುದ್ರಿಸು", "ಪ್ರಿಂಟ್", "प्रिंट")):
            doc_type = "gst_invoice"
            ref_id = self._extract_order_id(low)
            if "receipt" in low or "payment" in low:
                doc_type = "payment_receipt"
            elif "price list" in low:
                doc_type = "product_price_list"
            elif "inventory" in low or "stock" in low:
                doc_type = "inventory_sheet"
            elif "booking" in low:
                doc_type = "booking_confirmation"
                m_bkg = re.search(r"(BKG-\d+)", msg, re.I)
                ref_id = m_bkg.group(1).upper() if m_bkg else ref_id
            elif "daily" in low or "today" in low:
                doc_type = "daily_sales_report"
            elif "monthly" in low or "turnover" in low or "business report" in low:
                doc_type = "monthly_business_report"
            elif "customer" in low and "bill" not in low:
                doc_type = "customer_detail"
            elif "bill" in low:
                doc_type = "customer_bill"
            elif "order" in low and "invoice" not in low:
                doc_type = "order_detail"
            elif "invoice" in low:
                doc_type = "gst_invoice"
                ref_id = ref_id or "105"

            res = ALL_AGENTS["PrintingAgent"].run_tool(
                "print_business_document", ctx, {"document_type": doc_type, "reference_id": ref_id}
            )
            return self._pack("PrintingAgent", "print_business_document", res, ctx.language)

        # 0b. Explicit Pending Bills / Payments check BEFORE invoice generation
        if any(k in low for k in ("pending bill", "pending bills", "unpaid bill", "unpaid bills", "pending payment", "unpaid", "outstanding", "due bill", "ಬಾಕಿ ಬಿಲ್", "बकाया बिल")):
            res = ALL_AGENTS["PaymentAgent"].run_tool("get_pending_payments", ctx, {})
            return self._pack("PaymentAgent", "get_pending_payments", res, ctx.language)

        # 0c. Explicit page navigation commands via voice/text
        if any(k in low for k in ("open ", "go to ", "switch to ", "show page ", "navigate to ")):
            nav_targets = [
                (("print center", "printer", "printing"), "print", "Opening Print Center."),
                (("agent log", "audit log", "logs"), "logs", "Opening Agent Execution Logs."),
                (("report", "reports"), "reports", "Opening Reports Center."),
                (("billing", "invoices"), "billing", "Opening Billing and Invoices."),
                (("payment", "payments"), "payments", "Opening Payments."),
                (("inventory", "stock"), "inventory", "Opening Inventory Management."),
                (("order", "orders", "booking"), "orders", "Opening Order Management."),
                (("analytic", "turnover", "sales"), "analytics", "Opening Sales and Turnover Analytics."),
                (("customer", "feedback"), "customers", "Opening Customer Management."),
                (("overview", "dashboard", "home"), "overview", "Opening Dashboard Overview."),
            ]
            for keys, section, nav_msg in nav_targets:
                if any(k in low for k in keys):
                    return {
                        "ok": True,
                        "mode": "demo_agentic_engine",
                        "agent_used": "BusinessOperationsAgent",
                        "reply": nav_msg,
                        "spoken_reply": nav_msg,
                        "navigate_to": section,
                        "tool_results": [],
                        "confirmation": None,
                    }

        # 1. BillingAgent: generate invoice(s) or send invoice
        if any(k in low for k in ("send invoice", "email invoice", "share invoice", "ಇನ್‌ವಾಯ್ಸ್ ಕಳುಹಿಸಿ", "बिल भेजें")):
            oid = self._extract_order_id(low) or "105"
            res = ALL_AGENTS["BillingAgent"].run_tool("send_invoice_to_customer", ctx, {"order_id": oid})
            return self._pack("BillingAgent", "send_invoice_to_customer", res, ctx.language)

        if any(k in low for k in ("invoice", "bill", "ಬಿಲ್", "ಇನ್‌ವಾಯ್ಸ್", "बिल", "ರಶೀದಿ")):
            if "today" in low and ("all" in low or "completed" in low or "orders" in low):
                res = ALL_AGENTS["BillingAgent"].run_tool("generate_invoices_today", ctx, {})
                return self._pack("BillingAgent", "generate_invoices_today", res, ctx.language)
            oid = self._extract_order_id(low) or "105"
            res = ALL_AGENTS["BillingAgent"].run_tool("generate_invoice_for_order", ctx, {"order_id": oid})
            return self._pack("BillingAgent", "generate_invoice_for_order", res, ctx.language)

        # 2. ReportGenerationAgent
        if any(k in low for k in ("report", "export", "excel", "pdf", "ವರದಿ", "रिपोर्ट")):
            fmt = "excel" if "excel" in low or "xlsx" in low else "pdf"
            rtype = "daily_sales"
            if "week" in low:
                rtype = "weekly_business"
            elif "month" in low or "turnover" in low:
                rtype = "monthly_turnover"
            elif "inventory" in low or "stock" in low:
                rtype = "inventory"
            elif "payment" in low:
                rtype = "payments"
            elif "order" in low:
                rtype = "orders"
            elif "customer" in low:
                rtype = "customers"
            res = ALL_AGENTS["ReportGenerationAgent"].run_tool(
                "generate_business_report", ctx, {"report_type": rtype, "export_format": fmt}
            )
            return self._pack("ReportGenerationAgent", "generate_business_report", res, ctx.language)

        # 3. InventoryAgent: add stock, update price, delete product, low stock, restock
        if any(k in low for k in ("add ", "received", "restock +", "ಸ್ಟಾಕ್ ಸೇರಿಸಿ", "जोड़ें", "ಸೇರಿಸಿ")) and not any(
            k in low for k in ("report", "recommend", "alert")
        ):
            qty, prod = self._extract_qty_and_product(msg)
            if qty and prod:
                res = ALL_AGENTS["InventoryAgent"].run_tool("add_stock", ctx, {"product_name": prod, "quantity": qty})
                return self._pack("InventoryAgent", "add_stock", res, ctx.language)

        if any(k in low for k in ("update price", "change price", "price of", "ಬೆಲೆ ಬದಲಿಸಿ", "कीमत")):
            price, prod = self._extract_price_and_product(msg)
            if price and prod:
                res = ALL_AGENTS["InventoryAgent"].run_tool(
                    "update_product_price", ctx, {"product_name": prod, "new_price": price}
                )
                return self._pack("InventoryAgent", "update_product_price", res, ctx.language)

        if any(k in low for k in ("delete ", "remove product", "deactivate ")):
            prod = re.sub(r"^(delete|remove product|remove|deactivate)\s+", "", msg, flags=re.I).strip()
            res = ALL_AGENTS["InventoryAgent"].run_tool("delete_product", ctx, {"product_name": prod})
            return self._pack("InventoryAgent", "delete_product", res, ctx.language)

        if any(k in low for k in ("running out", "low stock", "out of stock", "restock", "ಕಡಿಮೆ ಸ್ಟಾಕ್", "कम स्टॉक")):
            if "recommend" in low or "fast" in low or "slow" in low:
                res = ALL_AGENTS["InventoryAgent"].run_tool("get_restock_recommendations", ctx, {})
                return self._pack("InventoryAgent", "get_restock_recommendations", res, ctx.language)
            res = ALL_AGENTS["InventoryAgent"].run_tool("get_inventory_status", ctx, {"low_stock_only": True})
            return self._pack("InventoryAgent", "get_inventory_status", res, ctx.language)

        if any(k in low for k in ("inventory", "stock", "products", "ಸ್ಟಾಕ್", "स्टॉक")):
            res = ALL_AGENTS["InventoryAgent"].run_tool("get_inventory_status", ctx, {})
            return self._pack("InventoryAgent", "get_inventory_status", res, ctx.language)

        # 4. PaymentAgent & NotificationAgent
        if any(k in low for k in ("remind", "reminder")):
            oid = self._extract_order_id(low)
            res = ALL_AGENTS["NotificationAgent"].run_tool("send_payment_reminder", ctx, {"order_id": oid})
            return self._pack("NotificationAgent", "send_payment_reminder", res, ctx.language)

        if any(k in low for k in ("pending payment", "unpaid", "outstanding", "payment", "ಪಾವತಿ", "भुगतान")):
            if "summary" in low:
                res = ALL_AGENTS["PaymentAgent"].run_tool("get_payment_summary", ctx, {})
                return self._pack("PaymentAgent", "get_payment_summary", res, ctx.language)
            res = ALL_AGENTS["PaymentAgent"].run_tool("get_pending_payments", ctx, {})
            return self._pack("PaymentAgent", "get_pending_payments", res, ctx.language)

        # 5. SalesAnalyticsAgent
        if any(k in low for k in ("best-selling", "best selling", "top product", "highest revenue", "ಹೆಚ್ಚು ಮಾರಾಟ")):
            res = ALL_AGENTS["SalesAnalyticsAgent"].run_tool("get_best_selling_products", ctx, {"limit": 5})
            return self._pack("SalesAnalyticsAgent", "get_best_selling_products", res, ctx.language)

        if any(k in low for k in ("sales", "revenue", "turnover", "profit", "compare", "business did i make", "ಮಾರಾಟ", "ವ್ಯವಹಾರ", "बिक्री", "कमाई")):
            period = "compare" if "compare" in low else ("month" if "month" in low else ("week" if "week" in low else "today"))
            res = ALL_AGENTS["SalesAnalyticsAgent"].run_tool("get_sales_analytics", ctx, {"period": period})
            return self._pack("SalesAnalyticsAgent", "get_sales_analytics", res, ctx.language)

        # 6. OrderAgent
        if any(k in low for k in ("mark order", "complete order", "confirm order", "cancel order")):
            oid = self._extract_order_id(low) or "106"
            new_st = "completed" if "complete" in low else ("cancelled" if "cancel" in low else "confirmed")
            res = ALL_AGENTS["OrderAgent"].run_tool("update_order_status", ctx, {"order_id": oid, "new_status": new_st})
            return self._pack("OrderAgent", "update_order_status", res, ctx.language)

        if any(k in low for k in ("order", "orders", "ಆರ್ಡರ್", "ऑर्डर")):
            today_only = "today" in low or "ಇಂದಿನ" in low or "आज" in low
            st = "pending" if "pending" in low else None
            res = ALL_AGENTS["OrderAgent"].run_tool("list_orders", ctx, {"status": st, "today_only": today_only})
            return self._pack("OrderAgent", "list_orders", res, ctx.language)

        # 7. CustomerSupportAgent
        if any(k in low for k in ("customer", "feedback", "rating", "ಗ್ರಾಹಕ", "ग्राहक")):
            res = ALL_AGENTS["CustomerSupportAgent"].run_tool("get_customer_insights", ctx, {})
            return self._pack("CustomerSupportAgent", "get_customer_insights", res, ctx.language)

        # 8. NotificationAgent
        if any(k in low for k in ("alert", "notification")):
            res = ALL_AGENTS["NotificationAgent"].run_tool("check_low_stock_alerts", ctx, {})
            return self._pack("NotificationAgent", "check_low_stock_alerts", res, ctx.language)

        # Default: BusinessOperationsAgent overview
        res = ALL_AGENTS["BusinessOperationsAgent"].run_tool("get_business_overview", ctx, {})
        if attachment_info:
            res["attachment_inspected"] = attachment_info
        return self._pack("BusinessOperationsAgent", "get_business_overview", res, ctx.language)

    def _route_customer_intent(
        self,
        ctx: ToolContext,
        msg: str,
        low: str,
        user_lat: float,
        user_lng: float,
        attachment_info: dict[str, Any] | None,
    ) -> dict[str, Any]:
        # Guard against customer asking for admin-only operations
        if any(k in low for k in ("all customers", "monthly turnover", "delete product", "admin report", "total revenue", "business profit")):
            return {
                "ok": False,
                "mode": "demo_agentic_engine",
                "agent_used": "CustomerSupportAgent",
                "reply": self._localize(
                    ctx.language,
                    "Access denied: customer accounts cannot view admin business analytics or modify store inventory.",
                ),
                "tool_results": [],
            }

        # 1. Book / Reserve product
        if any(k in low for k in ("book ", "reserve ", "order ", "buy ", "ಬುಕ್", "बुक", "ऑर्डर")):
            if any(k in low for k in ("previous", "my order", "my booking", "status", "track", "ಹಿಂದಿನ", "मेरे ऑर्डर")):
                res = ALL_AGENTS["OrderAgent"].run_tool("get_my_orders_and_bookings", ctx, {})
                return self._pack("OrderAgent", "get_my_orders_and_bookings", res, ctx.language)
            if "cancel" in low:
                m = re.search(r"(BKG-\d+)", msg, re.I)
                code = m.group(1).upper() if m else ""
                res = ALL_AGENTS["OrderAgent"].run_tool("cancel_my_booking", ctx, {"booking_code": code})
                return self._pack("OrderAgent", "cancel_my_booking", res, ctx.language)

            qty, prod = self._extract_qty_and_product(msg)
            qty = qty or 1
            if prod:
                res = ALL_AGENTS["OrderAgent"].run_tool(
                    "create_customer_booking",
                    ctx,
                    {"product_name": prod, "quantity": qty, "user_lat": user_lat, "user_lng": user_lng},
                )
                return self._pack("OrderAgent", "create_customer_booking", res, ctx.language)

        # 2. Previous orders / bookings
        if any(k in low for k in ("previous order", "my order", "my booking", "bookings", "ಹಿಂದಿನ ಆರ್ಡರ್", "मेरे ऑर्डर")):
            res = ALL_AGENTS["OrderAgent"].run_tool("get_my_orders_and_bookings", ctx, {})
            return self._pack("OrderAgent", "get_my_orders_and_bookings", res, ctx.language)

        # 3. Payment status
        if any(k in low for k in ("payment", "paid", "receipt", "ಪಾವತಿ", "भुगतान")):
            res = ALL_AGENTS["PaymentAgent"].run_tool("get_my_payment_status", ctx, {})
            return self._pack("PaymentAgent", "get_my_payment_status", res, ctx.language)

        # 4. Feedback / Complaint
        if any(k in low for k in ("feedback", "complaint", "suggest", "review", "ದೂರು", "शिकायत")):
            res = ALL_AGENTS["CustomerSupportAgent"].run_tool("submit_customer_feedback", ctx, {"message": msg})
            return self._pack("CustomerSupportAgent", "submit_customer_feedback", res, ctx.language)

        # 5. Nearby shops
        if any(k in low for k in ("nearby shop", "shops nearby", "stationery shop", "grocery shop", "electrical shop", "ಅಂಗಡಿ", "दुकान")) and not any(
            k in low for k in ("selling ", "find ", "available", "pen", "notebook", "rice", "bulb", "dal", "paper")
        ):
            cat = "Stationery" if "stationery" in low else ("Grocery" if "grocery" in low or "kirana" in low else ("Electricals" if "electrical" in low else ""))
            res = ALL_AGENTS["ShopDiscoveryAgent"].run_tool(
                "find_nearby_shops", ctx, {"category": cat, "user_lat": user_lat, "user_lng": user_lng}
            )
            return self._pack("ShopDiscoveryAgent", "find_nearby_shops", res, ctx.language)

        # 5b. Browse all currently available stocks
        if any(k in low for k in ("all stock", "available stock", "what stock", "what is in stock", "show stock", "all products", "in stock list", "ಲಭ್ಯವಿರುವ ಸ್ಟಾಕ್", "उपलब्ध स्टॉक")):
            res = ALL_AGENTS["ShopDiscoveryAgent"].run_tool(
                "search_products_nearby",
                ctx,
                {"query": "", "min_qty": 1, "user_lat": user_lat, "user_lng": user_lng},
            )
            return self._pack("ShopDiscoveryAgent", "search_products_nearby", res, ctx.language)

        # 6. Product search (default smart product discovery)
        qty_needed, prod_query = self._extract_product_search_query(msg)
        res = ALL_AGENTS["ShopDiscoveryAgent"].run_tool(
            "search_products_nearby",
            ctx,
            {"query": prod_query, "min_qty": qty_needed or 1, "user_lat": user_lat, "user_lng": user_lng},
        )
        return self._pack("ShopDiscoveryAgent", "search_products_nearby", res, ctx.language)

    def _pack(self, agent_name: str, tool_name: str, res: dict[str, Any], language: str) -> dict[str, Any]:
        tool_entries = [{"tool": tool_name, "agent": agent_name, "result": res}]
        reply = self._format_tool_results_text(language, tool_entries)
        return {
            "ok": bool(res.get("ok")),
            "mode": "demo_agentic_engine",
            "agent_used": agent_name,
            "reply": reply,
            "spoken_reply": self._to_spoken_text(reply),
            "navigate_to": TOOL_TO_ADMIN_SECTION.get(tool_name) if agent_name != "ShopDiscoveryAgent" else None,
            "tool_results": tool_entries,
            "confirmation": res if res.get("requires_confirmation") else None,
        }

    def _to_spoken_text(self, text: str) -> str:
        """Convert structured reply into natural, clear speech for voice-note playback."""
        spoken = re.sub(r"\[[^\]]+\]\s*", "", text)
        spoken = spoken.replace("Rs.", "Rupees ").replace("₹", "Rupees ")
        spoken = re.sub(r"\n+-\s*", ". ", spoken)
        spoken = re.sub(r"\n+", ". ", spoken)
        spoken = re.sub(r"\s{2,}", " ", spoken).strip()
        return spoken

    def _format_tool_results_text(self, language: str, tool_entries: list[dict[str, Any]]) -> str:
        parts: list[str] = []
        for entry in tool_entries:
            tool = entry["tool"]
            r = entry["result"]
            if not r.get("ok"):
                parts.append(f"Error: {r.get('error', 'Action could not be completed.')}")
                continue
            if r.get("requires_confirmation"):
                parts.append(f"Confirmation required ({r['agent_name']}): {r['summary']}. Please click Confirm to execute.")
                continue

            if tool == "print_business_document":
                parts.append(f"Print job ({r['status']}): {r['document_name']} — {r['message']}")
            elif tool == "get_print_history":
                hist = r.get("history", [])
                lines = [f"- {h['document_name']} ({h['selected_printer']}, {h['copies']} copy) [{h['status']}]" for h in hist[:8]]
                parts.append(f"Recent print jobs ({r['count']}):\n" + ("\n".join(lines) or "None yet."))
            elif tool == "add_stock":
                parts.append(
                    f"Updated inventory for {r['product_name']} at {r['shop_name']}: added {r['added_quantity']} units. "
                    f"New available quantity: {r['new_quantity']} ({r['stock_status']})."
                )
            elif tool == "update_product_price":
                parts.append(f"Updated price of {r['product_name']} from Rs. {r['previous_price']} to Rs. {r['new_price']}.")
            elif tool == "delete_product":
                parts.append(f"Product '{r['product_name']}' has been deactivated from active inventory.")
            elif tool == "get_inventory_status":
                items = r.get("items", [])
                if not items:
                    parts.append("No matching inventory items found.")
                else:
                    lines = [f"- {i['name']} ({i['shop_name']}): {i['available_quantity']} {i['unit']} [{i['stock_status']}] @ Rs. {i['selling_price']}" for i in items[:8]]
                    parts.append("Inventory status:\n" + "\n".join(lines))
            elif tool == "get_restock_recommendations":
                needed = r.get("restock_needed", [])
                if not needed:
                    parts.append("All active products are sufficiently stocked.")
                else:
                    lines = [f"- {x['product_name']}: only {x['available_quantity']} left; recommend ordering +{x['recommended_restock_qty']} units." for x in needed]
                    parts.append("Restock recommendations:\n" + "\n".join(lines))
            elif tool == "generate_invoice_for_order":
                parts.append(
                    f"Generated GST Invoice {r['invoice_number']} for {r['order_number']}. "
                    f"Subtotal: Rs. {r['subtotal']:.2f}, GST: Rs. {r['gst_amount']:.2f}, Final Total: Rs. {r['total_amount']:.2f}."
                )
            elif tool == "generate_invoices_today":
                parts.append(f"Generated {r['generated_count']} PDF invoice(s) for completed orders.")
            elif tool == "send_invoice_to_customer":
                parts.append(f"Invoice {r['invoice_number']} sent to {r['recipient']}. ({r['email_status'].get('message')})")
            elif tool == "get_pending_payments":
                plist = r.get("pending_payments", [])
                if not plist:
                    parts.append("No pending or failed payments.")
                else:
                    lines = [f"- {p['customer_name']} ({p['order_number']}): Rs. {p['amount']} [{p['payment_status']}]" for p in plist]
                    parts.append(f"Outstanding total: Rs. {r['total_outstanding']:.2f}\n" + "\n".join(lines))
            elif tool == "get_sales_analytics":
                parts.append(
                    f"Today's sales: {r['today']['units']} units, Revenue Rs. {r['today']['revenue']:.2f}. "
                    f"Weekly revenue: Rs. {r['weekly']['revenue']:.2f}. "
                    f"Monthly turnover: Rs. {r['monthly']['revenue']:.2f} (Prev month: Rs. {r['previous_month_revenue']:.2f}). "
                    f"Expenses: Rs. {r['total_expenses']:.2f}, Net estimated profit: Rs. {r['net_estimated_profit']:.2f}."
                )
            elif tool == "get_best_selling_products":
                lines = [f"- {b['name']}: {b['units_sold']} units (Rs. {b['revenue']})" for b in r.get("best_selling", [])]
                parts.append("Best-selling products:\n" + ("\n".join(lines) or "No sales recorded yet."))
            elif tool == "list_orders":
                lines = [f"- {o['order_number']} ({o['customer_name']}): Rs. {o['total_amount']} [{o['status']}]" for o in r.get("orders", [])[:8]]
                parts.append(f"Found {r['count']} order(s):\n" + ("\n".join(lines) or "None."))
            elif tool == "update_order_status":
                parts.append(f"Order {r['order_number']} updated to status '{r['new_status']}'.")
            elif tool == "generate_business_report":
                parts.append(f"Generated {r['report_title']} ({r['format'].upper()}, {r['row_count']} rows). Ready to download.")
            elif tool == "check_low_stock_alerts":
                lines = [f"- {i['name']} ({i['shop_name']}): {i['available_quantity']} left (threshold {i['reorder_threshold']})" for i in r.get("items", [])]
                parts.append(f"Low-stock alerts ({r['low_stock_count']}):\n" + ("\n".join(lines) or "None."))
            elif tool == "search_products_nearby":
                nearest = r.get("nearest_available_shop")
                if nearest:
                    lines = [
                        f"- {x['product_name']} at {x['shop_name']} ({x['distance_km']} km): Rs. {x['price']}, Qty: {x['available_quantity']} {x['unit']}, Address: {x['shop_address']}"
                        for x in r.get("results", [])
                    ]
                    if not (r.get("query") or "").strip():
                        parts.append(f"Currently available stocks across registered shops ({len(lines)} items):\n" + "\n".join(lines))
                    else:
                        parts.append(f"Nearest available shop: {nearest['shop_name']} ({nearest['distance_km']} km away, Rs. {nearest['price']}, {nearest['available_quantity']} in stock).\nAll matches:\n" + "\n".join(lines))
                else:
                    parts.append("Requested product is currently out of stock across registered shops. Showing available alternatives.")
            elif tool == "find_nearby_shops":
                shops = r.get("registered_shops", [])
                lines = [f"- {s['name']} ({s['distance_km']} km, Rating {s['avg_rating']}): {s['address']} [Verified Inventory]" for s in shops]
                parts.append("Nearby registered shops:\n" + "\n".join(lines))
            elif tool == "create_customer_booking":
                parts.append(
                    f"Booking confirmed! Code: {r['booking_code']} | {r['quantity']} x {r['product_name']} "
                    f"at {r['shop_name']} ({r['distance_km']} km). Total: Rs. {r['total_price']:.2f}."
                )
            elif tool == "get_my_orders_and_bookings":
                parts.append(f"You have {len(r.get('orders', []))} order(s) and {len(r.get('bookings', []))} pickup booking(s).")
            elif tool == "get_my_payment_status":
                lines = [f"- {p['order_number']}: Rs. {p['amount']} [{p['payment_status']}] ({p['payment_method']})" for p in r.get("payments", [])]
                parts.append("Your payments:\n" + ("\n".join(lines) or "No payment records."))
            elif tool == "submit_customer_feedback":
                parts.append(f"Thank you! Your feedback has been logged and categorized as '{r['categorized_as']}'.")
            elif tool == "get_business_overview":
                ov = r["overview"]
                parts.append(
                    f"Overview: {ov['total_products']} products ({ov['total_stock_units']} units), "
                    f"{ov['total_orders']} orders ({ov['pending_orders']} pending), "
                    f"Today's revenue Rs. {ov['today_revenue']:.2f}, Monthly turnover Rs. {ov['monthly_turnover']:.2f}, "
                    f"{ov['low_stock_alerts']} low-stock alert(s)."
                )
            else:
                parts.append(json.dumps(r, default=str)[:300])

        text = "\n".join(parts)
        return self._localize(language, text)

    def _localize(self, language: str, text: str) -> str:
        prefixes = {
            "kn": "[ಕನ್ನಡ ಸಹಾಯಕ] ",
            "hi": "[हिन्दी सहायक] ",
            "tcy": "[ತುಳು ಸಹಾಯಕ] ",
        }
        return prefixes.get(language, "") + text

    def _extract_order_id(self, low: str) -> str | None:
        m = re.search(r"(?:ord[- ]?|order\s*#?\s*)(\d+)", low, re.I)
        if m:
            return m.group(1)
        m2 = re.search(r"\b(\d{2,5})\b", low)
        return m2.group(1) if m2 else None

    def _extract_qty_and_product(self, msg: str) -> tuple[int | None, str]:
        words_to_num = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "ten": 10, "twenty": 20, "fifty": 50, "hundred": 100}
        m = re.search(r"\b(\d+)\b", msg)
        qty = int(m.group(1)) if m else None
        if qty is None:
            for w, n in words_to_num.items():
                if re.search(rf"\b{w}\b", msg, re.I):
                    qty = n
                    break

        cleaned = re.sub(
            r"\b(add|we received|received|stock|to inventory|to stock|today|please|book|reserve|order|buy|from the nearest shop|from nearest shop|nearest shop|kilograms of|kg of|units of|pcs of|boxes of|one|two|three|four|five|ten|twenty|fifty|hundred)\b",
            " ",
            msg,
            flags=re.I,
        )
        cleaned = re.sub(r"\b\d+\b", " ", cleaned)
        cleaned = re.sub(r"[^\w\s]", " ", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        if cleaned.endswith("s") and len(cleaned) > 3 and not cleaned.endswith("ss"):
            # match singular DB names like "Blue Pen" when user says "blue pens"
            cleaned_singular = cleaned[:-1]
            return qty, cleaned_singular
        return qty, cleaned

    def _extract_price_and_product(self, msg: str) -> tuple[float | None, str]:
        m = re.search(r"(?:to|rs\.?|rupees|₹)\s*(\d+(?:\.\d+)?)", msg, re.I)
        if not m:
            m = re.search(r"(\d+(?:\.\d+)?)", msg)
        price = float(m.group(1)) if m else None
        cleaned = re.sub(r"\b(update|change|set|the|price|of|to|rupees|rs|inr)\b", " ", msg, flags=re.I)
        cleaned = re.sub(r"\d+(?:\.\d+)?", " ", cleaned)
        cleaned = re.sub(r"[^\w\s]", " ", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        if cleaned.endswith("s") and len(cleaned) > 3:
            cleaned = cleaned[:-1]
        return price, cleaned

    def _extract_product_search_query(self, msg: str) -> tuple[int, str]:
        m = re.search(r"\b(\d+)\b", msg)
        qty = int(m.group(1)) if m else 1
        cleaned = re.sub(
            r"\b(where can i find|find the nearest shop selling|find|which shop has|show me|near me|nearby|available|selling|lowest price|cheapest|nearest|shop|shops|in stock|please|for)\b",
            " ",
            msg,
            flags=re.I,
        )
        cleaned = re.sub(r"\b\d+\b", " ", cleaned)
        cleaned = re.sub(r"[^\w\s]", " ", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        if cleaned.endswith("s") and len(cleaned) > 3 and not cleaned.endswith("ss"):
            cleaned = cleaned[:-1]
        return qty, cleaned or "pen"

    def _save_conversation(
        self,
        actor_role: str,
        actor_id: int,
        session_id: str,
        sender: str,
        message: str,
        language: str,
        agent_used: str | None,
        attachment_path: str | None,
    ) -> None:
        try:
            execute_insert(
                """INSERT INTO conversations (actor_role, actor_id, session_id, sender, message, language, agent_used, attachment_path)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                (actor_role, actor_id, session_id, sender, message, language, agent_used, attachment_path),
            )
        except Exception:
            pass
