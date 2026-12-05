"""Ten specialized AI agents with distinct roles, tool permissions, and execution methods."""

from __future__ import annotations

from typing import Any

from agents.tools import ToolContext, execute_tool_securely


class BaseAgent:
    name: str = "BaseAgent"
    role_scope: tuple[str, ...] = ("admin",)
    description: str = ""
    tools: tuple[str, ...] = ()

    def run_tool(self, tool_name: str, ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        if tool_name not in self.tools:
            return {"ok": False, "error": f"{self.name} cannot invoke tool {tool_name}."}
        return execute_tool_securely(tool_name, ctx, args, agent_override=self.name)


class BusinessOperationsAgent(BaseAgent):
    name = "BusinessOperationsAgent"
    role_scope = ("admin",)
    description = "Manages overall business KPIs, cross-module operations, and executive admin instructions."
    tools = ("get_business_overview",)


class InventoryAgent(BaseAgent):
    name = "InventoryAgent"
    role_scope = ("admin",)
    description = "Handles stock additions, price updates, deletions, low-stock checks, and restocking recommendations."
    tools = (
        "get_inventory_status",
        "add_stock",
        "update_product_price",
        "delete_product",
        "get_restock_recommendations",
    )


class OrderAgent(BaseAgent):
    name = "OrderAgent"
    role_scope = ("admin", "customer")
    description = "Handles order processing, order status updates, and customer pickup bookings."
    tools = (
        "list_orders",
        "update_order_status",
        "create_customer_booking",
        "get_my_orders_and_bookings",
        "cancel_my_booking",
    )


class BillingAgent(BaseAgent):
    name = "BillingAgent"
    role_scope = ("admin",)
    description = "Generates GST invoices, calculates totals/discounts, creates PDFs, and emails invoices."
    tools = (
        "generate_invoice_for_order",
        "generate_invoices_today",
        "send_invoice_to_customer",
    )


class PaymentAgent(BaseAgent):
    name = "PaymentAgent"
    role_scope = ("admin", "customer")
    description = "Tracks paid/pending/failed payments, outstanding balances, and customer payment status."
    tools = (
        "get_pending_payments",
        "get_payment_summary",
        "get_my_payment_status",
    )


class SalesAnalyticsAgent(BaseAgent):
    name = "SalesAnalyticsAgent"
    role_scope = ("admin",)
    description = "Calculates daily turnover, weekly/monthly revenue, expenses, profit, and top-selling products."
    tools = ("get_sales_analytics", "get_best_selling_products")


class CustomerSupportAgent(BaseAgent):
    name = "CustomerSupportAgent"
    role_scope = ("admin", "customer")
    description = "Summarizes customer purchase patterns for admins and handles customer feedback & support."
    tools = ("get_customer_insights", "submit_customer_feedback")


class ShopDiscoveryAgent(BaseAgent):
    name = "ShopDiscoveryAgent"
    role_scope = ("customer", "admin")
    description = "Finds nearby registered shops, checks live product availability, and ranks by distance."
    tools = ("search_products_nearby", "find_nearby_shops")


class NotificationAgent(BaseAgent):
    name = "NotificationAgent"
    role_scope = ("admin", "customer")
    description = "Generates low-stock alerts, manages notifications, and sends payment reminders."
    tools = ("check_low_stock_alerts", "list_notifications", "send_payment_reminder")


class ReportGenerationAgent(BaseAgent):
    name = "ReportGenerationAgent"
    role_scope = ("admin",)
    description = "Generates downloadable PDF and Excel business reports across sales, inventory, orders, and payments."
    tools = ("generate_business_report",)


class PrintingAgent(BaseAgent):
    name = "PrintingAgent"
    role_scope = ("admin",)
    description = "Generates print-ready previews for bills, invoices, receipts, orders, bookings, inventory, and reports, and submits print jobs to connected printers."
    tools = ("print_business_document", "get_print_history")


ALL_AGENTS: dict[str, BaseAgent] = {
    cls.name: cls()
    for cls in (
        BusinessOperationsAgent,
        InventoryAgent,
        OrderAgent,
        BillingAgent,
        PaymentAgent,
        SalesAnalyticsAgent,
        CustomerSupportAgent,
        ShopDiscoveryAgent,
        NotificationAgent,
        ReportGenerationAgent,
        PrintingAgent,
    )
}
