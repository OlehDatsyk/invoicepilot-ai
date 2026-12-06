"""PDF financial report (ReportLab). All text from the database is escaped before it reaches ReportLab's
mini-markup, so invoice data cannot inject formatting or links."""

from __future__ import annotations

import io
from datetime import UTC, datetime
from typing import Any
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

INDIGO = colors.HexColor("#4f46e5")
GRID = colors.HexColor("#e2e8f0")


def _p(text: Any, style: Any) -> Paragraph:
    return Paragraph(escape(str(text if text is not None else "")), style)


def _table(
    rows: list[list[Any]], widths: list[float] | None = None, numeric_cols: tuple[int, ...] = ()
) -> Table:
    t = Table(rows, colWidths=widths, repeatRows=1)
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef2ff")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#1e1b4b")),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("GRID", (0, 0), (-1, -1), 0.4, GRID),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
    ]
    for col in numeric_cols:
        style.append(("ALIGN", (col, 0), (col, -1), "RIGHT"))
    t.setStyle(TableStyle(style))
    return t


def build_report_pdf(
    workspace_name: str, data: dict[str, Any], invoices: list[dict[str, Any]], generated_by: str
) -> bytes:
    styles = getSampleStyleSheet()
    small = styles["BodyText"].clone("small", fontSize=8, leading=10)
    h1 = styles["Heading1"].clone("h1", textColor=INDIGO)
    h2 = styles["Heading2"].clone("h2", fontSize=12)
    cur = data["currency"]
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
        title=f"Invoice report {data['date_from']} to {data['date_to']}",
        author="InvoicePilot AI",
    )
    story: list[Any] = [
        _p("Invoice report", h1),
        _p(f"Workspace: {workspace_name}", styles["BodyText"]),
        _p(
            f"Period: {data['date_from']} to {data['date_to']} (by invoice date) · Currency: {cur}",
            styles["BodyText"],
        ),
        _p(
            f"Generated {datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')} by {generated_by}. Only confirmed invoices in {cur} are "
            "included; drafts awaiting review and other currencies are excluded.",
            small,
        ),
        Spacer(1, 6 * mm),
    ]
    s = data.get("summary")
    if s:
        story += [
            _p("Summary", h2),
            _table(
                [
                    ["Invoices", "Total value", "Tax", "Paid", "Outstanding", "Overdue", "Overdue count"],
                    [
                        s["invoice_count"],
                        s["total_value"],
                        s["tax_amount"],
                        s["paid_amount"],
                        s["outstanding_amount"],
                        s["overdue_amount"],
                        s["overdue_count"],
                    ],
                ],
                numeric_cols=(0, 1, 2, 3, 4, 5, 6),
            ),
            Spacer(1, 5 * mm),
        ]
    else:
        story += [_p("No confirmed invoices in this period.", styles["BodyText"]), Spacer(1, 5 * mm)]

    story += [
        _p("Monthly expenses", h2),
        _table(
            [["Month", "Invoices", "Net", "Tax", "Gross", "Payments made"]]
            + [
                [m["month"], m["invoice_count"], m["subtotal"], m["tax"], m["total"], m["paid"]]
                for m in data["monthly"]
            ],
            numeric_cols=(1, 2, 3, 4, 5),
        ),
        Spacer(1, 5 * mm),
    ]
    tax = data["tax"]
    story += [
        _p("Tax summary", h2),
        _table(
            [
                ["Net total", "Tax total", "Gross total", "Invoices without a tax amount"],
                [tax["net_total"], tax["tax_total"], tax["gross_total"], tax["invoices_without_tax_amount"]],
            ],
            numeric_cols=(0, 1, 2, 3),
        ),
        Spacer(1, 5 * mm),
    ]
    if data["by_supplier"]:
        story += [
            _p("Expenses by supplier", h2),
            _table(
                [["Supplier", "Invoices", "Total"]]
                + [[_p(r["name"], small), r["invoice_count"], r["total"]] for r in data["by_supplier"]],
                [120 * mm, 30 * mm, 40 * mm],
                (1, 2),
            ),
            Spacer(1, 5 * mm),
        ]
    if data["by_category"]:
        story += [
            _p("Expenses by category", h2),
            _table(
                [["Category", "Invoices", "Total"]]
                + [[_p(r["name"], small), r["invoice_count"], r["total"]] for r in data["by_category"]],
                [120 * mm, 30 * mm, 40 * mm],
                (1, 2),
            ),
            Spacer(1, 5 * mm),
        ]
    if invoices:
        story += [
            _p(f"Invoices ({len(invoices)})", h2),
            _table(
                [["Date", "Number", "Supplier", "Due", "Status", "Total", "Paid", "Outstanding"]]
                + [
                    [
                        r["invoice_date"] or "",
                        _p(r["invoice_number"] or "", small),
                        _p(r["supplier_name"] or "", small),
                        r["due_date"] or "",
                        r["status"].replace("_", " "),
                        r["total_amount"] or "",
                        r["amount_paid"] or "",
                        r["outstanding"] or "",
                    ]
                    for r in invoices
                ],
                [22 * mm, 34 * mm, 70 * mm, 22 * mm, 26 * mm, 30 * mm, 30 * mm, 30 * mm],
                (5, 6, 7),
            ),
        ]
    doc.build(story)
    return buf.getvalue()
