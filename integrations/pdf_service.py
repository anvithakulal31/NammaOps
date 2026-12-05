"""ReportLab PDF generation for GST Invoices and Business Reports."""

from __future__ import annotations

from datetime import datetime
from html import escape
from pathlib import Path
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from config import Config


NAVY = colors.HexColor("#0A192F")
LIGHT_BLUE = colors.HexColor("#EBF4FF")
ACCENT_BLUE = colors.HexColor("#2563EB")


def _cell(text: Any, style: ParagraphStyle) -> Paragraph:
    return Paragraph(escape("" if text is None else str(text)), style)


def generate_invoice_pdf(invoice_data: dict[str, Any], items: list[dict[str, Any]]) -> Path:
    """Create a downloadable GST invoice PDF in Config.INVOICE_DIR."""
    Config.ensure_directories()
    filename = f"{invoice_data['invoice_number']}.pdf"
    out_path = Config.INVOICE_DIR / filename

    doc = SimpleDocTemplate(str(out_path), pagesize=A4, rightMargin=36, leftMargin=36, topMargin=36, bottomMargin=36)
    styles = getSampleStyleSheet()
    cell_style = ParagraphStyle("InvCell", parent=styles["Normal"], fontSize=8.5, leading=11)
    elements = []

    elements.append(
        Paragraph(
            f"<font color='#0A192F' size='18'><b>TAX INVOICE - {escape(str(invoice_data['shop_name']))}</b></font>",
            styles["Title"],
        )
    )
    elements.append(
        Paragraph(
            f"<font size='9' color='#475569'>{escape(str(invoice_data.get('shop_address', '')))} | GSTIN: {escape(str(invoice_data.get('shop_gstin', 'Unregistered MSME')))}</font>",
            styles["Normal"],
        )
    )
    elements.append(Spacer(1, 14))

    meta_rows = [
        ["Invoice Number:", str(invoice_data["invoice_number"]), "Order Number:", str(invoice_data["order_number"])],
        ["Issued Date:", str(invoice_data["issued_at"])[:19], "Customer:", _cell(invoice_data["customer_name"], cell_style)],
        ["Customer Email:", _cell(invoice_data.get("customer_email", "-"), cell_style), "Status:", str(invoice_data.get("status", "issued")).upper()],
    ]
    meta_table = Table(meta_rows, colWidths=[100, 165, 95, 160])
    meta_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), LIGHT_BLUE),
                ("TEXTCOLOR", (0, 0), (-1, -1), NAVY),
                ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("PADDING", (0, 0), (-1, -1), 6),
                ("BOX", (0, 0), (-1, -1), 0.5, ACCENT_BLUE),
            ]
        )
    )
    elements.append(meta_table)
    elements.append(Spacer(1, 16))

    table_data: list[list[Any]] = [["#", "Product", "Qty", "Unit Price (Rs)", "GST %", "Line Total (Rs)"]]
    for idx, item in enumerate(items, start=1):
        table_data.append(
            [
                str(idx),
                _cell(item["product_name"], cell_style),
                str(item["quantity"]),
                f"{float(item['unit_price']):.2f}",
                f"{float(item.get('gst_rate', 18.0)):.1f}%",
                f"{float(item['line_total']):.2f}",
            ]
        )

    items_table = Table(table_data, colWidths=[28, 220, 45, 85, 55, 87])
    items_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), NAVY),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("ALIGN", (2, 1), (-1, -1), "RIGHT"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT_BLUE]),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("PADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    elements.append(items_table)
    elements.append(Spacer(1, 14))

    totals_data = [
        ["Subtotal:", f"Rs. {float(invoice_data['subtotal']):.2f}"],
        ["GST Total:", f"Rs. {float(invoice_data['gst_amount']):.2f}"],
        ["Discount:", f"- Rs. {float(invoice_data.get('discount_amount', 0)):.2f}"],
        ["Final Payable Amount:", f"Rs. {float(invoice_data['total_amount']):.2f}"],
    ]
    totals_table = Table(totals_data, colWidths=[400, 120])
    totals_table.setStyle(
        TableStyle(
            [
                ("ALIGN", (0, 0), (-1, -1), "RIGHT"),
                ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                ("BACKGROUND", (0, -1), (-1, -1), NAVY),
                ("TEXTCOLOR", (0, -1), (-1, -1), colors.white),
                ("FONTSIZE", (0, 0), (-1, -1), 10),
                ("PADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    elements.append(totals_table)
    elements.append(Spacer(1, 20))
    elements.append(Paragraph("<font size='8' color='#64748B'>Generated by NammaOps AI Billing Agent.</font>", styles["Normal"]))

    doc.build(elements)
    return out_path


def generate_report_pdf(report_title: str, summary_pairs: list[tuple[str, str]], headers: list[str], rows: list[list[Any]]) -> Path:
    """Generate a structured business report PDF."""
    Config.ensure_directories()
    safe_slug = "".join(ch.lower() if ch.isalnum() else "_" for ch in report_title).strip("_") or "report"
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = Config.REPORT_DIR / f"{safe_slug}_{stamp}.pdf"

    doc = SimpleDocTemplate(str(out_path), pagesize=A4, rightMargin=32, leftMargin=32, topMargin=32, bottomMargin=32)
    styles = getSampleStyleSheet()
    cell_style = ParagraphStyle("RepCell", parent=styles["Normal"], fontSize=7.8, leading=10)
    hdr_style = ParagraphStyle("RepHdr", parent=styles["Normal"], fontSize=8, leading=10, textColor=colors.white)

    elements = [
        Paragraph(f"<font color='#0A192F' size='16'><b>NammaOps - {escape(report_title)}</b></font>", styles["Title"]),
        Paragraph(f"<font size='9' color='#475569'>Generated on {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</font>", styles["Normal"]),
        Spacer(1, 12),
    ]

    if summary_pairs:
        sum_rows = [[_cell(k, cell_style), _cell(v, cell_style)] for k, v in summary_pairs]
        sum_table = Table(sum_rows, colWidths=[220, 300])
        sum_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), LIGHT_BLUE),
                    ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                    ("TEXTCOLOR", (0, 0), (-1, -1), NAVY),
                    ("FONTSIZE", (0, 0), (-1, -1), 9),
                    ("PADDING", (0, 0), (-1, -1), 5),
                    ("BOX", (0, 0), (-1, -1), 0.5, ACCENT_BLUE),
                ]
            )
        )
        elements.append(sum_table)
        elements.append(Spacer(1, 14))

    if headers and rows:
        str_rows = [[Paragraph(f"<b>{escape(str(h))}</b>", hdr_style) for h in headers]] + [
            [_cell(c, cell_style) for c in r] for r in rows[:80]
        ]
        col_w = int(520 / max(1, len(headers)))
        data_table = Table(str_rows, colWidths=[col_w] * len(headers), repeatRows=1)
        data_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), NAVY),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT_BLUE]),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                    ("PADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        elements.append(data_table)
    elif headers:
        elements.append(Paragraph("<font size='9' color='#64748B'>No records found for this report period.</font>", styles["Normal"]))

    doc.build(elements)
    return out_path
